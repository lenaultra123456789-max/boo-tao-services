"""
Loja: /carrinho, /pix, /maispedido, /repasse, /pausar, botões do /exploracao, correção da ficha de login e aviso de pago no PV.
O mesmo arquivo vai nos 3 bots. Nos bots com completo=True ele também cuida do /pedidogeral
e do tópico do farm (pedido finalizado, Pix e pagamento). Na Damselette isso já está no bot.py.

Você não precisa editar este arquivo. Os textos mudam no site, em Cantinho > Textos.
"""
import asyncio
import hashlib
import io
import json
import math
import re
import sys
import time
import unicodedata
import uuid
from datetime import datetime, timedelta, timezone

import aiosqlite
import discord
from discord import app_commands, ui

from cantinho import TX, TXC, campos_formulario, embed_ficha, ler_ficha

FUSO = timezone(timedelta(hours=-3))
EMOJI_PAGO = "✅"
MAX_ITENS = 20


def preencher(modelo: str, v: dict) -> str:
    """Troca tudo de uma vez: chaves escritas pelo cliente ficam como ele escreveu."""
    return re.sub(r"\{(\w+)\}", lambda m: str(v.get(m[1], m[0])), modelo)


def limpo(x, n: int = 300) -> str:
    """Texto digitado, pronto para ir entre crases."""
    return " ".join(discord.utils.escape_mentions(str(x or "")).replace("`", "'").split())[:n]


# ------------------------------------------------------------------ prazo e atraso
def dias_do_prazo(prazo) -> int | None:
    """'2 dias' -> 2, '2 a 3 dias' -> 3, '24h' -> 1. Sem número, None."""
    p = str(prazo or "").lower()
    n = [int(x) for x in re.findall(r"\d+", p)]
    if not n or not 0 < max(n) <= 400:
        return None
    if re.search(r"\d\s*(h\b|hora)", p) and "dia" not in p:
        return math.ceil(max(n) / 24)
    return max(n) * (7 if "seman" in p else 1)


def calcular_atraso(inicio, fim, dias: int, nao_conta) -> tuple:
    """(último dia do prazo, dias de atraso). nao_conta(dia) diz se o dia é folga ou está pausado.
    O dia em que o farm assumiu não conta."""
    limite, falta = inicio, dias
    while falta:
        limite += timedelta(days=1)
        falta -= not nao_conta(limite)
    return limite, sum(not nao_conta(limite + timedelta(days=k)) for k in range(1, (fim - limite).days + 1))


def valor_numero(v) -> float | None:
    x = str(v or "").strip(" `*_\n")
    if not re.fullmatch(r"(R\$)?\s*\d[\d.,]*\s*(reais|real|R\$)?", x, re.I):
        return None
    x = re.sub(r"[^\d,.]", "", x)
    if "," in x:
        x = x.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"[1-9]\d{0,2}(\.\d{3})+", x):  # 1.200 é mil e duzentos
        x = x.replace(".", "")
    try:
        return float(x)
    except ValueError:
        return None


def duracao(seg: float) -> str:
    m = max(0, int(seg)) // 60
    d, h, m = m // 1440, m // 60 % 24, m % 60
    return " ".join(x for x in (f"{d} dia{'s' * (d > 1)}" if d else "", f"{h}h" if h else "", f"{m}min" if m else "") if x) or "menos de 1 min"


def ler_pix_do_post(texto: str) -> tuple[str | None, str | None]:
    """Lê 'Nome do titular / pix: chave' da primeira mensagem dos tópicos antigos."""
    m = re.search(r"^[ \t>*_`]*(.+?)[ \t*_`]*/[ \t*_`]*pix[ \t*_`]*:[ \t*_`]*([^\s`*]+(?:[ \t]+[\d()+.-]+)*)", texto or "", re.I | re.M)
    return (m[1].strip(), m[2].strip()) if m else (None, None)


# ------------------------------------------------------------------ itens das tabelas
def _marca(x) -> str:
    return hashlib.sha1(str(x).encode()).hexdigest()[:8]


def _simples(t) -> str:
    return unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode().lower()


def sem_enfeite(t) -> str:
    """'१⠀﹒⠀Giros⠀﹒⠀⨳' -> 'Giros'. Tira emojis, marcação e os símbolos da decoração."""
    t = re.sub(r"<a?:\w+:\d+>|<[@#][!&]?\d+>|https?://\S+", " ", str(t or ""))
    t = re.sub(r"[*_`~|]", "", t)
    t = re.sub(r"[^0-9A-Za-zÀ-ÖØ-öø-ÿ&%+.,:;/()'$–—-]", " ", t)
    return " ".join(t.split()).strip(" .,:;-–—/&+")


def ler_itens(texto: str) -> list[dict]:
    """Lê 'Mondstadt: R$ 25,00' de cada linha da tabela, com o título da parte em que a linha está."""
    itens, titulo = [], ""
    for linha in str(texto or "").replace("\\n", "\n").split("\n"):
        if re.match(r"[\s*_>]*-#", linha):  # letra miúda é aviso, não item
            continue
        linha = re.sub(r"~~.*?~~", " ", linha)  # preço antigo riscado
        achados = list(re.finditer(r"R\$\s*(\d[\d.,]*)|(\d[\d.,]*)\s*reais", linha, re.I))
        if not achados:
            nome = sem_enfeite(linha)
            if len(re.findall(r"[A-Za-zÀ-ÿ]", nome)) > 1 and not nome.startswith("("):
                titulo = nome
            continue
        ini = 0
        for k, m in enumerate(achados):
            valor, nome = valor_numero((m[1] or m[2]).rstrip(".,")), sem_enfeite(linha[ini:m.start()])
            fim = achados[k + 1].start() if k + 1 < len(achados) else len(linha)
            nota = sem_enfeite(linha[m.end():]) if fim == len(linha) else ""
            ini = m.end()
            if not nome and nota:  # tabela escrita ao contrário: 'R$ 25,00 - Mondstadt'
                nome, nota = nota, ""
            if nome and valor and 0.01 <= valor <= 100000:
                itens.append({"nome": nome[:80], "valor": round(valor, 2), "nota": nota[:60], "parte": titulo})
    return itens


def _pacotes(itens: list[dict], parte: str) -> dict[int, float]:
    """{10: 14.0, 20: 24.0...}: os pacotes 'N giros' daquela parte da tabela."""
    achados = ((re.fullmatch(r"(\d{1,4}) giros?", i["nome"], re.I), i) for i in itens if i["parte"] == parte)
    return {int(m[1]): i["valor"] for m, i in achados if m and int(m[1])}


def valor_dos_giros(q: int, pacotes: dict[int, float]) -> float:
    """Quantidade que não está na tabela: proporcional entre os dois pacotes vizinhos."""
    f = sorted(pacotes)
    if q in pacotes:
        return round(pacotes[q], 2)
    if q < f[0] or q > f[-1]:
        p = f[0] if q < f[0] else f[-1]
        return round(q * pacotes[p] / p, 2)
    a, b = next((a, b) for a, b in zip(f, f[1:]) if a < q < b)
    return round(pacotes[a] + (q - a) * (pacotes[b] - pacotes[a]) / (b - a), 2)


def _texto_da_msg(m) -> str:
    """Todo o texto de uma mensagem montada no site."""
    m = m or {}
    e, c = m.get("embed") or {}, m.get("container") or {}
    partes = [m.get("conteudo"), e.get("titulo"), e.get("descricao")] if m.get("modo") != "container" else [b.get("v") for b in c.get("blocos") or []]
    for f in (e.get("campos") or []) if m.get("modo") != "container" else []:
        f = f if isinstance(f, dict) else {}
        partes += [f.get("nome"), f.get("valor")]
    return "\n".join(str(p) for p in partes if p)


# ------------------------------------------------------------------ formulários
class ModalQuantidade(ui.Modal):
    """Para o que é cobrado por unidade ('por ato', 'cada') e para outra quantidade de giros."""

    def __init__(self, loja, cid: int, tab: str, cat: str, escolhidos: list[dict]):
        super().__init__(title=loja.tx("loja.escolha:janela:1")[:45], timeout=900)
        self.loja, self.onde, self.escolhidos, self.campos = loja, (cid, tab, cat), escolhidos, {}
        for n, i in enumerate(escolhidos):
            if i.get("unidade") or i.get("giros"):
                self.campos[n] = ui.TextInput(label=i["pedido"][:45], default=None if i.get("giros") else "1", placeholder="Quantidade", max_length=4)
                self.add_item(self.campos[n])

    async def on_submit(self, it: discord.Interaction):
        itens = []
        for n, i in enumerate(self.escolhidos):
            q = self.campos[n].value.strip() if n in self.campos else "1"
            if not re.fullmatch(r"[1-9]\d{0,3}", q):
                return await self.loja.mostrar_escolha(it, *self.onde, aviso=self.loja.tx("loja.escolha:resposta:3"))
            itens.append(self.loja.item_da_tabela(i, int(q)))
        await self.loja.por_da_tabela(it, *self.onde, itens)


class ModalItem(ui.Modal):
    def __init__(self, loja, cid: int):
        super().__init__(title=loja.tx("loja.item:janela:1")[:45], timeout=900)
        self.loja, self.cid = loja, cid
        self.pedido = ui.TextInput(label=loja.tx("loja.item:campo:1")[:45], placeholder="Ex.: 10 giros", max_length=100)
        self.valor = ui.TextInput(label=loja.tx("loja.item:campo:2")[:45], placeholder="Ex.: 25,00", max_length=15)
        self.add_item(self.pedido)
        self.add_item(self.valor)

    async def on_submit(self, it: discord.Interaction):
        await self.loja.somar_item(it, self.cid, self.pedido.value, self.valor.value)


class ModalCupom(ui.Modal):
    def __init__(self, loja, cid: int):
        super().__init__(title=loja.tx("loja.cupom:janela:1")[:45], timeout=900)
        self.loja, self.cid = loja, cid
        self.codigo = ui.TextInput(label=loja.tx("loja.cupom:campo:1")[:45], max_length=40)
        self.add_item(self.codigo)

    async def on_submit(self, it: discord.Interaction):
        await self.loja.usar_cupom(it, self.cid, self.codigo.value)


class ModalExploracao(ui.Modal):
    """As perguntas são editadas no site, em Cantinho > Exploração."""

    def __init__(self, loja, ficha: dict):
        super().__init__(title=ficha["titulo"][:45], timeout=1800)
        self.loja, self.perguntas = loja, ficha["perguntas"][:5]
        self.campos = campos_formulario(self, self.perguntas, 200, 1000)

    async def on_submit(self, it: discord.Interaction):
        respostas = [(p["pergunta"], c.value.strip(), p.get("copiar", False)) for p, c in zip(self.perguntas, self.campos)]
        await it.response.send_message(embed=embed_ficha(respostas, TXC("loja.ficha:cor:1", self.loja.cor)),
                                       allowed_mentions=discord.AllowedMentions.none())
        try:
            await (await it.original_response()).pin()
        except discord.HTTPException as e:
            print(f"[Exploração] não consegui fixar a ficha: {str(e)[:150]}")


class ModalEditarLogin(ui.Modal):
    """Corrige a ficha de login que já foi enviada. As perguntas vêm preenchidas com o que está lá."""

    def __init__(self, loja, msg: discord.Message):
        super().__init__(title=loja.tx("loja.login:janela:1")[:45], timeout=1800)
        self.loja, self.antes = loja, ler_ficha(msg.embeds[0])
        self.perguntas, self.campos = loja.g["CANTINHO"].campos_login(self, self.antes)

    async def on_submit(self, it: discord.Interaction):
        respostas = [(p["pergunta"], c.value.strip(), p.get("copiar", True)) for p, c in zip(self.perguntas, self.campos)]
        if {p: r for p, r, _ in respostas} == self.antes:
            return await self.loja.aviso(it, self.loja.tx("loja.login:resposta:2"))
        e = embed_ficha(respostas, it.message.embeds[0].colour)
        e.set_footer(text=self.loja.tx("loja.login:rodape:1", data=f"{datetime.now(FUSO):%d/%m às %H:%M}")[:2048])
        await it.response.edit_message(embed=e)  # é a mesma mensagem, então continua fixada
        farm = await self.loja.farm_do_ticket(it.channel_id)
        try:  # quem já copiou os dados antigos precisa saber
            await it.message.reply(content=f"<@{farm}>" if farm else None, embed=self.loja.embed("login", cliente=it.user.mention), mention_author=False,
                                   allowed_mentions=discord.AllowedMentions(users=[discord.Object(farm)] if farm else False, roles=False, everyone=False, replied_user=False))
        except discord.HTTPException as erro:
            print(f"[Login] aviso de correção: {str(erro)[:150]}")


class ModalImagens(ui.Modal):
    """O cliente escolhe até 10 imagens de uma vez, no /exploracao."""

    def __init__(self, loja):
        super().__init__(title=loja.tx("loja.imagens:janela:1")[:45], timeout=1800)
        self.loja = loja
        self.arquivos = ui.FileUpload(min_values=1, max_values=10)
        self.add_item(ui.Label(text=loja.tx("loja.imagens:campo:1")[:45], description=loja.tx("loja.imagens:dica:1")[:100], component=self.arquivos))

    async def on_submit(self, it: discord.Interaction):
        await self.loja.receber_imagens(it, list(self.arquivos.values))


class ModalPixFarm(ui.Modal):
    """Cadastro do Pix do farm, nos bots que ainda não tinham."""

    def __init__(self, loja):
        super().__init__(title=loja.tx("loja.cadastro:janela:1")[:45], timeout=900)
        self.loja = loja
        self.apelido = ui.TextInput(label="Seu apelido (nome do tópico)", max_length=25)
        self.titular = ui.TextInput(label="Nome do titular do Pix", max_length=150)
        self.pix = ui.TextInput(label="Sua chave Pix", placeholder="CPF, e-mail, telefone ou chave aleatória", max_length=150)
        for c in (self.apelido, self.titular, self.pix):
            self.add_item(c)

    async def on_submit(self, it: discord.Interaction):
        await it.response.defer(ephemeral=True, thinking=True)
        await self.loja.cadastrar_farm(it, *(" ".join(c.value.split()) for c in (self.apelido, self.titular, self.pix)))


# ------------------------------------------------------------------- principal
class Loja:
    """
    g: as variáveis do bot (globals()).
    deco(titulo, subtitulo, frase, linhas): monta um texto com a decoração da loja.
    linha: o enfeite que vem antes de cada linha.
    """

    def __init__(self, bot, g: dict, *, nome: str, cor: int, deco, linha: str, texto_repasse: str = "",
                 completo: bool = False, avalia: bool = False, cadastro: bool = False, cupom: bool = False, site: bool = False):
        self.bot, self.g, self.nome, self.cor, self.deco, self.linha = bot, g, nome, cor, deco, linha
        self.completo, self.avalia, self.cadastro, self.cupom, self.site = completo, avalia, cadastro, cupom, site
        self.topico_padrao = g["NOME_TOPICO_FARM"]
        self.trava = asyncio.Lock()
        self.trava_fim = asyncio.Lock()
        self.modelos: dict[str, tuple] = {}  # chave -> (grupo, embed, texto, variáveis)
        self._textos_base(texto_repasse)
        self._comandos()
        bot.add_listener(self._clique, "on_interaction")
        if completo:
            g.setdefault("DIAS_PAGAMENTO_FARM", 7)
            g.setdefault("ATRASO_POR_DIA", 0)
            bot.add_listener(self._reacao_pago, "on_raw_reaction_add")

    # ---- textos (todos aparecem no site)
    def _t(self, chave: str, grupo: str, texto, variaveis=(), embed: int = 0):
        self.modelos[chave] = (grupo, embed, texto, list(variaveis))

    def _textos_base(self, texto_repasse: str):
        t, d = self._t, self.deco
        def emb(nome, grupo, texto, variaveis, cor=None):
            t(f"loja.{nome}:descricao:1", grupo, texto, variaveis, 1)
            t(f"loja.{nome}:cor:1", grupo, self.cor if cor is None else cor, (), 1)
        c = "/carrinho"
        emb("carrinho", c, d("CARRINHO", "COMPRAS", "{status}", ["cliente: {cliente}", "{itens}", "{conta}"]).replace(self.linha + "{itens}", "{itens}").replace(self.linha + "{conta}", "{conta}"),
            ["cliente", "itens", "conta", "total", "status"])
        t("loja.carrinho:descricao:item", c, self.linha + "`{pedido}`: `{valor}`", ["pedido", "valor"])
        t("loja.carrinho:descricao:subtotal", c, self.linha + "subtotal: `{valor}`", ["valor"])
        if self.cupom:
            t("loja.carrinho:descricao:cupom", c, self.linha + "cupom `{codigo}` ({pct}% OFF): `-{valor}`", ["codigo", "pct", "valor"])
            t("loja.carrinho:descricao:cupom2", c, self.linha + "cupom `{codigo}` ({pct}% OFF): `esperando a equipe aprovar`", ["codigo", "pct"])
        t("loja.carrinho:descricao:total", c, self.linha + "total: `{valor}`", ["valor"])
        t("loja.carrinho:resposta:aberto", c, "se tiver cupom, use aqui embaixo. Se não, é só confirmar para gerar o Pix" if self.cupom
          else "confira o seu pedido e confirme para gerar o Pix")
        t("loja.carrinho:resposta:aguardando", c, "Pix gerado, esperando o pagamento")
        t("loja.carrinho:resposta:pago", c, "pagamento confirmado, obrigada!")
        for k, v in {"confirmar": "Confirmar e pagar", "mais": "Adicionar item", "menos": "Tirar item"}.items():
            t(f"loja.carrinho:botao:{k}", c, v)
        if self.cupom:
            for k, v in {"cupom": "Usar cupom", "tirarcupom": "Tirar cupom", "aprovar": "Aprovar cupom"}.items():
                t(f"loja.carrinho:botao:{k}", c, v)
            t("loja.cupom:janela:1", c, "Usar cupom")
            t("loja.cupom:campo:1", c, "Código do cupom")
            t("loja.cupom:resposta:1", c, "Não achei esse cupom. Confira se escreveu igualzinho.")
            t("loja.cupom:resposta:2", c, "Este cupom é só para a primeira compra na loja.")
            t("loja.cupom:resposta:3", c, "Este cupom é só para quem já é cliente da loja.")
            t("loja.cupom:resposta:4", c, "Você já usou este cupom.")
            t("loja.cupom:resposta:5", c, "Cupom colocado! A equipe só precisa aprovar para o desconto valer ✿")
            t("loja.cupom:resposta:6", c, "Cupom de {pct}% colocado ✿", ["pct"])
            t("loja.cupom:resposta:7", c, "O cupom não vale mais, então tirei ele do carrinho. Confira o total e confirme de novo. {motivo}", ["motivo"])
            t("loja.cupom:resposta:8", c, "O cupom ainda está esperando a equipe aprovar. Se preferir pagar sem ele, toque em Tirar cupom.")
        emb("escolha", c, d("TABELA", "ITENS", "{status}", ["escolha a tabela, a categoria e o que o cliente pediu"]), ["status"])
        t("loja.escolha:resposta:1", c, "os valores são os da sua tabela")
        t("loja.escolha:resposta:2", c, "adicionado: {itens}", ["itens"])
        t("loja.escolha:resposta:3", c, "quantidade inválida, use só números")
        t("loja.escolha:resposta:4", c, "a tabela mudou agora há pouco, escolha de novo")
        t("loja.escolha:campo:1", c, "Tabela: script, manual…")
        t("loja.escolha:campo:2", c, "Categoria")
        t("loja.escolha:campo:3", c, "O que o cliente pediu? (até 5)")
        t("loja.escolha:campo:4", c, "Outra quantidade de giros")
        t("loja.escolha:janela:1", c, "Quantidade")
        t("loja.escolha:botao:mao", c, "Escrever à mão")
        t("loja.item:janela:1", c, "Adicionar item")
        t("loja.item:campo:1", c, "Pedido")
        t("loja.item:campo:2", c, "Valor")
        t("loja.carrinho:resposta:1", c, "Este carrinho não está mais aberto.")
        t("loja.carrinho:resposta:2", c, "Só o cliente deste ticket e a equipe podem usar este carrinho.")
        t("loja.carrinho:resposta:3", c, "Só a equipe pode mudar os itens do carrinho.")
        t("loja.carrinho:resposta:4", c, "Qual item você quer tirar?")
        t("loja.carrinho:resposta:5", c, "Pronto ✿")
        t("loja.carrinho:resposta:6", c, "O carrinho aceita até {n} itens.", ["n"])
        t("loja.carrinho:resposta:7", c, "Com o cupom o total ficou zerado, e o Pix precisa de um valor. Fale com a equipe ✿")

        c = "/maispedido"
        emb("mais", c, d("PEDIDO", "NOVO", "quando terminar, é só usar o `/feedback` de novo", [
            "farm: {farm}", "serviço: `{servico}`", "prazo: `{prazo}`"]), ["farm", "servico", "prazo"])
        t("loja.mais:resposta:1", c, "✅ Pedido registrado para {farm}: `{servico}`, recebe `{valor}`.\nQuando usarem `/feedback` aqui, ele sai nos pedidos finalizados do farm.", ["farm", "servico", "valor"])
        t("loja.mais:resposta:2", c, "❌ Use dentro do ticket do cliente.")
        t("loja.mais:resposta:3", c, "❌ Não achei qual farm assumiu este ticket. Use de novo e preencha o campo `farm`.")
        t("loja.mais:resposta:4", c, "❌ Escreva só o valor que o farm recebe, por exemplo `15,30`.")
        t("loja.mais:resposta:5", c, "❌ O farm deste ticket saiu do servidor. Use de novo e preencha o campo `farm`.")
        t("loja.mais:resposta:6", c, "❌ Não consegui registrar: {erro}", ["erro"])
        t("loja.mais:resposta:7", c, "O pedido tinha sumido do tópico do farm, então mandei de novo ✿")

        c = "Corrigir a ficha de login"
        emb("login", c, d("LOGIN", "CORRIGIDO", "confira a ficha antes de entrar na conta", ["corrigido por: {cliente}"]), ["cliente"])
        t("loja.login:botao:1", c, "Editar dados")
        t("loja.login:janela:1", c, "Corrigir meus dados")
        t("loja.login:rodape:1", c, "corrigido em {data}", ["data"])
        t("loja.login:resposta:1", c, "Só o cliente deste ticket e a equipe podem corrigir a ficha.")
        t("loja.login:resposta:2", c, "Os dados continuam iguais, não mudei nada ✿")

        c = "/pausar"
        emb("pausa", c, d("PRAZO", "PAUSADO", "esses dias não contam no prazo", [
            "farm: {farm}", "dias pausados: `{dias}`", "de `{de}` até `{ate}`", "motivo: `{motivo}`", "prazo do pedido: `{prazo}`"]),
            ["farm", "dias", "de", "ate", "motivo", "prazo"], 0xFEE75C)
        emb("retomada", c, d("PRAZO", "RETOMADO", "o prazo voltou a contar hoje", ["farm: {farm}", "prazo do pedido: `{prazo}`"]), ["farm", "prazo"])
        t("loja.pausa:botao:1", c, "Retomar agora")
        t("loja.pausa:resposta:1", c, "Só a equipe pode retomar o prazo.")
        t("loja.pausa:resposta:2", c, "Este prazo já não está pausado.")
        t("loja.pausa:resposta:3", c, "❌ Use dentro do ticket do pedido.")
        if self.site:
            t("loja.pausa:resposta:4", c, "❌ Não achei esse pedido no site.")

        if self.site:
            c = "/evento"
            emb("evento", c, d("EVENTO", "DISPONÍVEL", "abra um ticket para pedir o seu", ["valor: `{valor}`"]), ["valor"])
            t("loja.evento:resposta:1", c, "✅ Evento postado: {link}", ["link"])
            t("loja.evento:resposta:2", c, "❌ O arquivo precisa ser uma imagem de até 10 MB.")
            t("loja.evento:resposta:3", c, "❌ Não consegui postar: {erro}", ["erro"])

        c = "/repasse"
        t("loja.repasse:descricao:1", c, texto_repasse, ["jogo", "servico", "valor", "prazo", "exploracao", "restricoes"], 1)
        t("loja.repasse:resposta:1", c, "❌ Falta preencher: {falta}. Não achei um pedido anterior neste ticket para completar sozinho.", ["falta"])
        t("loja.repasse:resposta:2", c, "✅ Repasse (**{jogo}** • **{metodo}**, valor {valor}) postado em {link}, marcando {cargo}!", ["jogo", "metodo", "valor", "link", "cargo"])
        t("loja.repasse:resposta:3", c, "❌ Não consegui postar: {erro}", ["erro"])
        t("loja.repasse:resposta:4", c, "❌ O cargo deste método ainda não foi escolhido. Escolha no site, no cantinho deste bot.")
        t("loja.repasse:resposta:5", c, "{farm} saiu deste ticket porque o pedido foi repassado.", ["farm"])

        c = "Formulário do /exploracao"
        t("loja.ficha:botao:1", c, "⚘१﹒⠀Preencher﹑ 𖹭")
        t("loja.ficha:resposta:1", c, "Este formulário está desligado.")
        t("loja.ficha:cor:1", c, self.cor, (), 0)
        c = "Passo a passo do /exploracao"
        emb("guia", c, d("PASSO", "A PASSO", "`{n}` de `{total}`⠀﹒⠀{titulo}", ["{texto}"]).replace(self.linha + "{texto}", "{texto}"), ["n", "total", "titulo", "texto", "botao"])
        t("loja.guia:botao:1", c, "Voltar")
        t("loja.guia:botao:2", c, "Próximo")
        t("loja.guia:resposta:1", c, "Este passo a passo mudou agora há pouco. Use o `/exploracao` de novo ✿")
        c = "Imagens do /exploracao"
        emb("imagens", c, d("EXPLORAÇÃO", "IMAGENS", "a equipe já vai conferir", ["enviadas por: {cliente}", "quantidade: `{n}`"]), ["cliente", "n"])
        t("loja.imagens:botao:1", c, "Enviar imagens")
        t("loja.imagens:janela:1", c, "Enviar imagens")
        t("loja.imagens:campo:1", c, "Suas imagens")
        t("loja.imagens:dica:1", c, "Até 10 de uma vez. Se tiver mais, é só apertar o botão de novo.")
        t("loja.imagens:resposta:1", c, "Mande as imagens aqui mesmo, no chat do ticket ✿")
        t("loja.imagens:resposta:2", c, "Não consegui receber estes arquivos: {nomes}. Mande só imagens, de até 10 MB cada.", ["nomes"])

        if not self.completo:
            return
        c = "/pedidogeral"
        t("loja.pedido:resposta:1", c, "ninguém ainda")
        t("loja.pedido:resposta:2", c, "❌ Canal inválido para postar o pedido.")
        t("loja.pedido:resposta:3", c, "✅ Pedido (**{jogo}** • **{metodo}**) postado em {link}, marcando {cargo}!", ["jogo", "metodo", "link", "cargo"])
        c = "Pedido finalizado do farm"
        emb("finalizado", c, d("PEDIDO", "FINALIZADO", "{avaliacao}" if self.avalia else "obrigada pelo trabalho!", [
            "pedido de: {farm}", "valor: `{valor}`{atraso}", "ticket: {ticket}", "serviço: `{servico}`", "tempo de finalização: `{tempo}`"]),
            ["farm", "valor", "atraso", "ticket", "servico", "tempo"] + (["avaliacao"] if self.avalia else []))
        t("loja.finalizado:descricao:atraso", c, "\n" + self.linha + "comissão anterior: ~~{antes}~~\n" + self.linha + "perdeu pelo atraso: `{perdeu}` (-{pct}%)", ["antes", "perdeu", "pct"])
        if self.avalia:
            t("loja.finalizado:resposta:1", c, "avaliação: aguardando o cliente…")
            t("loja.finalizado:resposta:2", c, "avaliação: {estrelas} • média do mês: {media}", ["estrelas", "media"])
        emb("pagamento", c, d("PAGAMENTO", "FARM", "previsto em até {dias} dias, com possibilidade de antecipação", ["data: `até {data}`"]), ["data", "dias"])
        t("loja.pagamento:campo_nome:1", c, "01⠀﹒⠀𖹭⠀﹒⠀﹕Pix﹕﹕")
        t("loja.pagamento:campo_nome:2", c, "02⠀﹒⠀𖹭⠀﹒⠀﹕Titular﹕﹕")
        emb("pago", "Pagamento do farm feito", d("PAGAMENTO", "PAGO", "obrigada pelo seu trabalho!", [
            "ticket: {ticket}", "valor: `{valor}`", "tempo: `{tempo}`", "pago em: `{data}`"]), ["ticket", "valor", "tempo", "data"], 0x57F287)
        c = "Tópico e Pix do farm"
        emb("topico", c, d("TÓPICO", "FARM", "seus pedidos finalizados e pagamentos saem aqui", ["farm: {farm}"]), ["farm"])
        t("loja.topico:resposta:1", c, "Use este comando dentro do tópico do farm.")
        t("loja.topico:resposta:2", c, "Pronto! Os pedidos finalizados de {farm} vão sair neste tópico ✿", ["farm"])
        t("loja.topico:resposta:3", c, "O farm {farm} ainda não tem um tópico com o Pix. O pedido ficou guardado e sai lá assim que ele se cadastrar, ou assim que você usar `/topicofarm` no tópico dele.", ["farm"])
        t("loja.topico:resposta:4", c, "Este ticket já foi finalizado: {link}\nSe o cliente pediu mais, registre com `/maispedido` e use o `/feedback` de novo.", ["link"])
        t("loja.topico:resposta:5", c, "Não consegui mandar o pedido no tópico do farm agora. Ele ficou guardado: use `/topicofarm` no tópico dele para tentar de novo.")
        if self.cadastro:
            emb("cadastro", c, d("CADASTRO", "FARM", "clique no botão para cadastrar seu Pix", ["seu tópico é criado no fórum dos farms", "os pedidos finalizados e os pagamentos saem nele"]), [])
            t("loja.cadastro:janela:1", c, "Cadastro do farm")
            t("loja.cadastro:botao:1", c, "Cadastrar meu Pix")
            t("loja.cadastro:resposta:1", c, "❌ O fórum dos farms ainda não foi escolhido. Avise a administração (site, em Servidor e padrões).")
            t("loja.cadastro:resposta:2", c, "✅ Tudo pronto! Seu tópico: {topico}", ["topico"])
            t("loja.cadastro:resposta:3", c, "❌ Não consegui criar o tópico: {erro}", ["erro"])
            t("loja.cadastro:resposta:4", c, "✅ Painel enviado!")
            t("loja.cadastro:resposta:5", c, "Só os farms e a equipe podem se cadastrar aqui.")

    def textos(self) -> list[dict]:
        """Catálogo para o site, no formato do TEXTOS_CANTINHO."""
        return [{"k": k, "g": g, "p": k.split(":")[1], "e": e, "x": repr(x), "v": v} for k, (g, e, x, v) in self.modelos.items()]

    def listas(self) -> list[dict]:
        return [dict(chave="dias_pagamento_farm", rotulo="Dias para pagar o farm", tipo="numero", var="DIAS_PAGAMENTO_FARM"),
                dict(chave="atraso_por_dia", rotulo="Atraso do farm: % por dia (0 = não desconta)", tipo="numero", var="ATRASO_POR_DIA", min=0)] if self.completo else []

    def tx(self, chave: str, **v) -> str:
        return TX(chave, preencher(self.modelos[chave][2], v), **v)

    def embed(self, nome: str, **v) -> discord.Embed:
        return discord.Embed(description=self.tx(f"loja.{nome}:descricao:1", **v)[:4096],
                             color=TXC(f"loja.{nome}:cor:1", self.modelos[f"loja.{nome}:cor:1"][2]))

    # ---- utilidades
    def brl(self, v: float) -> str:
        return self.g["formatar_brl_mp"](v)

    async def ler(self, sql: str, args=()) -> list:
        async with aiosqlite.connect(self.g["DB_LOJA"]) as db:
            async with db.execute(sql, args) as cur:
                return list(await cur.fetchall())

    async def gravar(self, sql: str, args=()) -> int:
        async with aiosqlite.connect(self.g["DB_LOJA"]) as db:
            cur = await db.execute(sql, args)
            await db.commit()
            return cur.rowcount

    def equipe(self, it: discord.Interaction) -> bool:
        return self.g["usuario_eh_equipe"](it)

    def aviso_embed(self, texto: str) -> discord.Embed:
        return discord.Embed(description=texto[:4096], color=self.cor)

    async def aviso(self, it: discord.Interaction, texto: str, **k):
        manda = it.followup.send if it.response.is_done() else it.response.send_message
        await manda(embed=self.aviso_embed(texto), ephemeral=True, **k)

    @staticmethod
    def cliente_do(canal) -> int | None:
        m = re.search(r"Ticket de (\d+)", getattr(canal, "topic", None) or "")
        return int(m[1]) if m else None

    @staticmethod
    def hoje():
        return datetime.now(FUSO).date()

    async def iniciar(self):
        """Chame no setup_hook, antes de retomar os pagamentos."""
        async with aiosqlite.connect(self.g["DB_LOJA"]) as db:
            await db.executescript("""
                CREATE TABLE IF NOT EXISTS pausas_farm (id INTEGER PRIMARY KEY AUTOINCREMENT, chave INTEGER NOT NULL, de TEXT NOT NULL,
                    ate TEXT NOT NULL, motivo TEXT, por INTEGER NOT NULL, em REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS carrinhos (id INTEGER PRIMARY KEY AUTOINCREMENT, guild_id INTEGER NOT NULL, canal_id INTEGER NOT NULL,
                    msg_id INTEGER, cliente_id INTEGER, autor_id INTEGER NOT NULL, itens TEXT NOT NULL, cupom TEXT, pct REAL NOT NULL DEFAULT 0,
                    cupom_ok INTEGER NOT NULL DEFAULT 1, status TEXT NOT NULL DEFAULT 'aberto', payment_id TEXT, em REAL NOT NULL);
                CREATE TABLE IF NOT EXISTS cupons_usados (carrinho INTEGER PRIMARY KEY, codigo TEXT NOT NULL, cliente_id INTEGER, em REAL NOT NULL,
                    pago INTEGER NOT NULL DEFAULT 0);
                CREATE TABLE IF NOT EXISTS pedidos_farm (msg_id INTEGER PRIMARY KEY, canal_id INTEGER NOT NULL, servico TEXT, valor TEXT, prazo TEXT,
                    farm_id INTEGER, assumido_em REAL);
                CREATE TABLE IF NOT EXISTS imagens_farm (canal_id INTEGER PRIMARY KEY, nome TEXT NOT NULL, dados BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS pedidos_geral (msg_id INTEGER PRIMARY KEY, dados TEXT NOT NULL);
                UPDATE carrinhos SET status = 'aberto' WHERE status = 'gerando';
            """)
            if self.completo:
                await db.executescript("""
                    CREATE TABLE IF NOT EXISTS farm_topicos (farm_id INTEGER PRIMARY KEY, topico_id INTEGER NOT NULL);
                    CREATE TABLE IF NOT EXISTS farm_dados (farm_id INTEGER PRIMARY KEY, titular TEXT, pix TEXT);
                    CREATE TABLE IF NOT EXISTS finalizados_farm (canal_id INTEGER PRIMARY KEY, farm_id INTEGER NOT NULL, ticket TEXT, valor TEXT,
                        atraso TEXT, servico TEXT, tempo TEXT, valor_final REAL, topico_id INTEGER, msg_id INTEGER, pago_em REAL, criado_em REAL);
                """)
            async with db.execute("SELECT 1 FROM sqlite_master WHERE name = 'finalizados_farm'") as cur:
                tem = await cur.fetchone()
            if tem:  # um ticket pode ter vários pedidos: ticket_id é o canal, pedidos são os que já foram para o tópico
                for coluna in ("ticket_id INTEGER", "pedidos TEXT"):
                    try:
                        await db.execute(f"ALTER TABLE finalizados_farm ADD COLUMN {coluna}")
                    except aiosqlite.OperationalError:
                        pass
                await db.execute("UPDATE finalizados_farm SET ticket_id = canal_id WHERE ticket_id IS NULL AND canal_id > 0")
            await db.execute("DELETE FROM cupons_usados WHERE pago = 0 AND carrinho IN (SELECT id FROM carrinhos WHERE status = 'aberto')")
            await db.commit()
        if self.completo:  # o que estava em aberto antes de o bot reiniciar volta para a memória
            for msg_id, canal_id, farm_id in await self.ler("SELECT msg_id, canal_id, farm_id FROM pedidos_farm"):
                if farm_id is None:
                    self.g["pedidos_ativos"][msg_id] = canal_id
                elif farm_id not in self.g["responsaveis_ticket"].setdefault(canal_id, []):
                    self.g["responsaveis_ticket"][canal_id].append(farm_id)

    # ==========================================================================
    # Comandos
    # ==========================================================================
    def _comandos(self):
        loja, tree = self, self.bot.tree
        jogos = [app_commands.Choice(name=n, value=s) for n, s in self.g["JOGOS_PEDIDO"]]
        metodos = [app_commands.Choice(name="Manual", value="manual"), app_commands.Choice(name="Script", value="script")]

        @tree.command(name="carrinho", description="Monta o carrinho: pedido e valor" + (", cupom" if self.cupom else "") + " e o Pix para pagar")
        @app_commands.guild_only()
        @app_commands.describe(pedido="Sem preencher, você escolhe pela tabela. Ou escreva. Ex: 10 giros", valor="Só se você escreveu o pedido. Ex: 25,00")
        async def cmd_carrinho(it: discord.Interaction, pedido: app_commands.Range[str, 1, 100] | None = None, valor: str | None = None):
            await loja.comando_carrinho(it, pedido, valor)

        @tree.command(name="pix", description="Gera uma cobrança Pix automática via Mercado Pago")
        @app_commands.guild_only()
        @app_commands.describe(valor="Valor da cobrança (ex: 25,00 ou 25.50)", descricao="Descrição do serviço")
        async def cmd_pix(it: discord.Interaction, valor: str, descricao: app_commands.Range[str, 1, 200] = f"Serviço {self.nome}"):
            await loja.comando_pix(it, valor, descricao)

        @tree.command(name="maispedido", description="Registra outro pedido neste ticket, para o farm que já assumiu")
        @app_commands.guild_only()
        @app_commands.describe(servico="O que o cliente pediu a mais. Ex: 20 giros", valor="Quanto o farm recebe, inteiro. Ex: 15,30",
                               prazo="Ex: 3 dias (ou -)", farm="Sem preencher, vale o farm que assumiu este ticket")
        async def cmd_mais_pedido(it: discord.Interaction, servico: app_commands.Range[str, 1, 300], valor: str,
                                  prazo: app_commands.Range[str, 1, 100] = "-", farm: discord.Member | None = None):
            await loja.comando_mais_pedido(it, servico, valor, prazo, farm)

        if self.site:
            @tree.command(name="evento", description="Posta um evento neste canal: imagem, valor e menção")
            @app_commands.guild_only()
            @app_commands.rename(mencao="menção")
            @app_commands.describe(imagem="Imagem do evento", valor="Ex: 18,00", mencao="Cargo que vai ser marcado")
            async def cmd_evento(it: discord.Interaction, imagem: discord.Attachment, valor: app_commands.Range[str, 1, 100], mencao: discord.Role):
                await loja.comando_evento(it, imagem, valor, mencao)

            @tree.command(name="pausar", description="Pausa o prazo do farm por alguns dias (ex.: conta banida)")
            @app_commands.guild_only()
            @app_commands.describe(dias="Quantos dias não contam, começando hoje", motivo="Opcional. Ex: ban de 7 dias",
                                   pedido_site="Só para pedido do site: o número dele. Ex: 12")
            async def cmd_pausar(it: discord.Interaction, dias: app_commands.Range[int, 1, 90],
                                 motivo: app_commands.Range[str, 1, 200] | None = None, pedido_site: app_commands.Range[int, 1, 999999] | None = None):
                await loja.comando_pausar(it, dias, motivo, pedido_site)
        else:
            @tree.command(name="pausar", description="Pausa o prazo do farm por alguns dias (ex.: conta banida)")
            @app_commands.guild_only()
            @app_commands.describe(dias="Quantos dias não contam, começando hoje", motivo="Opcional. Ex: ban de 7 dias")
            async def cmd_pausar(it: discord.Interaction, dias: app_commands.Range[int, 1, 90], motivo: app_commands.Range[str, 1, 200] | None = None):
                await loja.comando_pausar(it, dias, motivo, None)

        @tree.command(name="repasse", description="Repassa o pedido deste ticket para outro farm pegar")
        @app_commands.guild_only()
        @app_commands.describe(
            jogo="Sem preencher, vale o do pedido anterior", metodo="Sem preencher, vale o do pedido anterior",
            servico="O que falta fazer. Sem preencher, vale o do pedido anterior", valor="Quanto o novo farm recebe. Sem preencher, vale o do pedido anterior",
            prazo="Prazo do novo farm", exploracao="Mapa / Exploração", restricoes="Ex: Não gastar resinas",
            farm_anterior="Quando outro farm pegar, o anterior sai do ticket ou continua?",
            ticket="Ticket do cliente. Sem preencher, vale o canal onde você está")
        @app_commands.choices(jogo=jogos, metodo=metodos, farm_anterior=[
            app_commands.Choice(name="Sai do ticket", value="sai"), app_commands.Choice(name="Continua no ticket", value="fica")])
        async def cmd_repasse(it: discord.Interaction, jogo: app_commands.Choice[str] | None = None, metodo: app_commands.Choice[str] | None = None,
                              servico: str | None = None, valor: str | None = None, prazo: str | None = None, exploracao: str | None = None,
                              restricoes: str | None = None, farm_anterior: app_commands.Choice[str] | None = None,
                              ticket: discord.TextChannel | None = None):
            await loja.comando_repasse(it, jogo, metodo, dict(servico=servico, valor=valor, prazo=prazo, exploracao=exploracao, restricoes=restricoes),
                                       not farm_anterior or farm_anterior.value == "sai", ticket or it.channel)

        if not self.completo:
            return

        @tree.command(name="pedidogeral", description="Posta um pedido para os farms: escolha o jogo e o método")
        @app_commands.guild_only()
        @app_commands.describe(jogo="Jogo do pedido", metodo="Manual ou Script", servico="Ex: 65 giros", valor="Ex: R$61,00", prazo="Ex: 8 dias (ou -)",
                               exploracao="Mapa / Exploração (ou -)", restricoes="Ex: Não gastar resinas (ou -)",
                               ticket="Ticket do cliente. Sem preencher, vale o canal onde você está")
        @app_commands.choices(jogo=jogos, metodo=metodos)
        async def cmd_pedido_geral(it: discord.Interaction, jogo: app_commands.Choice[str], metodo: app_commands.Choice[str], servico: str, valor: str,
                                   prazo: str = "-", exploracao: str = "-", restricoes: str = "-", ticket: discord.TextChannel | None = None):
            await it.response.defer(ephemeral=True)
            d = {"jogo": jogo.name, "sigla": jogo.value, "metodo": metodo.value, "metodo_nome": metodo.name, "servico": servico, "valor": valor,
                 "prazo": prazo, "exploracao": exploracao, "restricoes": restricoes}
            msg = await loja._postar_pedido(it, d, ticket or it.channel)
            if msg:
                await loja.aviso(it, loja.tx("loja.pedido:resposta:3", jogo=jogo.name, metodo=metodo.name, link=msg.jump_url, cargo=f"<@&{d['cargo']}>"))

        @tree.command(name="topicofarm", description="Liga este tópico ao farm, para os pedidos finalizados dele saírem aqui")
        @app_commands.guild_only()
        @app_commands.describe(farm="De quem é este tópico")
        async def cmd_topico_farm(it: discord.Interaction, farm: discord.Member):
            if not isinstance(it.channel, discord.Thread):
                return await loja.aviso(it, loja.tx("loja.topico:resposta:1"))
            await it.response.defer(ephemeral=True)
            await loja.ligar_topico(farm.id, it.channel.id)
            await loja.aviso(it, loja.tx("loja.topico:resposta:2", farm=farm.mention))

        if self.cadastro:
            @tree.command(name="paineltopico", description="Envia o botão para o farm cadastrar o Pix e criar o tópico dele")
            @app_commands.guild_only()
            async def cmd_painel_topico(it: discord.Interaction):
                await it.response.defer(ephemeral=True)
                await it.channel.send(embed=loja.embed("cadastro"), view=loja._botoes([("loja:cadastro", loja.tx("loja.cadastro:botao:1"), "", "secondary")]))
                await loja.aviso(it, loja.tx("loja.cadastro:resposta:4"))

    # ---- botões
    @staticmethod
    def _botoes(lista) -> ui.View:
        """lista: (custom_id, texto, emoji, estilo). Quem responde é o _clique, então funcionam depois de reiniciar."""
        v = ui.View(timeout=None)
        for cid, texto, emoji, estilo, *resto in lista:
            v.add_item(ui.Button(custom_id=cid, label=texto[:80], emoji=emoji or None, style=discord.ButtonStyle[estilo], disabled=bool(resto and resto[0])))
        v.stop()
        return v

    async def _clique(self, it: discord.Interaction):
        cid = str((it.data or {}).get("custom_id") or "") if it.type == discord.InteractionType.component else ""
        if not cid.startswith("loja:"):
            return
        partes = cid.split(":")
        try:
            if partes[1] == "esc":
                await self._clique_escolha(it, partes[2], int(partes[3]), partes[4], partes[5])
            elif partes[1] == "cart":
                await self._clique_carrinho(it, partes[2], int(partes[3]))
            elif partes[1] == "retomar":
                await self._retomar(it, int(partes[2]))
            elif partes[1] == "exploracao":
                ficha = self.ficha_exploracao()
                if not ficha:
                    return await self.aviso(it, self.tx("loja.ficha:resposta:1"))
                await it.response.send_modal(ModalExploracao(self, ficha))
            elif partes[1] == "guia":
                await self._clique_guia(it, partes[2], int(partes[3]))
            elif partes[1] == "login":
                if it.user.id not in (int(partes[2]), self.cliente_do(it.channel)) and not self.equipe(it):
                    return await self.aviso(it, self.tx("loja.login:resposta:1"))
                await it.response.send_modal(ModalEditarLogin(self, it.message))
            elif partes[1] == "imagens":
                if not hasattr(ui, "FileUpload"):  # discord.py antigo na hospedagem
                    return await self.aviso(it, self.tx("loja.imagens:resposta:1"))
                await it.response.send_modal(ModalImagens(self))
            elif partes[1] == "cadastro" and self.cadastro:
                if not (self.equipe(it) or self.g["usuario_eh_farm"](it)):
                    return await self.aviso(it, self.tx("loja.cadastro:resposta:5"))
                await it.response.send_modal(ModalPixFarm(self))
        except discord.HTTPException as e:
            print(f"[Loja] {cid}: {str(e)[:200]}")

    # ==========================================================================
    # Formulário do /exploracao
    # ==========================================================================
    def ficha_exploracao(self) -> dict | None:
        s = self.g["CANTINHO"].secao("exploracao")
        return s if s.get("ativo") and s.get("perguntas") else None

    def botao_exploracao(self) -> dict:
        """Argumentos a mais do /exploracao: os botões ligados no site, em Cantinho > Exploração."""
        botoes = []
        if self.g["CANTINHO"].secao("exploracao").get("imagens", True):
            botoes.append(("loja:imagens", self.tx("loja.imagens:botao:1"), "📷", "secondary"))
        if self.ficha_exploracao():
            botoes.insert(0, ("loja:exploracao", self.tx("loja.ficha:botao:1"), "", "primary"))
        for g in reversed(self.guias()):
            botoes.insert(0, (f"loja:guia:{g['id']}:0", g["nome"], g.get("emoji"), "secondary"))
        return {"view": self._botoes(botoes)} if botoes else {}

    def guias(self) -> list[dict]:
        """Os passo a passo montados no site, em Cantinho > Exploração."""
        return [g for g in self.g["CANTINHO"].secao("exploracao").get("guias") or [] if g.get("passos")][:5]

    async def _clique_guia(self, it: discord.Interaction, gid: str, n: int):
        """Um passo por vez, só para quem clicou. Voltar e Próximo trocam a mesma mensagem."""
        g = next((x for x in self.guias() if x["id"] == gid), None)
        if not g:
            return await self.aviso(it, self.tx("loja.guia:resposta:1"))
        total = len(g["passos"])
        n = max(0, min(n, total - 1))
        p = g["passos"][n]
        e = self.embed("guia", n=str(n + 1), total=str(total), titulo=p.get("titulo") or g["nome"], texto=p.get("texto") or "", botao=g["nome"])
        if not p.get("texto"):  # só imagem: tira a linha vazia e o enfeite que ficaria repetido
            e.description = re.sub(r"^(.+)\n\s*\1$", r"\1", e.description, flags=re.M)
        if p.get("imagem"):
            e.set_image(url=p["imagem"])
        v = self._botoes([(f"loja:guia:{gid}:{n - 1}", self.tx("loja.guia:botao:1"), "◀️", "secondary", n == 0),
                          (f"loja:guia:{gid}:{n + 1}", self.tx("loja.guia:botao:2"), "▶️", "primary", n == total - 1)]) if total > 1 else None
        if it.message and it.message.flags.ephemeral:
            return await it.response.edit_message(embed=e, view=v)
        await it.response.send_message(embed=e, ephemeral=True, **({"view": v} if v else {}))

    # ---- corrigir a ficha de login
    def botao_login(self, quem: int) -> ui.View:
        return self._botoes([(f"loja:login:{quem}", self.tx("loja.login:botao:1"), "✏️", "secondary")])

    @staticmethod
    def _eh_imagem(a) -> bool:
        return (a.content_type or "").startswith("image/") or bool(re.search(r"\.(png|jpe?g|webp|gif)$", a.filename or "", re.I))

    async def receber_imagens(self, it: discord.Interaction, arquivos: list):
        """Junta as imagens do cliente numa mensagem só (ou em mais, se forem pesadas demais para uma)."""
        await it.response.defer(ephemeral=True, thinking=True)
        limite = min(it.guild.filesize_limit, 25_000_000) if it.guild else 10_000_000
        lotes, fora, peso = [[]], [], 0
        for a in arquivos[:10]:
            if not self._eh_imagem(a) or a.size > limite:
                fora.append(a.filename)
                continue
            try:
                dados = await a.read()
            except discord.HTTPException:
                fora.append(a.filename)
                continue
            if lotes[-1] and peso + len(dados) > 20_000_000:
                lotes.append([])
                peso = 0
            ext = re.search(r"\.(png|jpe?g|webp|gif)$", a.filename or "", re.I)
            lotes[-1].append((f"imagem{sum(map(len, lotes)) + 1}{ext[0].lower() if ext else '.png'}", dados, a.filename))
            peso += len(dados)
        total = sum(map(len, lotes))
        for n, lote in enumerate(l for l in lotes if l):
            e = self.embed("imagens", cliente=it.user.mention, n=str(total))
            galeria = ui.MediaGallery(*[discord.MediaGalleryItem(f"attachment://{nome}") for nome, _, _ in lote])
            v = ui.LayoutView(timeout=None)
            v.add_item(ui.Container(*([] if n else [ui.TextDisplay(e.description[:3800])]), galeria, accent_colour=e.colour))
            try:
                await it.channel.send(view=v, files=[discord.File(io.BytesIO(d), filename=nome) for nome, d, _ in lote], allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException as erro:
                print(f"[Exploração] imagens: {str(erro)[:200]}")
                fora += [original for _, _, original in lote]
        if fora:
            return await self.aviso(it, self.tx("loja.imagens:resposta:2", nomes=", ".join(f"`{limpo(x, 60)}`" for x in fora)))
        await it.delete_original_response()

    # ---- a última imagem do ticket, que vai junto com o pedido finalizado
    async def guardar_imagem(self, canal: discord.TextChannel, chave: int = 0, desde: float = 0):
        """Guarda a última imagem que alguém mandou antes do /feedback. O link do Discord morre quando o ticket fecha, então vai a imagem mesmo."""
        try:
            depois = datetime.fromtimestamp(desde, timezone.utc) if desde else None  # no segundo pedido, a foto do primeiro não vale
            async for m in canal.history(limit=500, after=depois, oldest_first=False):
                imagens = [a for a in m.attachments if self._eh_imagem(a) and a.size <= canal.guild.filesize_limit] if not m.author.bot else []
                if imagens:
                    a = imagens[-1]
                    await self.gravar("INSERT OR REPLACE INTO imagens_farm VALUES (?, ?, ?)", (chave or canal.id, a.filename, await a.read()))
                    return
        except discord.HTTPException as e:
            print(f"[Finalizado] imagem de {canal.id}: {str(e)[:200]}")

    async def mandar_imagem(self, canal_id: int, topico: discord.Thread):
        r = await self.ler("SELECT nome, dados FROM imagens_farm WHERE canal_id = ?", (canal_id,))
        if not r:
            return
        try:
            await topico.send(file=discord.File(io.BytesIO(r[0][1]), filename=r[0][0]))
            await self.gravar("DELETE FROM imagens_farm WHERE canal_id = ?", (canal_id,))
        except discord.HTTPException as e:
            print(f"[Finalizado] imagem de {canal_id}: {str(e)[:200]}")

    # ==========================================================================
    # Carrinho
    # ==========================================================================
    _COL = "id, guild_id, canal_id, msg_id, cliente_id, autor_id, itens, cupom, pct, cupom_ok, status, payment_id"

    async def carrinho(self, onde: str, args) -> dict | None:
        r = await self.ler(f"SELECT {self._COL} FROM carrinhos WHERE {onde} ORDER BY id DESC LIMIT 1", args)
        return dict(zip(self._COL.split(", "), r[0])) | {"itens": json.loads(r[0][6])} if r else None

    @staticmethod
    def conta(c: dict) -> tuple[float, float, float]:
        """(subtotal, desconto, total)"""
        sub = round(sum(i["valor"] for i in c["itens"]), 2)
        desc = round(sub * c["pct"] / 100 + 1e-9, 2) if c["cupom"] and c["cupom_ok"] else 0.0
        return sub, desc, round(sub - desc, 2)

    def _envio_carrinho(self, c: dict) -> dict:
        sub, desc, total = self.conta(c)
        conta = []
        if c["cupom"]:
            conta.append(self.tx("loja.carrinho:descricao:subtotal", valor=self.brl(sub)))
            conta.append(self.tx("loja.carrinho:descricao:cupom", codigo=c["cupom"], pct=f"{c['pct']:g}", valor=self.brl(desc)) if c["cupom_ok"]
                         else self.tx("loja.carrinho:descricao:cupom2", codigo=c["cupom"], pct=f"{c['pct']:g}"))
        conta.append(self.tx("loja.carrinho:descricao:total", valor=self.brl(total)))
        fase = {"gerando": "aguardando"}.get(c["status"], c["status"])
        e = self.embed("carrinho", cliente=f"<@{c['cliente_id']}>" if c["cliente_id"] else "-", total=self.brl(total), conta="\n".join(conta),
                       itens="\n".join(self.tx("loja.carrinho:descricao:item", pedido=i["pedido"], valor=self.brl(i["valor"])) for i in c["itens"]),
                       status=self.tx(f"loja.carrinho:resposta:{fase}"))
        if fase == "pago":
            e.colour = 0x57F287
        if fase != "aberto":
            return {"embed": e, "view": None}
        b = lambda acao, emoji, estilo, fora=False: (f"loja:cart:{acao}:{c['id']}", self.tx(f"loja.carrinho:botao:{acao}"), emoji, estilo, fora)
        botoes = [b("confirmar", "💸", "success", bool(c["cupom"] and not c["cupom_ok"]))]
        if self.cupom:
            botoes.append(b("tirarcupom", "🎟️", "secondary") if c["cupom"] else b("cupom", "🎟️", "primary"))
            if c["cupom"] and not c["cupom_ok"]:
                botoes.append(b("aprovar", "✅", "secondary"))
        botoes += [b("mais", "➕", "secondary"), b("menos", "➖", "secondary")]
        return {"embed": e, "view": self._botoes(botoes)}

    async def _redesenhar(self, cid: int):
        c = await self.carrinho("id = ?", (cid,))
        canal = self.bot.get_channel(c["canal_id"]) if c else None
        if not canal or not c["msg_id"]:
            return
        try:
            await canal.get_partial_message(c["msg_id"]).edit(**self._envio_carrinho(c), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            print(f"[Carrinho] não consegui atualizar {cid}: {str(e)[:200]}")

    def _ler_item(self, pedido, valor) -> dict | None:
        v = valor_numero(valor)
        if v is None or not 0.01 <= round(v, 2) <= 100000 or not limpo(pedido, 100):
            return None
        return {"id": uuid.uuid4().hex[:8], "pedido": limpo(pedido, 100), "valor": round(v, 2)}

    async def comando_carrinho(self, it: discord.Interaction, pedido: str | None, valor: str | None):
        if not isinstance(it.channel, discord.TextChannel):
            return await it.response.send_message(TX("cmd_pix:resposta:c8f31118", "❌ Use este comando dentro de um canal de ticket."), ephemeral=True)
        if not pedido and not valor:
            return await self.mostrar_escolha(it, 0, novo=True)
        item = self._ler_item(pedido, valor)
        if not item:
            return await it.response.send_message(TX("cmd_pix:resposta:5ef03875", "❌ Valor inválido. Exemplo: `25,00` ou `15.50`."), ephemeral=True)
        await it.response.defer()
        _, erro = await self._somar(it, 0, [item], it.followup.send)
        if erro:
            await self.aviso(it, erro)

    async def comando_pix(self, it: discord.Interaction, valor: str, descricao: str):
        """O Pix direto: valor e descrição, sem carrinho."""
        if not isinstance(it.channel, discord.TextChannel):
            return await it.response.send_message(TX("cmd_pix:resposta:c8f31118", "❌ Use este comando dentro de um canal de ticket."), ephemeral=True)
        num = self.g["parse_valor_mp"](valor)
        if num is None:
            return await it.response.send_message(TX("cmd_pix:resposta:5ef03875", "❌ Valor inválido. Exemplo: `25,00` ou `15.50`."), ephemeral=True)
        await it.response.defer()
        try:
            dados = await self._gerar_pix(it, num, descricao, it.user.id, self.cliente_do(it.channel), it.followup.send)
        except Exception as e:
            print(f"[Pix] {type(e).__name__}: {str(e)[:300]}")
            return await it.followup.send(TX("cmd_pix:resposta:ec96de5a", f"❌ Erro ao gerar Pix: `{str(e)[:300]}`", erro=str(e)[:300]), ephemeral=True)
        self.g["iniciar_monitoramento_pagamento"](dados)

    async def _somar(self, it: discord.Interaction, cid: int, itens: list[dict], mandar=None) -> tuple[int, str]:
        """Põe os itens no carrinho e devolve (carrinho, erro). cid 0: o que estiver aberto no canal, ou um novo."""
        async with self.trava:
            c = await self.carrinho("id = ? AND status = 'aberto'", (cid,)) if cid else await self.carrinho("canal_id = ? AND status = 'aberto'", (it.channel.id,))
            if cid and not c:
                return cid, self.tx("loja.carrinho:resposta:1")
            if len(itens) + len(c["itens"] if c else []) > MAX_ITENS:
                return cid, self.tx("loja.carrinho:resposta:6", n=MAX_ITENS)
            if c:
                await self.gravar("UPDATE carrinhos SET itens = ? WHERE id = ? AND status = 'aberto'", (json.dumps(c["itens"] + itens, ensure_ascii=False), c["id"]))
                novo, antiga = c["id"], c["msg_id"]
            else:
                antiga = None
                async with aiosqlite.connect(self.g["DB_LOJA"]) as db:
                    cur = await db.execute("INSERT INTO carrinhos (guild_id, canal_id, cliente_id, autor_id, itens, em) VALUES (?, ?, ?, ?, ?, ?)", (
                        it.guild.id, it.channel.id, self.cliente_do(it.channel), it.user.id, json.dumps(itens, ensure_ascii=False), time.time()))
                    await db.commit()
                    novo = cur.lastrowid
            if not cid:
                c = await self.carrinho("id = ?", (novo,))
                cliente = c["cliente_id"]
                k = dict(content=f"<@{cliente}>" if cliente else None, **self._envio_carrinho(c), allowed_mentions=discord.AllowedMentions(
                    users=[discord.Object(cliente)] if cliente and not antiga else False, roles=False, everyone=False))
                msg = await mandar(wait=True, **k) if mandar else await it.channel.send(**k)
                await self.gravar("UPDATE carrinhos SET msg_id = ? WHERE id = ?", (msg.id, novo))
        if cid:
            await self._redesenhar(cid)
        elif antiga:  # o carrinho desce para o fim do chat, sem deixar dois
            try:
                await it.channel.get_partial_message(antiga).delete()
            except discord.HTTPException:
                pass
        return novo, ""

    # ---- escolher pela tabela
    def catalogo(self) -> list[dict]:
        """As tabelas do bot, com o que foi mudado no site, viradas em lista: tabela > categoria > itens."""
        cant, saida = self.g["CANTINHO"], []
        salvas = {t["id"]: t for t in cant._lista_cfg("tabelas")}
        base = cant._tabelas_info(cant.guild())
        um_so = lambda t: next(iter(m), "") if len(m := {x for x in ("script", "manual") if x in _simples(t)}) == 1 else ""
        for t in [salvas.get(x["id"], x) for x in base] + [t for i, t in salvas.items() if i not in {x["id"] for x in base}]:
            geral, cats = um_so(t["id"]) or um_so(t.get("nome")) or um_so(sem_enfeite(_texto_da_msg(t.get("inicio")))), []
            for c in t.get("itens") or []:
                nome, itens = sem_enfeite(c.get("rotulo")) or "Itens", ler_itens(_texto_da_msg(c.get("msg")))
                metodo = geral or um_so(nome)
                for parte in dict.fromkeys(i["parte"] for i in itens):
                    pacotes = _pacotes(itens, parte)
                    if len(pacotes) > 1:
                        itens.append({"nome": self.tx("loja.escolha:campo:4"), "valor": 0, "nota": "", "parte": parte, "giros": pacotes})
                cats.append(self._categoria(c["id"], nome, c.get("emoji"), itens, metodo))
            nome = sem_enfeite(t.get("nome")).replace("Setup Tabelas", "Tabela")
            saida.append({"h": _marca(t["id"]), "nome": f"{nome} ({geral.title()})" if geral and geral not in _simples(nome) else nome, "cats": [c for c in cats if c["itens"]]})
        saida += self._outros_jogos()
        return [t for t in saida if t["cats"]][:25]

    @staticmethod
    def _categoria(cid, nome: str, emoji, itens: list[dict], metodo: str) -> dict:
        partes = {i["parte"] for i in itens}
        for i in itens:
            onde = i["parte"].capitalize() if len(partes) > 1 and i["parte"] else nome
            i["rotulo"] = f"{onde}: {i['nome']}" if len(partes) > 1 and i["parte"] else i["nome"]
            raiz = _simples(onde)[:4]
            i["pedido"] = (i["nome"] if raiz in _simples(i["nome"]) and len(partes) == 1 else f"{onde}: {i['nome']}")[:88] + (f" ({metodo.title()})" if metodo else "")
            i["unidade"] = bool(re.search(r"\b(por|cada|unidade)\b", _simples(f"{i['nome']} {i['nota']}")))
            i["h"] = _marca(f"{i['rotulo']}|{i['valor']}|{i.get('giros')}")
        return {"h": _marca(cid), "nome": nome[:100], "emoji": emoji or "", "itens": itens}

    def _outros_jogos(self) -> list[dict]:
        """Honkai, Waves e ZZZ, quando o bot tem o tabelas_jogos.py."""
        mod = sys.modules.get("tabelas_jogos")
        if not mod:
            return []
        try:
            dados = mod._dados()
        except (OSError, ValueError) as e:
            print(f"[Carrinho] tabelas dos outros jogos: {e}")
            return []
        saida = []
        for chave, j in dados.items():
            for coluna, metodo in ((1, "script"), (2, "manual")) if j.get("metodos") else ((1, ""),):
                cats = []
                for c in j["cats"]:
                    itens = [{"nome": i[0], "valor": float(i[coluna]), "nota": i[3] if len(i) > 3 else "", "parte": g.get("t") or ""}
                             for g in c["grupos"] for i in g["itens"] if isinstance(i[coluna], (int, float)) and i[coluna] > 0]
                    cats.append(self._categoria(c["id"], c["nome"], c.get("emoji"), itens, metodo))
                saida.append({"h": _marca(f"{chave}|{metodo}"), "nome": j["nome"] + (f" ({metodo.title()})" if metodo else ""), "cats": [c for c in cats if c["itens"]]})
        return saida

    def item_da_tabela(self, i: dict, q: int) -> dict:
        if i.get("giros"):
            valor, pedido = valor_dos_giros(q, i["giros"]), i["pedido"].replace(i["nome"], f"{q} giros")
        else:
            valor, pedido = i["valor"] * q, f"{q}x {i['pedido']}" if q > 1 else i["pedido"]
        return {"id": uuid.uuid4().hex[:8], "pedido": limpo(pedido, 100), "valor": round(valor, 2)}

    def _envio_escolha(self, cid: int, tab: str, cat: str, aviso: str, emojis: bool) -> dict:
        lista = self.catalogo()
        t = next((x for x in lista if x["h"] == tab), None)
        c = next((x for x in t["cats"] if x["h"] == cat), None) if t else None
        v, fim = ui.View(timeout=None), f"{cid}:{t['h'] if t else '-'}:{c['h'] if c else '-'}"
        if lista:
            v.add_item(ui.Select(custom_id=f"loja:esc:tab:{fim}", placeholder=self.tx("loja.escolha:campo:1")[:150], options=[
                discord.SelectOption(label=x["nome"][:100], value=x["h"], default=x is t) for x in lista]))
        if t:
            cant = sys.modules["cantinho"]
            v.add_item(ui.Select(custom_id=f"loja:esc:cat:{fim}", placeholder=self.tx("loja.escolha:campo:2")[:150], options=[
                discord.SelectOption(label=x["nome"], value=x["h"], default=x is c, emoji=cant._emoji(x["emoji"]) if emojis and x["emoji"] else None) for x in t["cats"][:25]]))
        # o Discord aceita 25 por lista: tabela maior vira duas
        for n in range(0, min(len(c["itens"]), 50) if c else 0, 25):
            parte = c["itens"][n:n + 25]
            v.add_item(ui.Select(custom_id=f"loja:esc:item{n // 25}:{fim}", placeholder=self.tx("loja.escolha:campo:3")[:150], max_values=min(5, len(parte)), options=[
                discord.SelectOption(label=i["rotulo"][:100], value=f"{n + k}:{i['h']}",
                                     description=(" · ".join(x for x in ("" if i.get("giros") else self.brl(i["valor"]), i["nota"]) if x) or None)) for k, i in enumerate(parte)]))
        v.add_item(ui.Button(custom_id=f"loja:esc:mao:{fim}", label=self.tx("loja.escolha:botao:mao")[:80], emoji="✏️"))
        v.stop()
        return {"embed": self.embed("escolha", status=aviso or self.tx("loja.escolha:resposta:1")), "view": v}

    async def mostrar_escolha(self, it: discord.Interaction, cid: int, tab: str = "-", cat: str = "-", aviso: str = "", novo: bool = False):
        if novo and not self.catalogo():  # ainda sem tabela montada no site: vai direto para escrever
            return await it.response.send_modal(ModalItem(self, cid))
        for emojis in (True, False):  # emoji de um servidor em que o bot não está faz o Discord recusar a lista toda
            envio = self._envio_escolha(cid, tab, cat, aviso, emojis)
            try:
                if novo:
                    return await it.response.send_message(**envio, ephemeral=True)
                return await it.response.edit_message(**envio)
            except discord.HTTPException as e:
                if not emojis or e.status != 400:
                    raise

    async def _clique_escolha(self, it: discord.Interaction, acao: str, cid: int, tab: str, cat: str):
        if not self.equipe(it):
            return await self.aviso(it, self.tx("loja.carrinho:resposta:3"))
        valores = (it.data or {}).get("values") or []
        if acao == "mao":
            return await it.response.send_modal(ModalItem(self, cid))
        if acao == "tab":
            return await self.mostrar_escolha(it, cid, *valores[:1])
        if acao == "cat":
            return await self.mostrar_escolha(it, cid, tab, *valores[:1])
        t = next((x for x in self.catalogo() if x["h"] == tab), None)
        itens = next((x["itens"] for x in t["cats"] if x["h"] == cat), []) if t else []
        escolhidos = []
        for v in valores[:5]:
            n, _, h = v.partition(":")
            if not n.isdigit() or int(n) >= len(itens) or itens[int(n)]["h"] != h:  # o valor mudou no site com a lista aberta
                return await self.mostrar_escolha(it, cid, tab, cat, self.tx("loja.escolha:resposta:4"))
            escolhidos.append(itens[int(n)])
        if any(i["unidade"] or i.get("giros") for i in escolhidos):
            return await it.response.send_modal(ModalQuantidade(self, cid, tab, cat, escolhidos))
        await self.por_da_tabela(it, cid, tab, cat, [self.item_da_tabela(i, 1) for i in escolhidos])

    async def por_da_tabela(self, it: discord.Interaction, cid: int, tab: str, cat: str, itens: list[dict]):
        novo, erro = await self._somar(it, cid, itens)
        await self.mostrar_escolha(it, novo, tab, cat, erro or self.tx("loja.escolha:resposta:2", itens=", ".join(f"`{i['pedido']}`" for i in itens)))

    async def _clique_carrinho(self, it: discord.Interaction, acao: str, cid: int):
        c = await self.carrinho("id = ? AND status = 'aberto'", (cid,))
        if not c or c["canal_id"] != it.channel_id:
            return await self.aviso(it, self.tx("loja.carrinho:resposta:1"))
        equipe = self.equipe(it)
        if acao in ("mais", "menos", "menos_sel", "aprovar") and not equipe:
            return await self.aviso(it, self.tx("loja.carrinho:resposta:3"))
        if not equipe and c["cliente_id"] and c["cliente_id"] != it.user.id:
            return await self.aviso(it, self.tx("loja.carrinho:resposta:2"))
        if not equipe and not c["cliente_id"]:  # canal que não é ticket: o cliente é quem usou o carrinho primeiro
            await self.gravar("UPDATE carrinhos SET cliente_id = ? WHERE id = ? AND cliente_id IS NULL", (it.user.id, cid))
        if acao == "mais":
            await self.mostrar_escolha(it, cid, novo=True)
        elif acao == "cupom" and self.cupom:
            await it.response.send_modal(ModalCupom(self, cid))
        elif acao == "menos":
            v = ui.View(timeout=None)
            v.add_item(ui.Select(custom_id=f"loja:cart:menos_sel:{cid}", options=[
                discord.SelectOption(label=i["pedido"][:100], value=i["id"], description=self.brl(i["valor"])) for i in c["itens"]]))
            v.stop()
            await self.aviso(it, self.tx("loja.carrinho:resposta:4"), view=v)
        elif acao == "menos_sel":
            await self._tirar_item(it, cid, ((it.data or {}).get("values") or [""])[0])
        elif acao in ("tirarcupom", "aprovar"):
            await it.response.defer()
            await self.gravar("UPDATE carrinhos SET cupom = NULL, pct = 0, cupom_ok = 1 WHERE id = ? AND status = 'aberto'" if acao == "tirarcupom"
                              else "UPDATE carrinhos SET cupom_ok = 1 WHERE id = ? AND status = 'aberto'", (cid,))
            await self._redesenhar(cid)
        elif acao == "confirmar":
            await self._confirmar(it, cid)

    async def somar_item(self, it: discord.Interaction, cid: int, pedido: str, valor: str):
        item = self._ler_item(pedido, valor)
        if not item:
            return await it.response.send_message(TX("cmd_pix:resposta:5ef03875", "❌ Valor inválido. Exemplo: `25,00` ou `15.50`."), ephemeral=True)
        await it.response.defer()
        _, erro = await self._somar(it, cid, [item])
        if erro:
            await self.aviso(it, erro)

    async def _tirar_item(self, it: discord.Interaction, cid: int, item: str):
        async with self.trava:
            c = await self.carrinho("id = ? AND status = 'aberto'", (cid,))
            if not c:
                return await self.aviso(it, self.tx("loja.carrinho:resposta:1"))
            resto = [i for i in c["itens"] if i["id"] != item]
            await self.gravar("UPDATE carrinhos SET itens = ?, status = ? WHERE id = ? AND status = 'aberto'",
                              (json.dumps(resto, ensure_ascii=False), "aberto" if resto else "vazio", cid))
        await it.response.edit_message(embed=self.aviso_embed(self.tx("loja.carrinho:resposta:5")), view=None)
        if resto:
            return await self._redesenhar(cid)
        try:
            await it.channel.get_partial_message(c["msg_id"]).delete()
        except discord.HTTPException:
            pass

    # ---- cupom
    async def conferir_cupom(self, codigo: str, c: dict, guild, dona: bool = False) -> dict:
        """{'erro': texto} ou {'codigo', 'pct', 'pendente'}. pendente: a equipe precisa aprovar.
        dona: ela pode usar qualquer cupom, para testar. Num ticket de cliente, continua valendo uma vez por pessoa."""
        cod, cliente = re.sub(r"\s+", "", codigo or "").upper(), c["cliente_id"]
        terca = await self.g["cupom_terca_do_carrinho"](cod, cliente)
        if terca is not None:
            if not terca:
                return {"erro": self.tx("loja.cupom:resposta:1")}
            if await self.ler("SELECT 1 FROM cupons_usados WHERE codigo = ? AND carrinho != ?", (cod, c["id"])):
                return {"erro": self.tx("loja.cupom:resposta:1")}
            if not dona and not await self.g["ja_comprou"](guild, cliente):
                return {"erro": self.tx("loja.cupom:resposta:3")}
            return {"codigo": cod, "pct": float(terca), "pendente": False}
        r = next((x for x in self.g["cupons_da_loja"]() if x["codigo"] == cod and x.get("ativo", True)), None)
        if not r:
            return {"erro": self.tx("loja.cupom:resposta:1")}
        regra = "livre" if dona else r.get("regra")
        if regra == "primeira" and await self.g["ja_comprou"](guild, cliente):
            return {"erro": self.tx("loja.cupom:resposta:2")}
        if regra == "clientes" and not await self.g["ja_comprou"](guild, cliente):
            return {"erro": self.tx("loja.cupom:resposta:3")}
        if r.get("vezes") in ("uma", "ano") and cliente and cliente not in self.g["IDS_USUARIOS_TOTAL"]:
            desde = time.time() - 365 * 86400 if r["vezes"] == "ano" else 0
            if await self.ler("SELECT 1 FROM cupons_usados WHERE codigo = ? AND cliente_id = ? AND carrinho != ? AND em > ?", (cod, cliente, c["id"], desde)):
                return {"erro": self.tx("loja.cupom:resposta:4")}
        pendente = regra == "equipe" or (regra == "jupiter" and not await self.g["inscrito_jupiter"](cliente))
        return {"codigo": cod, "pct": float(r["desconto"]), "pendente": pendente}

    async def usar_cupom(self, it: discord.Interaction, cid: int, codigo: str):
        await it.response.defer(ephemeral=True, thinking=True)
        async with self.trava:
            c = await self.carrinho("id = ? AND status = 'aberto'", (cid,))
            if not c:
                return await self.aviso(it, self.tx("loja.carrinho:resposta:1"))
            dona = it.user.id in self.g["IDS_USUARIOS_TOTAL"]
            r = await self.conferir_cupom(codigo, c, it.guild, dona)
            if "erro" in r:
                return await self.aviso(it, r["erro"])
            await self.gravar("UPDATE carrinhos SET cupom = ?, pct = ?, cupom_ok = ? WHERE id = ? AND status = 'aberto'", (r["codigo"], r["pct"], 2 if dona else int(not r["pendente"]), cid))
        await self._redesenhar(cid)
        await self.aviso(it, self.tx("loja.cupom:resposta:5") if r["pendente"] else self.tx("loja.cupom:resposta:6", pct=f"{r['pct']:g}"))

    # ---- confirmar e gerar o Pix
    async def _confirmar(self, it: discord.Interaction, cid: int):
        await it.response.defer()
        async with self.trava:
            c = await self.carrinho("id = ? AND status = 'aberto'", (cid,))
            if not c:
                return await self.aviso(it, self.tx("loja.carrinho:resposta:1"))
            if c["cupom"] and not c["cupom_ok"]:
                return await self.aviso(it, self.tx("loja.cupom:resposta:8"))
            if c["cupom"]:  # confere de novo: pode ter sido usado em outro ticket enquanto isso
                r = await self.conferir_cupom(c["cupom"], c, it.guild, c["cupom_ok"] == 2)  # 2: foi a dona que colocou
                if "erro" in r:
                    await self.gravar("UPDATE carrinhos SET cupom = NULL, pct = 0, cupom_ok = 1 WHERE id = ?", (cid,))
                    await self._redesenhar(cid)
                    return await self.aviso(it, self.tx("loja.cupom:resposta:7", motivo=r["erro"]))
            total = self.conta(c)[2]
            if total < 0.01:
                return await self.aviso(it, self.tx("loja.carrinho:resposta:7"))
            if not await self.gravar("UPDATE carrinhos SET status = 'gerando' WHERE id = ? AND status = 'aberto'", (cid,)):
                return
            if c["cupom"] and c["cliente_id"] not in (None, *self.g["IDS_USUARIOS_TOTAL"]):  # teste da dona não gasta o cupom
                await self.gravar("INSERT OR REPLACE INTO cupons_usados VALUES (?, ?, ?, ?, 0)", (cid, c["cupom"], c["cliente_id"], time.time()))
        await self._redesenhar(cid)  # os botões somem já, para ninguém confirmar duas vezes
        try:
            descricao = " + ".join(i["pedido"] for i in c["itens"])
            descricao = descricao if len(descricao) <= 200 else descricao[:199] + "…"
            dados = await self._gerar_pix(it, total, descricao, c["cliente_id"] or it.user.id, c["cliente_id"])
        except Exception as e:
            print(f"[Carrinho] Pix do {cid}: {type(e).__name__}: {str(e)[:300]}")
            await self.gravar("UPDATE carrinhos SET status = 'aberto' WHERE id = ?", (cid,))
            await self.gravar("DELETE FROM cupons_usados WHERE carrinho = ?", (cid,))
            await self._redesenhar(cid)
            return await it.followup.send(TX("cmd_pix:resposta:ec96de5a", f"❌ Erro ao gerar Pix: `{str(e)[:300]}`", erro=str(e)[:300]), ephemeral=True)
        await self.gravar("UPDATE carrinhos SET status = 'aguardando', payment_id = ? WHERE id = ?", (str(dados["payment_id"]), cid))
        self.g["iniciar_monitoramento_pagamento"](dados)

    async def _gerar_pix(self, it: discord.Interaction, total: float, descricao: str, quem: int, cliente: int | None, mandar=None) -> dict:
        g, agora = self.g, datetime.now(timezone.utc)
        expira = agora + timedelta(minutes=int(g["EXPIRACAO_PIX_MINUTOS"]))
        cobranca = await g["criar_cobranca_pix_mp"](total, descricao, expira)
        dados = {"payment_id": cobranca["payment_id"], "guild_id": it.guild.id, "channel_id": it.channel.id, "message_id": 0,
                 "user_id": quem, "valor": total, "descricao": descricao, "status": cobranca["status"],
                 "qr_code": cobranca["qr_code"], "expira_em": int(expira.timestamp()), "criado_em": int(agora.timestamp())}
        qr = g["decodificar_qr_base64"](cobranca.get("qr_code_base64"))
        extra = {"file": discord.File(qr, filename="qrcode_mp.png")} if qr else {}
        if mandar:
            extra["wait"] = True
        msg = await (mandar or it.channel.send)(embed=g["montar_embed_mp"](dados, incluir_qr_anexo=bool(qr)), view=g["criar_view_mp"](dados), **extra)
        dados["message_id"] = msg.id
        g["salvar_pagamento_mp"](dados)
        if "salvar_cliente_pix" in g:
            g["salvar_cliente_pix"](dados["payment_id"], cliente)
        return dados

    async def pix_mudou(self, payment_id: str, status: str):
        """O bot chama quando o Mercado Pago responde. Pix que venceu devolve o carrinho, para confirmar de novo."""
        c = await self.carrinho("payment_id = ?", (str(payment_id),))
        if not c or c["status"] == "pago":
            return
        if status == "approved":
            await self.gravar("UPDATE carrinhos SET status = 'pago' WHERE id = ?", (c["id"],))
            await self.gravar("UPDATE cupons_usados SET pago = 1 WHERE carrinho = ?", (c["id"],))
        elif status in ("cancelled", "expired", "rejected"):
            await self.gravar("UPDATE carrinhos SET status = 'aberto', payment_id = NULL WHERE id = ?", (c["id"],))
            await self.gravar("DELETE FROM cupons_usados WHERE carrinho = ? AND pago = 0", (c["id"],))
        else:
            return
        await self._redesenhar(c["id"])

    # ==========================================================================
    # /evento (só na DS)
    # ==========================================================================
    async def comando_evento(self, it: discord.Interaction, imagem: discord.Attachment, valor: str, cargo: discord.Role):
        if not self._eh_imagem(imagem) or imagem.size > 10_000_000:
            return await self.aviso(it, self.tx("loja.evento:resposta:2"))
        await it.response.defer(ephemeral=True)
        num, ext = valor_numero(valor), re.search(r"\.(png|jpe?g|webp|gif)$", imagem.filename or "", re.I)
        nome = f"evento{ext[0].lower() if ext else '.png'}"
        todos = cargo.is_default()
        try:
            e = self.embed("evento", valor=self.brl(num) if num is not None else limpo(valor, 100))
            e.set_image(url=f"attachment://{nome}")
            msg = await it.channel.send(content="@everyone" if todos else cargo.mention, embed=e, file=discord.File(io.BytesIO(await imagem.read()), filename=nome),
                                        allowed_mentions=discord.AllowedMentions(everyone=todos, roles=False if todos else [cargo], users=False))
        except discord.HTTPException as erro:
            return await self.aviso(it, self.tx("loja.evento:resposta:3", erro=str(erro)[:200]))
        await self.aviso(it, self.tx("loja.evento:resposta:1", link=msg.jump_url))

    # ==========================================================================
    # /pausar
    # ==========================================================================
    @staticmethod
    def _chave(chave: int) -> int:
        """Pedido do site é negativo e tem um número por farm; a pausa vale para o pedido inteiro."""
        return chave if chave >= 0 else -(abs(chave) // 100) * 100

    async def dias_pausados(self, chave: int) -> frozenset:
        dias = set()
        for de, ate in await self.ler("SELECT de, ate FROM pausas_farm WHERE chave = ?", (self._chave(chave),)):
            d, fim = datetime.fromisoformat(de).date(), datetime.fromisoformat(ate).date()
            while d <= fim:
                dias.add(d)
                d += timedelta(days=1)
        return frozenset(dias)

    def folga(self, dia) -> bool:
        f = self.g.get("dia_de_descanso")
        return bool(f and f(dia))

    async def _pedido_do_canal(self, canal_id: int):
        """(farm_id, prazo, assumido_em) do pedido que está com um farm."""
        r = await self.ler("SELECT farm_id, prazo, assumido_em FROM pedidos_farm WHERE canal_id = ? AND farm_id IS NOT NULL ORDER BY assumido_em DESC LIMIT 1", (canal_id,))
        return r[0] if r else (None, None, None)

    async def _prazo_escrito(self, chave: int) -> tuple[str, int | None]:
        farm, prazo, assumido = await self._pedido_do_canal(chave)
        dias = dias_do_prazo(prazo)
        if not assumido or not dias:
            return "-", farm
        fora = await self.dias_pausados(chave)
        limite, _ = calcular_atraso(datetime.fromtimestamp(assumido, FUSO).date(), self.hoje(), dias, lambda d: d in fora or self.folga(d))
        return f"até {limite:%d/%m/%Y}", farm

    async def comando_pausar(self, it: discord.Interaction, dias: int, motivo: str | None, pedido_site: int | None):
        if pedido_site:
            try:
                achou = await self.ler("SELECT 1 FROM site_tickets WHERE n = ?", (pedido_site,))
            except aiosqlite.OperationalError:
                achou = None
            if not achou:
                return await self.aviso(it, self.tx("loja.pausa:resposta:4"))
            chave = -pedido_site * 100
        elif not self.cliente_do(it.channel) and not (await self._pedido_do_canal(it.channel.id))[0]:
            return await self.aviso(it, self.tx("loja.pausa:resposta:3"))
        else:
            chave = it.channel.id
        await it.response.defer(ephemeral=bool(pedido_site))
        hoje = self.hoje()
        ate, motivo = hoje + timedelta(days=dias - 1), limpo(motivo, 200) or "-"
        r = await self.ler("SELECT id, de FROM pausas_farm WHERE chave = ? AND ate >= ? ORDER BY id DESC LIMIT 1", (chave, hoje.isoformat()))
        de = hoje
        if r:  # já estava pausado: os dias novos contam a partir de hoje e a pausa de antes continua valendo
            de = datetime.fromisoformat(r[0][1]).date()
            await self.gravar("UPDATE pausas_farm SET ate = ?, motivo = ?, por = ?, em = ? WHERE id = ?", (ate.isoformat(), motivo, it.user.id, time.time(), r[0][0]))
        else:
            await self.gravar("INSERT INTO pausas_farm (chave, de, ate, motivo, por, em) VALUES (?, ?, ?, ?, ?, ?)",
                              (chave, de.isoformat(), ate.isoformat(), motivo, it.user.id, time.time()))
        prazo, farm = await self._prazo_escrito(chave)
        await it.followup.send(
            content=f"<@{farm}>" if farm else None, ephemeral=bool(pedido_site),
            embed=self.embed("pausa", farm=f"<@{farm}>" if farm else "-", dias=str((ate - de).days + 1), de=f"{de:%d/%m}", ate=f"{ate:%d/%m}", motivo=motivo, prazo=prazo),
            view=self._botoes([(f"loja:retomar:{chave}", self.tx("loja.pausa:botao:1"), "▶️", "secondary")]),
            allowed_mentions=discord.AllowedMentions(users=[discord.Object(farm)] if farm else False, roles=False, everyone=False))

    async def _retomar(self, it: discord.Interaction, chave: int):
        if not self.equipe(it):
            return await self.aviso(it, self.tx("loja.pausa:resposta:1"))
        hoje = self.hoje()
        r = await self.ler("SELECT id, de FROM pausas_farm WHERE chave = ? AND ate >= ?", (chave, hoje.isoformat()))
        if not r:
            return await self.aviso(it, self.tx("loja.pausa:resposta:2"))
        for pid, de in r:
            if de >= hoje.isoformat():
                await self.gravar("DELETE FROM pausas_farm WHERE id = ?", (pid,))
            else:
                await self.gravar("UPDATE pausas_farm SET ate = ? WHERE id = ?", ((hoje - timedelta(days=1)).isoformat(), pid))
        prazo, farm = await self._prazo_escrito(chave)
        await it.response.edit_message(embed=self.embed("retomada", farm=f"<@{farm}>" if farm else "-", prazo=prazo), view=None)

    # ==========================================================================
    # Pedidos e /repasse
    # ==========================================================================
    async def _postar_pedido(self, it: discord.Interaction, d: dict, canal_ticket) -> discord.Message | None:
        """Posta o container no canal dos pedidos. Se der errado, avisa e devolve None. Coloca d['cargo']."""
        fila = it.guild.get_channel(int(self.g["ID_CANAL_PEDIDOS"] or 0)) or it.channel
        if not isinstance(fila, discord.abc.Messageable) or not canal_ticket:
            await self.aviso(it, self.tx("loja.pedido:resposta:2") if self.completo else self.tx("loja.repasse:resposta:3", erro="canal inválido"))
            return None
        d["cargo"] = self.g["cargo_do_pedido"](d["sigla"], d["metodo"])
        if not d["cargo"]:
            await self.aviso(it, self.tx("loja.repasse:resposta:4"))
            return None
        d["ticket"] = canal_ticket.id
        for k in ("servico", "valor", "prazo", "exploracao", "restricoes"):
            d[k] = limpo(d[k]) or "-"
        try:
            msg = await fila.send(view=self.g["montar_container_pedido"](d),
                                  allowed_mentions=discord.AllowedMentions(roles=[discord.Object(d["cargo"])], users=False, everyone=False))
        except discord.HTTPException as e:
            await self.aviso(it, self.tx("loja.repasse:resposta:3", erro=str(e)[:200]))
            return None
        self.g["pedidos_ativos"][msg.id] = canal_ticket.id
        await self.gravar("INSERT OR REPLACE INTO pedidos_geral VALUES (?, ?)", (msg.id, json.dumps(d, ensure_ascii=False)))
        await self.gravar("INSERT OR REPLACE INTO pedidos_farm (msg_id, canal_id, servico, valor, prazo) VALUES (?, ?, ?, ?, ?)",
                          (msg.id, canal_ticket.id, d["servico"], d["valor"], d["prazo"]))
        try:
            await msg.add_reaction(self.g["EMOJI_REACAO_PEDIDO"])
        except discord.HTTPException as e:
            print(f"[Pedido] não consegui reagir: {str(e)[:150]}")
        return msg

    async def comando_repasse(self, it: discord.Interaction, jogo, metodo, campos: dict, sai: bool, canal_ticket):
        await it.response.defer(ephemeral=True)
        r = await self.ler("SELECT g.dados FROM pedidos_geral g JOIN pedidos_farm p ON p.msg_id = g.msg_id WHERE p.canal_id = ? ORDER BY g.msg_id DESC LIMIT 1", (canal_ticket.id,))
        antes = json.loads(r[0][0]) if r else {}
        d = {"jogo": jogo.name if jogo else antes.get("jogo"), "sigla": jogo.value if jogo else antes.get("sigla"),
             "metodo": metodo.value if metodo else antes.get("metodo"), "metodo_nome": metodo.name if metodo else antes.get("metodo_nome")}
        d |= {k: v if v is not None else antes.get(k) for k, v in campos.items()}
        falta = [n for k, n in (("jogo", "jogo"), ("metodo", "método"), ("servico", "serviço"), ("valor", "valor")) if not d[k]]
        if falta:
            return await self.aviso(it, self.tx("loja.repasse:resposta:1", falta=", ".join(falta)))
        d |= {"repasse": True, "sai": sai}
        msg = await self._postar_pedido(it, d, canal_ticket)
        if msg:
            await self.aviso(it, self.tx("loja.repasse:resposta:2", jogo=d["jogo"], metodo=d["metodo_nome"], valor=f"`{d['valor']}`", link=msg.jump_url, cargo=f"<@&{d['cargo']}>"))

    async def repasse_assumido(self, msg_id: int, canal, novo_farm: int):
        """Outro farm pegou o repasse: quem estava antes sai do ticket, se foi essa a escolha."""
        r = await self.ler("SELECT dados FROM pedidos_geral WHERE msg_id = ?", (msg_id,))
        d = json.loads(r[0][0]) if r else {}
        if not d.get("repasse") or not d.get("sai") or not canal:
            return
        for (farm,) in await self.ler("SELECT DISTINCT farm_id FROM pedidos_farm WHERE canal_id = ? AND farm_id IS NOT NULL AND farm_id != ?", (canal.id, novo_farm)):
            await self.gravar("DELETE FROM pedidos_farm WHERE canal_id = ? AND farm_id = ?", (canal.id, farm))
            await self.gravar("DELETE FROM farm_pedidos WHERE canal_id = ? AND farm_id = ?", (canal.id, farm))
            self.g["remover_responsavel_ticket"](canal.id, farm)
            membro = canal.guild.get_member(farm)
            try:
                if membro:
                    await canal.set_permissions(membro, overwrite=None)
                await canal.send(embed=self.aviso_embed(self.tx("loja.repasse:resposta:5", farm=f"<@{farm}>")), allowed_mentions=discord.AllowedMentions.none())
            except discord.HTTPException as e:
                print(f"[Repasse] {canal.id}: {str(e)[:200]}")

    async def marcar_assumido(self, fila, msg_id: int, farm_id: int):
        """Preenche 'assumiu o ticket' no próprio pedido."""
        r = await self.ler("SELECT dados FROM pedidos_geral WHERE msg_id = ?", (msg_id,))
        if not r:
            return
        try:
            await fila.get_partial_message(msg_id).edit(view=self.g["montar_container_pedido"](json.loads(r[0][0]), farm_id), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            print(f"[Pedido] não consegui marcar quem assumiu: {str(e)[:200]}")

    async def assumir(self, msg_id: int, farm_id: int):
        await self.gravar("UPDATE pedidos_farm SET farm_id = ?, assumido_em = ? WHERE msg_id = ?", (farm_id, time.time(), msg_id))

    def montar_container(self, d: dict, farm_id: int | None, *, texto: str, info: str, rodape: str, banner: str, cor: int) -> ui.LayoutView:
        """O pedido inteiro num container (Boo e Butterfly)."""
        if d.get("repasse"):
            texto = self.texto_repasse(d)
        partes = [ui.TextDisplay(texto[:3200]), ui.Separator(), ui.TextDisplay(preencher(info, {
            "mencao": f"<@&{d['cargo']}>", "farm": f"<@{farm_id}>" if farm_id else self.tx("loja.pedido:resposta:1"), "ticket": f"<#{d['ticket']}>"})[:600])]
        if str(banner or "").startswith("http"):
            partes.append(ui.MediaGallery(discord.MediaGalleryItem(banner)))
        if rodape:
            partes.append(ui.TextDisplay(f"-# {rodape}"[:150]))
        v = ui.LayoutView(timeout=None)
        v.add_item(ui.Container(*partes, accent_colour=cor))
        return v

    def texto_repasse(self, d: dict) -> str:
        return self.tx("loja.repasse:descricao:1", **{k: d[k] for k in ("jogo", "servico", "valor", "prazo", "exploracao", "restricoes")})

    # ==========================================================================
    # Vários pedidos no mesmo ticket e /maispedido (3 bots)
    # Em finalizados_farm, o primeiro pedido usa o número do canal; os seguintes usam o número do canal + 1, + 2...
    # ==========================================================================
    async def negocios(self, canal_id: int) -> tuple[list[dict], list[dict]]:
        """(o que já foi para o tópico, o que os farms pegaram e ainda não foi), do mais antigo para o mais novo."""
        cols = ("chave", "farm", "msg_id", "topico_id", "criado", "pedidos", "pago")
        feitos = [dict(zip(cols, r)) for r in await self.ler(
            "SELECT canal_id, farm_id, msg_id, topico_id, criado_em, pedidos, pago_em FROM finalizados_farm WHERE ticket_id = ? OR canal_id = ? ORDER BY canal_id", (canal_id, canal_id))]
        cols = ("id", "farm", "servico", "valor", "prazo", "assumido", "dados")
        todos = [dict(zip(cols, r)) for r in await self.ler(
            "SELECT p.msg_id, p.farm_id, p.servico, p.valor, p.prazo, p.assumido_em, g.dados FROM pedidos_farm p LEFT JOIN pedidos_geral g ON g.msg_id = p.msg_id "
            "WHERE p.canal_id = ? AND p.farm_id IS NOT NULL ORDER BY p.assumido_em, p.msg_id", (canal_id,))]
        fora = set()
        for f in feitos:
            f["criado"] = f["criado"] or (((f["msg_id"] >> 22) + 1420070400000) / 1000 if f["msg_id"] else 0)
            if f["pedidos"] is None:  # finalizado antes de um ticket poder ter vários pedidos
                fora |= {p["id"] for p in todos if p["farm"] == f["farm"] and (p["assumido"] or 0) <= f["criado"]}
            else:
                fora |= set(json.loads(f["pedidos"]))
        for p in todos:
            d = json.loads(p.pop("dados") or "{}")
            p["extra"], p["repasse"] = bool(d.get("extra")), bool(d.get("repasse"))
        for p in todos:  # repassado: outro farm pegou o mesmo pedido depois
            p["passou"] = not p["extra"] and any(q["repasse"] and q["farm"] != p["farm"] and q["id"] > p["id"] for q in todos)
        return feitos, [p for p in todos if p["id"] not in fora]

    async def ultima_chave(self, canal_id: int) -> int:
        """O pedido mais novo do ticket: é nele que entra a avaliação do cliente."""
        r = await self.ler("SELECT MAX(canal_id) FROM finalizados_farm WHERE ticket_id = ?", (canal_id,))
        return r[0][0] or canal_id

    async def farm_do_feedback(self, canal_id: int, autor_id: int) -> int | None:
        """De quem é o /feedback quando ninguém preenche o responsável."""
        feitos, pend = await self.negocios(canal_id)
        ultimo = max((f["criado"] for f in feitos), default=0)
        if any(p["farm"] == autor_id and not p["passou"] for p in pend):
            return autor_id
        vivos = [p for p in pend if not p["passou"] and (p["assumido"] or 0) >= ultimo]
        if vivos:
            return vivos[-1]["farm"]
        return feitos[-1]["farm"] if feitos else pend[-1]["farm"] if pend else None

    async def a_finalizar(self, canal_id: int, farm_id: int) -> list[dict]:
        """O que vai para o tópico agora. Cada item: ids, servico, valor, prazo, assumido."""
        feitos, pend = await self.negocios(canal_id)
        meus = [p for p in pend if p["farm"] == farm_id]
        meus = [p for p in meus if not p["passou"]] or meus
        if not meus and pend and not feitos:
            meus = pend[-1:]  # o responsável escolhido não é quem reagiu: vale o pedido do ticket
        saida = []
        for p in meus:
            nome = str(p["servico"] or "").strip().lower()
            igual = next((x for x in saida if x["nome"] == nome and not p["extra"] and not x["extra"]), None)
            if igual:  # o mesmo serviço postado e pego de novo é correção, não outro pedido
                saida.remove(igual)
            saida.append(p | {"nome": nome, "ids": (igual["ids"] if igual else []) + [p["id"]], "assumido": igual["assumido"] if igual else p["assumido"]})
        # o mesmo serviço postado de novo, sem ninguém pegar, também é correção: vale o último valor. Repasse não é correção.
        for mid, s2, v2, d2 in await self.ler("SELECT p.msg_id, p.servico, p.valor, g.dados FROM pedidos_farm p LEFT JOIN pedidos_geral g ON g.msg_id = p.msg_id "
                                              "WHERE p.canal_id = ? AND p.farm_id IS NULL ORDER BY p.msg_id", (canal_id,)):
            if json.loads(d2 or "{}").get("repasse"):
                continue
            for x in saida:
                if not x["extra"] and mid > x["id"] and str(s2 or "").strip().lower() == x["nome"]:
                    x["valor"] = v2
        return saida

    async def nova_chave(self, canal_id: int) -> int:
        r = await self.ler("SELECT MAX(canal_id) FROM finalizados_farm WHERE ticket_id = ? OR canal_id = ?", (canal_id, canal_id))
        return r[0][0] + 1 if r[0][0] else canal_id

    async def contar_pedido(self, chave: int, farm_id: int, feitos: list[dict]):
        """O segundo pedido do mesmo farm no ticket também conta no /statsfarm. O primeiro já contou quando ele assumiu."""
        if any(f["farm"] == farm_id for f in feitos):
            await self.g["_gravar_pedido_farm"](chave, farm_id)

    async def sumiu_do_topico(self, f: dict) -> bool:
        """True só quando o Discord confirma que a mensagem não existe mais."""
        if not f["msg_id"] or f["pago"]:
            return False
        try:
            topico = self.bot.get_channel(f["topico_id"]) or await self.bot.fetch_channel(f["topico_id"])
            await topico.fetch_message(f["msg_id"])
        except discord.NotFound:
            return True
        except discord.HTTPException:
            pass
        return False

    async def comando_mais_pedido(self, it: discord.Interaction, servico: str, valor: str, prazo: str, farm: discord.Member | None):
        canal = it.channel
        if not isinstance(canal, discord.TextChannel) or not (self.cliente_do(canal) or await self.farm_do_ticket(canal.id)):
            return await self.aviso(it, self.tx("loja.mais:resposta:2"))
        num = valor_numero(valor)
        if not num or num <= 0:
            return await self.aviso(it, self.tx("loja.mais:resposta:4"))
        await it.response.defer(ephemeral=True)
        if farm is None:
            feitos, pend = await self.negocios(canal.id)
            fid = await self.farm_do_ticket(canal.id) or (feitos[-1]["farm"] if feitos else None)
            if not fid:
                return await self.aviso(it, self.tx("loja.mais:resposta:3"))
            try:
                farm = it.guild.get_member(fid) or await it.guild.fetch_member(fid)
            except discord.HTTPException:
                return await self.aviso(it, self.tx("loja.mais:resposta:5"))
        servico, prazo, texto = limpo(servico), limpo(prazo, 100) or "-", self.brl(num)
        try:
            if not canal.permissions_for(farm).view_channel:
                await canal.set_permissions(farm, read_messages=True, send_messages=True, attach_files=True)
            # o valor do farm não aparece aqui, porque o cliente lê o ticket
            msg = await canal.send(content=farm.mention, embed=self.embed("mais", farm=farm.mention, servico=servico, prazo=prazo),
                                   allowed_mentions=discord.AllowedMentions(users=[farm], roles=False, everyone=False))
        except discord.HTTPException as e:
            return await self.aviso(it, self.tx("loja.mais:resposta:6", erro=str(e)[:200]))
        r = await self.ler("SELECT g.dados FROM pedidos_geral g JOIN pedidos_farm p ON p.msg_id = g.msg_id WHERE p.canal_id = ? ORDER BY g.msg_id DESC LIMIT 1", (canal.id,))
        antes = json.loads(r[0][0]) if r else {}
        d = {k: antes.get(k) for k in ("jogo", "sigla", "metodo", "metodo_nome", "cargo")} | {
            "servico": servico, "valor": texto, "prazo": prazo, "exploracao": "-", "restricoes": "-", "ticket": canal.id, "extra": True}
        await self.gravar("INSERT OR REPLACE INTO pedidos_geral VALUES (?, ?)", (msg.id, json.dumps(d, ensure_ascii=False)))
        await self.gravar("INSERT OR REPLACE INTO pedidos_farm (msg_id, canal_id, servico, valor, prazo, farm_id, assumido_em) VALUES (?, ?, ?, ?, ?, ?, ?)",
                          (msg.id, canal.id, servico, texto, prazo, farm.id, time.time()))
        if farm.id not in self.g["responsaveis_ticket"].get(canal.id, []):
            self.g["registrar_responsavel_ticket"](canal.id, farm.id)
        await self.aviso(it, self.tx("loja.mais:resposta:1", farm=farm.mention, servico=servico, valor=texto))

    # ==========================================================================
    # Pago no PV (3 bots)
    # ==========================================================================
    async def pago_no_pv(self, farm_id: int, embed: discord.Embed, link: str = "") -> bool:
        try:
            pessoa = self.bot.get_user(farm_id) or await self.bot.fetch_user(farm_id)
            v = ui.View(timeout=None)
            if link:
                v.add_item(ui.Button(label="Ver no meu tópico", url=link))
            await pessoa.send(embed=embed, **({"view": v} if link else {}))
            return True
        except discord.HTTPException as e:  # PV fechado: o aviso do tópico continua lá
            print(f"[Pago] não consegui avisar {farm_id} no PV: {str(e)[:150]}")
            return False

    # ==========================================================================
    # Tópico do farm (Boo e Butterfly)
    # ==========================================================================
    async def _topico(self, topico_id: int) -> discord.Thread | None:
        try:
            t = self.bot.get_channel(topico_id) or await self.bot.fetch_channel(topico_id)
            if not isinstance(t, discord.Thread):
                return None
            return (await t.edit(archived=False) or t) if t.archived and not t.locked else t
        except discord.HTTPException:
            return None

    async def salvar_farm(self, farm_id: int, topico_id: int, titular: str, pix: str):
        await self.gravar("INSERT OR REPLACE INTO farm_dados VALUES (?, ?, ?)", (farm_id, titular, pix))
        await self.ligar_topico(farm_id, topico_id)

    async def ligar_topico(self, farm_id: int, topico_id: int):
        await self.gravar("INSERT OR REPLACE INTO farm_topicos VALUES (?, ?)", (farm_id, topico_id))
        for (canal_id,) in await self.ler("SELECT canal_id FROM finalizados_farm WHERE farm_id = ? AND msg_id IS NULL ORDER BY criado_em", (farm_id,)):
            await self._mandar_finalizado(canal_id)

    async def _dados_farm(self, farm_id: int, topico) -> tuple:
        r = await self.ler("SELECT titular, pix FROM farm_dados WHERE farm_id = ?", (farm_id,))
        if r and r[0][1]:
            return r[0]
        try:
            return ler_pix_do_post((topico.starter_message or await topico.fetch_message(topico.id)).content)
        except discord.HTTPException:
            return None, None

    def embed_topico(self, farm: str, titular: str, pix: str) -> discord.Embed:
        return self._campos_pix(self.embed("topico", farm=farm), titular, pix)

    def _campos_pix(self, e: discord.Embed, titular, pix) -> discord.Embed:
        # um campo só para o Pix: no celular, segurando em cima, o Discord copia só ele
        pix = str(pix or "").replace("`", "").strip()
        e.add_field(name=self.tx("loja.pagamento:campo_nome:1")[:256], value=f"```{pix[:900]}```" if pix else "não informado", inline=False)
        e.add_field(name=self.tx("loja.pagamento:campo_nome:2")[:256], value=discord.utils.escape_markdown(titular or "não informado")[:1024], inline=False)
        return e

    def nome_topico(self, apelido: str) -> str:
        """O nome do tópico escolhido no site. {nome} é o apelido que o farm preencheu."""
        modelo = re.sub(r"<a?:\w+:\d+>", "", str(self.g["NOME_TOPICO_FARM"] or "")).strip() or self.topico_padrao  # emoji do servidor não aparece em nome de tópico
        if not re.search(r"\{(nome|apelido)\}", modelo):
            modelo += " {nome}"
        # se passar de 100 letras, que é o limite do Discord, quem encurta é o apelido
        sobra = 100 - len(preencher(modelo, {"nome": "", "apelido": ""}))
        return preencher(modelo, {k: apelido[:max(1, sobra)] for k in ("nome", "apelido")})[:100]

    async def cadastrar_farm(self, it: discord.Interaction, apelido: str, titular: str, pix: str):
        forum = it.guild.get_channel(int(self.g.get("ID_FORUM_PEDIDOS_FINALIZADOS") or 0))
        if not isinstance(forum, discord.ForumChannel):
            return await self.aviso(it, self.tx("loja.cadastro:resposta:1"))
        r = await self.ler("SELECT topico_id FROM farm_topicos WHERE farm_id = ?", (it.user.id,))
        topico, e = await self._topico(r[0][0]) if r else None, self.embed_topico(it.user.mention, titular, pix)
        try:
            if topico:  # já tinha: troca o Pix no mesmo tópico
                try:
                    await topico.get_partial_message(topico.id).edit(embed=e)
                except discord.HTTPException:
                    await topico.send(embed=e)
            else:
                topico, _ = await forum.create_thread(name=self.nome_topico(apelido), content=it.user.mention, embed=e,
                                                      allowed_mentions=discord.AllowedMentions(users=[it.user], roles=False, everyone=False), reason="Cadastro do farm")
        except discord.HTTPException as erro:
            return await self.aviso(it, self.tx("loja.cadastro:resposta:3", erro=str(erro)[:200]))
        await self.salvar_farm(it.user.id, topico.id, titular, pix)
        await self.aviso(it, self.tx("loja.cadastro:resposta:2", topico=topico.mention))

    async def farm_do_ticket(self, canal_id: int) -> int | None:
        return (await self._pedido_do_canal(canal_id))[0]

    async def finalizar(self, canal: discord.TextChannel, pessoa: discord.Member) -> tuple[str, dict]:
        """/feedback: manda no tópico do farm cada pedido que ainda não foi. Devolve (aviso, argumentos a mais da resposta)."""
        async with self.trava_fim:
            return await self._finalizar(canal, pessoa)

    async def _finalizar(self, canal: discord.TextChannel, pessoa: discord.Member) -> tuple[str, dict]:
        feitos, _ = await self.negocios(canal.id)
        itens = await self.a_finalizar(canal.id, pessoa.id)
        parados = [f for f in feitos if not f["msg_id"]]  # guardados porque o farm ainda não tinha tópico
        if feitos and not itens and not parados:
            sumidos = [f for f in feitos if await self.sumiu_do_topico(f)]
            if sumidos:
                certo = [await self._mandar_finalizado(f["chave"]) for f in sumidos]
                return self.tx("loja.mais:resposta:7" if all(certo) else "loja.topico:resposta:5"), {}
            f = feitos[-1]
            return self.tx("loja.topico:resposta:4", link=f"https://discord.com/channels/{canal.guild.id}/{f['topico_id']}/{f['msg_id']}"), {}
        eh_farm = any(c.id in self.g["IDS_CARGOS_FARMS"] for c in getattr(pessoa, "roles", []))
        if not itens and not feitos:
            if not eh_farm:
                return "", {}  # atendimento da própria equipe: não tem farm para pagar
            itens = [{"ids": [], "servico": None, "valor": None, "prazo": None, "assumido": None}]
        desde, chaves = max((f["criado"] for f in feitos), default=0), [f["chave"] for f in parados]
        for x in itens:
            chave = await self.nova_chave(canal.id)
            texto, atraso, tempo, final = await self._valor_com_atraso(canal.id, x["valor"], x["prazo"], x["assumido"])
            await self.gravar("INSERT OR IGNORE INTO finalizados_farm (canal_id, farm_id, ticket, valor, atraso, servico, tempo, valor_final, criado_em, ticket_id, pedidos) "
                              "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                              (chave, pessoa.id, canal.mention, texto, atraso, x["servico"] or "não informado", tempo, final, time.time(), canal.id, json.dumps(x["ids"])))
            await self.contar_pedido(chave, pessoa.id, feitos)
            feitos.append({"farm": pessoa.id})
            chaves.append(chave)
        if itens:
            await self.guardar_imagem(canal, chaves[-1], desde)
        sem_topico, certo = 0, True
        for chave in chaves:
            dono = (await self.ler("SELECT farm_id FROM finalizados_farm WHERE canal_id = ?", (chave,)))[0][0]
            if not await self.ler("SELECT 1 FROM farm_topicos WHERE farm_id = ?", (dono,)):
                sem_topico = dono
            else:
                certo = await self._mandar_finalizado(chave) and certo
        if sem_topico:
            v = self._botoes([("loja:cadastro", self.tx("loja.cadastro:botao:1"), "", "primary")]) if self.cadastro and sem_topico == pessoa.id else None
            return self.tx("loja.topico:resposta:3", farm=f"<@{sem_topico}>"), {"view": v} if v else {}
        return ("" if certo else self.tx("loja.topico:resposta:5")), {}

    async def _valor_com_atraso(self, canal_id: int, valor, prazo, assumido) -> tuple:
        """(valor, linhas do atraso, tempo, valor em número)"""
        num, dias, pct, agora = valor_numero(valor), dias_do_prazo(prazo), 0.0, time.time()
        texto = self.brl(num) if num is not None else str(valor or "não informado")
        if not assumido:
            return texto, "", "não registrado", num
        tempo = duracao(agora - assumido)
        if dias:
            fora, ini, fim = await self.dias_pausados(canal_id), datetime.fromtimestamp(assumido, FUSO).date(), self.hoje()
            limite, tarde = calcular_atraso(ini, fim, dias, lambda d: d in fora or self.folga(d))
            tempo += f" ({f'{tarde} dia' + 's' * (tarde > 1) + ' de atraso' if tarde else 'no prazo'}, era até {limite:%d/%m}{texto_pausa(fora, ini, fim)})"
            pct = min(tarde * float(self.g["ATRASO_POR_DIA"] or 0), 100)
        if pct and num is not None:
            final = round(num * (1 - pct / 100) + 1e-9, 2)
            return self.brl(final), self.tx("loja.finalizado:descricao:atraso", antes=texto, perdeu=self.brl(round(num - final, 2)), pct=f"{pct:g}"), tempo, final
        return texto, "", tempo, num

    async def _embed_finalizado(self, canal_id: int) -> discord.Embed:
        farm, ticket, valor, atraso, servico, tempo, pago = (await self.ler(
            "SELECT farm_id, ticket, valor, atraso, servico, tempo, pago_em FROM finalizados_farm WHERE canal_id = ?", (canal_id,)))[0]
        extra = {}
        if self.avalia:
            nota = await self.ler("SELECT estrelas FROM farm_avaliacoes WHERE canal_id = ? AND farm_id = ? LIMIT 1", (canal_id, farm))
            extra["avaliacao"] = self.tx("loja.finalizado:resposta:1")
            if nota:
                mes = datetime.now(FUSO).replace(day=1, hour=0, minute=0, second=0, microsecond=0).astimezone(timezone.utc).isoformat()
                media = (await self.ler("SELECT AVG(estrelas) FROM farm_avaliacoes WHERE farm_id = ? AND registrado_em >= ?", (farm, mes)))[0][0] or 0
                extra["avaliacao"] = self.tx("loja.finalizado:resposta:2", estrelas="⭐" * nota[0][0], media=f"{media:.2f}".replace(".", ","))
        e = self.embed("finalizado", farm=f"<@{farm}>", valor=valor, atraso=atraso or "", ticket=ticket, servico=servico, tempo=tempo, **extra)
        if pago:
            e.colour = TXC("loja.pago:cor:1", 0x57F287)
        return e

    async def _mandar_finalizado(self, canal_id: int) -> bool:
        farm = (await self.ler("SELECT farm_id FROM finalizados_farm WHERE canal_id = ?", (canal_id,)))[0][0]
        r = await self.ler("SELECT topico_id FROM farm_topicos WHERE farm_id = ?", (farm,))
        topico = await self._topico(r[0][0]) if r else None
        if not topico:
            return False
        try:
            titular, pix = await self._dados_farm(farm, topico)
            dias = int(self.g["DIAS_PAGAMENTO_FARM"])
            pagamento = self._campos_pix(self.embed("pagamento", data=f"{datetime.now(FUSO) + timedelta(days=dias):%d/%m/%Y}", dias=str(dias)), titular, pix)
            msg = await topico.send(embeds=[await self._embed_finalizado(canal_id), pagamento], allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            print(f"[Finalizado] {canal_id}: {str(e)[:200]}")
            return False
        await self.gravar("UPDATE finalizados_farm SET msg_id = ?, topico_id = ? WHERE canal_id = ?", (msg.id, topico.id, canal_id))
        try:
            await msg.add_reaction(EMOJI_PAGO)
        except discord.HTTPException:
            pass
        await self.mandar_imagem(canal_id, topico)
        return True

    async def atualizar_finalizado(self, canal_id: int):
        """Depois que o cliente avalia, troca só a embed de cima."""
        r = await self.ler("SELECT topico_id, msg_id FROM finalizados_farm WHERE canal_id = ? AND msg_id IS NOT NULL", (canal_id,))
        topico = await self._topico(r[0][0]) if r else None
        if not topico:
            return
        try:
            msg = await topico.fetch_message(r[0][1])
            await msg.edit(embeds=[await self._embed_finalizado(canal_id), *msg.embeds[1:]])
        except discord.HTTPException as e:
            print(f"[Finalizado] não consegui editar {canal_id}: {str(e)[:200]}")

    async def _reacao_pago(self, payload: discord.RawReactionActionEvent):
        """✅ no pagamento, dentro do tópico: só as donas marcam como pago."""
        if str(payload.emoji) != EMOJI_PAGO or not self.bot.user or payload.user_id == self.bot.user.id:
            return
        r = await self.ler("SELECT canal_id, farm_id, ticket, valor, valor_final, tempo FROM finalizados_farm WHERE msg_id = ?", (payload.message_id,))
        if not r:
            return
        topico = await self._topico(payload.channel_id)
        if payload.user_id not in self.g["IDS_USUARIOS_TOTAL"]:
            try:
                await topico.get_partial_message(payload.message_id).remove_reaction(payload.emoji, discord.Object(payload.user_id))
            except (discord.HTTPException, AttributeError):
                pass
            return
        canal_id, farm, ticket, valor, final, tempo = r[0]
        if not await self.gravar("UPDATE finalizados_farm SET pago_em = ? WHERE canal_id = ? AND pago_em IS NULL", (time.time(), canal_id)):
            return
        e = self.embed("pago", ticket=ticket, valor=self.brl(final) if final is not None else valor, tempo=tempo, data=f"{datetime.now(FUSO):%d/%m/%Y}")
        link = ""
        if topico:
            try:
                link = (await topico.send(embed=e, mention_author=False, allowed_mentions=discord.AllowedMentions.none(), reference=discord.MessageReference(
                    message_id=payload.message_id, channel_id=topico.id, fail_if_not_exists=False))).jump_url
                msg = await topico.fetch_message(payload.message_id)
                verde = [x.copy() for x in msg.embeds]
                for x in verde:
                    x.colour = e.colour
                await msg.edit(embeds=verde)
            except discord.HTTPException as erro:
                print(f"[Pago] tópico: {str(erro)[:200]}")
        await self.pago_no_pv(farm, e, link)


def texto_pausa(fora, inicio, fim) -> str:
    """Quantos dias ficaram pausados enquanto o pedido estava com o farm."""
    n = sum(inicio < d <= fim for d in fora)
    return f", {n} dia{'s' * (n > 1)} pausado{'s' * (n > 1)}" if n else ""
