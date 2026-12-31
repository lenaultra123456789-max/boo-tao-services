"""
Cantinho: liga o bot ao site da DS (o mesmo arquivo vai nos 3 bots).

O que ele faz no bot:
  - recebe do site o servidor, canais, cargos, imagens e textos (no lugar dos /definir_*)
  - entrada e saída, boost e cargo automático
  - logs de foto, apelido, mensagens apagadas e editadas (tickets ficam de fora)
  - comandos personalizados e modelos (embed ou container, botões dentro ou fora)
  - manda os transcripts para o cantinho certo
  - sorteios montados pelo site (só nos bots com sorteio=True)
  - tabelas de valores, painéis de ticket, contagem de parcerias e cargos por boost
  - fixados: mensagens que ficam sempre por último no canal

Você não precisa editar este arquivo. Tudo é configurado pelo site.
"""
import asyncio
import gzip
import hashlib
import io
import json
import os
import random
import re
import sqlite3
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote

import aiohttp
import discord
from discord import app_commands, ui

if not hasattr(ui, "LayoutView"):
    raise RuntimeError("Atualize o discord.py da hospedagem: coloque discord.py>=2.6 no requirements.txt")

PASTA = Path(__file__).resolve().parent
ARQ_CACHE = PASTA / "cantinho_cache.json"
ARQ_BOTOES = PASTA / "cantinho_botoes.db"

ESTILOS = {
    "cinza": discord.ButtonStyle.secondary,
    "azul": discord.ButtonStyle.primary,
    "verde": discord.ButtonStyle.success,
    "vermelho": discord.ButtonStyle.danger,
}


# ------------------------------------------------------------------ utilidades
def _int(v) -> int:
    try:
        return int(v or 0)
    except (TypeError, ValueError):
        return 0


def _url(v) -> str:
    v = str(v or "").strip()
    return v if v.startswith(("http://", "https://", "attachment://")) else ""


def _cor(v) -> int:
    t = str(v or "").strip().lstrip("#")
    return int(t, 16) if re.fullmatch(r"[0-9a-fA-F]{6}", t) else 0xDF44F8


def _emoji(v):
    v = str(v or "").strip()
    return discord.PartialEmoji.from_str(v) if v else None


def contexto(guild=None, membro=None, alvo=None) -> dict:
    """Valores das variáveis {user}, {nome}, {servidor}..."""
    limpo = lambda s: discord.utils.escape_mentions(discord.utils.escape_markdown(str(s)))
    c = {
        "servidor": guild.name if guild else "",
        "membros": str(guild.member_count or 0) if guild else "",
        "boosts": str(guild.premium_subscription_count or 0) if guild else "",
    }
    if membro:
        c.update(user=membro.mention, nome=limpo(membro.display_name), id=str(membro.id),
                 avatar=membro.display_avatar.url)
    if alvo:
        c.update(alvo=alvo.mention, alvo_nome=limpo(alvo.display_name))
    return c


def preencher(texto, ctx: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: ctx.get(m.group(1), m.group(0)), str(texto or ""))


# ==============================================================================
# Textos: cada texto do bot passa por TX(), que usa o que foi escrito no site
# ==============================================================================
_TEXTOS: dict[str, str] = {}
_LIMITES = {"titulo": 256, "descricao": 4096, "rodape": 2048, "autor": 256, "campo_nome": 256, "campo_valor": 1024,
            "botao": 80, "opcao": 100, "opcao_desc": 100, "placeholder": 150, "campo": 45, "dica": 100, "janela": 45,
            "resposta": 2000, "cor": 7, "comando": 100}
# partes que podem ficar em branco; nas outras o Discord recusaria a mensagem
_PODE_VAZIO = {"titulo", "rodape", "autor", "dica"}


def TX(chave: str, original, **variaveis):
    """Texto editável: devolve o do site, com as {variáveis} preenchidas, ou o original."""
    novo = _TEXTOS.get(chave)
    if novo is None:
        return original
    return preencher(novo, {k: str(v) for k, v in variaveis.items()})[:_LIMITES.get(chave.split(":")[1], 2000)]


def TXC(chave: str, original):
    novo = _TEXTOS.get(chave)
    return _cor(novo) if novo else original


def mencoes(msg: dict, everyone: bool = False) -> discord.AllowedMentions:
    """Só marca os cargos que estão escritos na mensagem (nome de membro não consegue marcar ninguém)."""
    bruto = json.dumps(msg, ensure_ascii=False)
    cargos = [discord.Object(int(i)) for i in set(re.findall(r"<@&(\d{15,21})>", bruto))][:50]
    return discord.AllowedMentions(
        users=True, roles=cargos, everyone=everyone and bool(re.search(r"@(everyone|here)", bruto)))


def embed_para_msg(e: discord.Embed, conteudo: str = "", botoes=None) -> dict:
    """Transforma um embed do bot no formato do editor do site."""
    return {
        "modo": "embed", "conteudo": conteudo, "botoes": botoes or [],
        "embed": {
            "cor": f"#{(e.color.value if e.color else 0xDF44F8):06x}", "titulo": e.title or "",
            "descricao": e.description or "", "imagem": e.image.url or "", "thumb": e.thumbnail.url or "",
            "rodape": e.footer.text or "", "autor": e.author.name or "", "campos": [],
        },
    }


# --------------------------------------------------------------------- botões
def _db():
    c = sqlite3.connect(ARQ_BOTOES)
    c.execute("CREATE TABLE IF NOT EXISTS botoes (id TEXT PRIMARY KEY, dados TEXT NOT NULL)")
    c.execute("CREATE TABLE IF NOT EXISTS sorteios (id TEXT PRIMARY KEY, dados TEXT NOT NULL, msg_id INTEGER, "
              "termina INTEGER NOT NULL, status TEXT NOT NULL, ganhadores TEXT NOT NULL DEFAULT '[]')")
    c.execute("CREATE TABLE IF NOT EXISTS sorteio_gente (sid TEXT, uid INTEGER, PRIMARY KEY (sid, uid))")
    c.execute("CREATE TABLE IF NOT EXISTS sorteio_msgs (sid TEXT, uid INTEGER, n INTEGER NOT NULL, PRIMARY KEY (sid, uid))")
    return c


def _fazer_botao(b: dict, ctx: dict):
    rotulo = preencher(b.get("rotulo"), ctx)[:80] or None
    emoji = _emoji(b.get("emoji"))
    if not rotulo and not emoji:
        rotulo = "Abrir"
    if b.get("acao", "link") == "link":
        url = _url(preencher(b.get("url"), ctx))
        if not url:
            raise ValueError(f"O botão “{rotulo or 'sem nome'}” está sem link.")
        return ui.Button(label=rotulo, emoji=emoji, url=url)
    # a ação fica guardada no bot para o botão funcionar mesmo depois de reiniciar
    dados = json.dumps(b, ensure_ascii=False, sort_keys=True)
    bid = hashlib.sha256(dados.encode()).hexdigest()[:20]
    with _db() as c:
        c.execute("INSERT OR IGNORE INTO botoes VALUES (?, ?)", (bid, dados))
    return ui.Button(label=rotulo, emoji=emoji, custom_id=f"cantinho:{bid}",
                     style=ESTILOS.get(b.get("estilo"), discord.ButtonStyle.secondary))


def _linhas(botoes):
    for i in range(0, len(botoes), 5):
        yield ui.ActionRow(*botoes[i:i + 5])


def montar(msg: dict, ctx: dict) -> dict:
    """Devolve os argumentos do send() para um modelo em embed ou container."""
    botoes = (msg.get("botoes") or [])[:25]
    if msg.get("modo") == "texto":
        texto = preencher(msg.get("conteudo"), ctx).strip()[:2000]
        if not texto:
            raise ValueError("A mensagem está vazia.")
        saida = {"content": texto}
    elif msg.get("modo") == "container":
        return {"view": _montar_container(msg, botoes, ctx)}
    else:
        saida = _montar_embed(msg, ctx)
    if botoes:
        v = ui.View(timeout=None)
        for b in botoes:
            v.add_item(_fazer_botao(b, ctx))
        saida["view"] = v
    return saida


def _montar_embed(msg: dict, ctx: dict) -> dict:
    e = msg.get("embed") or {}
    p = lambda k, n: preencher(e.get(k), ctx)[:n]
    emb = discord.Embed(title=p("titulo", 256) or None, description=p("descricao", 4096) or None,
                        url=_url(p("link", 500)) or None, color=_cor(e.get("cor")))
    if p("autor", 256):
        emb.set_author(name=p("autor", 256), icon_url=_url(p("autorIcone", 900)) or None)
    if _url(p("imagem", 900)):
        emb.set_image(url=_url(p("imagem", 900)))
    if _url(p("thumb", 900)):
        emb.set_thumbnail(url=_url(p("thumb", 900)))
    if p("rodape", 2048):
        emb.set_footer(text=p("rodape", 2048))
    for c in (e.get("campos") or [])[:25]:
        emb.add_field(name=preencher(c.get("n"), ctx)[:256] or "​",
                      value=preencher(c.get("v"), ctx)[:1024] or "​", inline=bool(c.get("inline")))
    saida = {}
    if len(emb) or emb.image.url or emb.thumbnail.url:
        saida["embed"] = emb
    texto = preencher(msg.get("conteudo"), ctx).strip()[:2000]
    if texto:
        saida["content"] = texto
    if not saida:
        raise ValueError("A mensagem está vazia.")
    return saida


def _montar_container(msg: dict, botoes: list, ctx: dict) -> ui.LayoutView:
    c = msg.get("container") or {}
    itens = []
    for b in c.get("blocos") or []:
        t = b.get("t")
        texto = preencher(b.get("v"), ctx).strip()
        if t == "texto" and texto:
            itens.append(ui.TextDisplay(texto))
        elif t == "separador":
            itens.append(ui.Separator(
                visible=b.get("linha") is not False,
                spacing=discord.SeparatorSpacing.large if b.get("grande") else discord.SeparatorSpacing.small))
        elif t == "imagens":
            urls = [u for u in (_url(preencher(x, ctx)) for x in b.get("urls") or []) if u][:10]
            if urls:
                itens.append(ui.MediaGallery(*[discord.MediaGalleryItem(u) for u in urls]))
        elif t == "secao" and texto:
            thumb = _url(preencher(b.get("thumb"), ctx))
            itens.append(ui.Section(ui.TextDisplay(texto), accessory=ui.Thumbnail(thumb))
                         if thumb else ui.TextDisplay(texto))
    dentro = [_fazer_botao(b, ctx) for b in botoes if b.get("lugar") != "fora"]
    fora = [_fazer_botao(b, ctx) for b in botoes if b.get("lugar") == "fora"]
    itens += list(_linhas(dentro))
    v = ui.LayoutView(timeout=None)
    texto = preencher(msg.get("conteudo"), ctx).strip()
    if texto:
        v.add_item(ui.TextDisplay(texto))
    if itens:
        v.add_item(ui.Container(*itens, accent_color=_cor(c.get("cor"))))
    for linha in _linhas(fora):
        v.add_item(linha)
    if not v.children:
        raise ValueError("O container está vazio.")
    return v


def erro_legivel(e: Exception) -> str:
    if isinstance(e, discord.Forbidden):
        return "O bot não tem permissão para isso nesse canal ou cargo."
    if isinstance(e, discord.HTTPException):
        return f"O Discord recusou: {str(e.text)[:300]}"
    return str(e)[:300] or type(e).__name__


# ----------------------------------------------------------------- transportes
class SiteRemoto:
    """Bot em outra hospedagem: conversa com o site usando a chave dele."""

    def __init__(self, conexao: str):
        base, bot_id, chave = conexao.strip().strip('"').split("#")
        self.base = base.rstrip("/")
        self.cab = {"Authorization": f"Bearer {bot_id}.{chave}"}
        self.sessao = None

    async def _post(self, caminho, espera=60, **kw):
        if self.sessao is None or self.sessao.closed:
            self.sessao = aiohttp.ClientSession(headers=self.cab)
        async with self.sessao.post(self.base + "/cantinhos/bot/" + caminho, allow_redirects=False,
                                    timeout=aiohttp.ClientTimeout(total=espera), **kw) as r:
            if r.status == 401:
                raise RuntimeError("chave recusada. Gere outra no cantinho, em Conexão, e troque a variável CANTINHO")
            if r.status != 200:
                raise RuntimeError(f"o site respondeu {r.status}")
            return await r.json()

    async def sync(self, dados):
        return await self._post("sync", json=dados)

    async def transcript(self, meta, conteudo: bytes):
        return await self._post(
            "transcript?meta=" + quote(json.dumps(meta)), espera=120,
            data=await asyncio.to_thread(gzip.compress, conteudo, 6),
            headers={"Content-Type": "application/octet-stream"})


# ------------------------------------------------------------------- principal
# ==============================================================================
# Ficha de login: perguntas editáveis no site e um campo da embed por resposta, fácil de copiar no celular
# ==============================================================================
LOGIN_PADRAO = {
    "titulo": "Ficha de Login",
    "perguntas": [
        {"pergunta": "Servidor", "dica": "Ex.: América, Europa, Ásia...", "longa": False, "obrigatoria": True, "copiar": False},
        {"pergunta": "Email / User", "dica": "Digite o e-mail ou usuário da conta...", "longa": False, "obrigatoria": True, "copiar": True},
        {"pergunta": "Senha", "dica": "Digite a senha da conta...", "longa": False, "obrigatoria": True, "copiar": True},
        {"pergunta": "Observações", "dica": "Ex.: não mexa na build, não gaste resinas...", "longa": True, "obrigatoria": False, "copiar": False},
    ],
}
# Formulário do /exploracao. Começa desligado: a dona liga e muda as perguntas no site, em Cantinho > Exploração.
EXPLORACAO_PADRAO = {
    "ativo": False,
    "guias": [],  # passo a passo com imagens, um botão cada
    "imagens": True,  # botão de enviar imagens
    "titulo": "Ficha de Exploração",
    "perguntas": [
        {"pergunta": "Quais regiões?", "dica": "Ex.: Natlan e Fontaine", "longa": False, "obrigatoria": True, "copiar": False},
        {"pergunta": "Até quanto por cento?", "dica": "", "longa": False, "obrigatoria": True, "copiar": False, "tipo": "opcoes",
         "opcoes": [{"nome": "80%", "descricao": ""}, {"nome": "100%", "descricao": ""}]},
        {"pergunta": "Tem a bússola do tesouro?", "dica": "", "longa": False, "obrigatoria": True, "copiar": False, "tipo": "opcoes",
         "opcoes": [{"nome": "Sim", "descricao": ""}, {"nome": "Não", "descricao": ""}]},
    ],
}


def embed_ficha(respostas: list[tuple[str, str, bool]], cor) -> discord.Embed:
    """A ficha numa embed só. respostas = (pergunta, resposta, vai no quadradinho).

    Cada resposta é um campo porque no celular, segurando em cima, o Discord copia só aquele campo.
    Ele copia o valor do jeito que foi escrito, então nada de enfeite ou barra invertida dentro do valor."""
    e = discord.Embed(color=cor)
    for n, (pergunta, resposta, quadro) in enumerate(respostas, 1):
        valor = resposta or "não informado"
        if resposta and quadro and "```" not in resposta:
            valor = f"```\n{resposta}\n```" if "\n" in resposta or "`" in resposta else f"```{resposta}```"
        e.add_field(name=f"{n:02d}⠀﹒⠀𖹭⠀﹒⠀﹕{pergunta}﹕﹕", value=valor[:1024], inline=False)
    return e


def ler_ficha(e: discord.Embed) -> dict[str, str]:
    """O contrário da embed_ficha: pergunta -> resposta, sem a decoração."""
    saida = {}
    for f in e.fields:
        m = re.fullmatch(r"\d+⠀﹒⠀𖹭⠀﹒⠀﹕(.*)﹕﹕", f.name or "", re.S)
        v = f.value or ""
        if len(v) >= 6 and v.startswith("```") and v.endswith("```"):
            v = v[3:-3]
            v = v[1:-1] if v.startswith("\n") and v.endswith("\n") else v
        elif v == "não informado":
            v = ""
        saida[m[1] if m else f.name] = v
    return saida


# ==============================================================================
# Tabelas, painéis de ticket, parcerias, cargos de boost e fechamento do ticket
# ==============================================================================
_BRT = timezone(timedelta(hours=-3))


def ler_giros(texto: str) -> list[dict]:
    """Lê "10 giros: R$ 14,00" do texto da tabela. Quando a quantidade recomeça, é a outra faixa de exploração."""
    grupos = []
    for q, v in re.findall(r"(\d{1,4})\s*giros?\W{0,25}?R\$\s*(\d{1,5}(?:[.,]\d{1,3})*)", texto.replace("\\n", "\n"), re.I):
        v = v.replace(".", "").replace(",", ".") if "," in v else re.sub(r"\.(?=\d{3}$)", "", v)
        if not grupos or int(q) <= max(grupos[-1]):
            grupos.append({})
        grupos[-1][int(q)] = float(v)
    # a conta precisa do 5 e do 60
    return grupos if 1 <= len(grupos) <= 2 and all({5, 60} <= set(g) for g in grupos) else []


def sem_fidelidade(msg: dict) -> dict:
    """Tira de uma mensagem salva as linhas de fidelidade, que só existem na Damselette."""
    msg = json.loads(json.dumps(msg))
    limpa = lambda t: "\n".join(l for l in str(t or "").split("\n") if not re.search(r"\{(fidelidade|tickets|mes)\}", l))
    if (msg.get("embed") or {}).get("descricao"):
        msg["embed"]["descricao"] = limpa(msg["embed"]["descricao"])
    for b in (msg.get("container") or {}).get("blocos") or []:
        if b.get("v"):
            b["v"] = limpa(b["v"])
    return msg


def _slug(t) -> str:
    sem_acento = unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", sem_acento.lower()).strip("-")


# nomes que dizem qual painel novo fica no lugar do antigo
NOME_SUPORTE = r"suporte|ajuda|duvida"
NOME_PEDIDO = r"compra|pedido|servico|orcamento|giro|farm|ticket|atendimento"


class _Escolha:
    """Pergunta de escolher: lê a opção marcada como se fosse um texto."""

    def __init__(self, item):
        self.item = item

    @property
    def value(self) -> str:
        v = getattr(self.item, "value", None)
        return str(v or ", ".join(getattr(self.item, "values", None) or []))


def campos_formulario(modal: ui.Modal, perguntas: list[dict], curto: int, longo: int, valores: list[str] | None = None) -> list:
    """Põe as perguntas do site no formulário: de escrever ou de escolher. valores: respostas que já vêm preenchidas."""
    campos, rotulo = [], getattr(ui, "Label", None)  # discord.py 2.6+
    tem = bool(rotulo) and any(p.get("tipo") == "opcoes" and p.get("opcoes") for p in perguntas[:5])
    for n, p in enumerate(perguntas[:5]):
        ja = valores[n] if valores and n < len(valores) else ""
        texto, dica, ops = p["pergunta"][:45], p.get("dica") or None, p.get("opcoes") or []
        obrig = bool(p.get("obrigatoria"))
        if tem and p.get("tipo") == "opcoes" and ops:
            ops = [{"label": o["nome"][:100], "value": o["nome"][:100], "description": (o.get("descricao") or "")[:100] or None} for o in ops[:25]]
            varias = bool(p.get("varias"))
            marcadas = [o for o in ops if ja and (o["value"] == ja or (varias and o["value"] in ja.split(", ")))]
            for o in marcadas if varias else marcadas[:1]:
                o["default"] = True
            if not varias and hasattr(ui, "RadioGroup") and 2 <= len(ops) <= 10:  # discord.py 2.7+
                item = ui.RadioGroup(required=obrig, options=[discord.RadioGroupOption(**o) for o in ops])
            else:
                item = ui.Select(required=obrig, min_values=1 if obrig else 0, max_values=len(ops) if varias else 1,
                                 placeholder="Pode escolher mais de uma" if varias else "Escolha uma opção",
                                 options=[discord.SelectOption(**o) for o in ops])
            modal.add_item(rotulo(text=texto, description=dica, component=item))
            campos.append(_Escolha(item))
            continue
        if not dica and ops:
            dica = " ou ".join(o["nome"] for o in ops)[:100]  # biblioteca antiga: vira pergunta de escrever
        maximo = longo if p.get("longa") else curto
        k = dict(placeholder=dica, required=obrig, max_length=maximo, default=ja[:maximo] or None,
                 style=discord.TextStyle.paragraph if p.get("longa") else discord.TextStyle.short)
        campo = ui.TextInput(**k) if tem else ui.TextInput(label=texto, **k)
        modal.add_item(rotulo(text=texto, component=campo) if tem else campo)
        campos.append(campo)
    return campos


class ModalPainel(ui.Modal):
    """Formulário de um painel de ticket criado no site."""

    def __init__(self, cantinho, painel: dict, opcao: str):
        super().__init__(title=(painel["nome"] or "Abrir ticket")[:45])
        self.cantinho, self.painel, self.opcao = cantinho, painel, opcao
        self.campos = campos_formulario(self, painel["perguntas"], 150, 600)

    async def on_submit(self, it: discord.Interaction):
        await self.cantinho.abrir_do_painel(it, self.painel, self.opcao, [c.value.strip() for c in self.campos])


class _Extras:
    """Parte do Cantinho com as funções acima."""

    def _db2(self):
        c = _db()
        c.execute("CREATE TABLE IF NOT EXISTS parcerias (msg INTEGER PRIMARY KEY, guild INTEGER, promotor INTEGER, "
                  "servidor TEXT, at INTEGER NOT NULL)")
        c.execute("CREATE TABLE IF NOT EXISTS boosts (guild INTEGER, uid INTEGER, n INTEGER NOT NULL, PRIMARY KEY (guild, uid))")
        c.execute("CREATE TABLE IF NOT EXISTS publicados (chave TEXT PRIMARY KEY, canal INTEGER, msg INTEGER)")
        c.execute("CREATE TABLE IF NOT EXISTS valores (chave TEXT PRIMARY KEY, v TEXT)")
        c.execute("CREATE TABLE IF NOT EXISTS contadores (chave TEXT PRIMARY KEY, base INTEGER, n INTEGER)")
        return c

    def _guardado(self, chave, novo=None):
        with self._db2() as c:
            if novo is not None:
                c.execute("INSERT OR REPLACE INTO valores VALUES (?, ?)", (chave, str(novo)))
                return novo
            l = c.execute("SELECT v FROM valores WHERE chave = ?", (chave,)).fetchone()
        return l[0] if l else None

    # ---- tabelas de valores
    def _lista_cfg(self, nome) -> list:
        v = self.cfg.get(nome)
        return v if isinstance(v, list) else []

    def tabela(self, tid: str):
        return next((t for t in self._lista_cfg("tabelas") if t["id"] == tid), None)

    def tabela_botoes(self, tid: str, padrao: list[tuple]) -> list[tuple]:
        """(id, rótulo, emoji) dos botões: os do site, ou os do código."""
        t = self.tabela(tid)
        return [(i["id"], i["rotulo"], i["emoji"]) for i in t["itens"]][:25] if t else padrao

    def tabela_embed(self, tid: str, item: str):
        """Embed editada no site, ou None para usar a do código."""
        t = self.tabela(tid)
        if not t:
            return None
        msg = t.get("inicio") if item == "inicio" else next((i.get("msg") for i in t["itens"] if i["id"] == item), None)
        return montar(msg | {"modo": "embed", "botoes": []}, contexto(self.guild())).get("embed") if msg else None

    def _tabelas_info(self, g) -> list[dict]:
        fn = self.g.get("_tabelas_cantinho")
        return fn(g) if fn else []

    def _tabela_envio(self, t: dict) -> dict:
        saida = montar((t.get("inicio") or {}) | {"modo": "embed", "botoes": []}, contexto(self.guild()))
        v = ui.View(timeout=None)
        for i in t["itens"][:25]:
            v.add_item(ui.Button(label=i["rotulo"][:80] or None, emoji=_emoji(i["emoji"]),
                                 custom_id=f"canttab:{t['id']}:{i['id']}", style=discord.ButtonStyle.secondary))
        return saida | {"view": v}

    async def _clique_tabela(self, it: discord.Interaction, cid: str):
        _, tid, iid = cid.split(":", 2)
        t = self.tabela(tid)
        item = next((i for i in t["itens"] if i["id"] == iid), None) if t else None
        if not item or not item.get("msg"):
            await it.response.send_message("❌ Esta parte da tabela não existe mais.", ephemeral=True)
            return
        await it.response.send_message(**montar(item["msg"], contexto(it.guild, it.user)), ephemeral=True,
                                       allowed_mentions=discord.AllowedMentions.none())

    # ---- mensagens publicadas pelo site, que mudam sozinhas quando ela salva
    async def _publicar(self, chave: str, canal, envio: dict) -> str:
        if not isinstance(canal, discord.TextChannel):
            raise ValueError("Escolha um canal de texto.")
        m = await canal.send(**envio)
        with self._db2() as c:
            c.execute("INSERT OR REPLACE INTO publicados VALUES (?, ?, ?)", (chave, canal.id, m.id))
        return m.jump_url

    async def _republicar(self):
        """Atualiza as tabelas e painéis que já estão no servidor."""
        g = self.guild()
        with self._db2() as c:
            publicados = c.execute("SELECT chave, canal, msg FROM publicados").fetchall()
        for chave, canal, msg in publicados:
            tipo, _, pid = chave.partition(":")
            alvo = self.tabela(pid) if tipo == "tabela" else self.painel(pid)
            if not alvo or not g:
                continue
            marca = hashlib.sha1(json.dumps(alvo, sort_keys=True).encode()).hexdigest()
            if self._marcas.get(chave) == marca:
                continue
            try:
                envio = self._tabela_envio(alvo) if tipo == "tabela" else self._painel_envio(alvo)
                c2 = g.get_channel(canal)
                if c2 and (tipo == "tabela" or (alvo["msg"].get("modo") != "container")):
                    await c2.get_partial_message(msg).edit(**({"content": None} | envio))
                elif c2:
                    await c2.get_partial_message(msg).edit(view=envio["view"])
                self._marcas[chave] = marca
            except discord.NotFound:
                with self._db2() as c:
                    c.execute("DELETE FROM publicados WHERE chave = ?", (chave,))
            except (discord.HTTPException, ValueError) as e:
                self._marcas[chave] = marca
                print(f"[Cantinho] Não atualizei {chave}: {erro_legivel(e)}")

    # ---- painéis de ticket
    def painel(self, pid: str):
        return next((p for p in self._lista_cfg("paineis") if p["id"] == pid), None)

    def painel_do_canal(self, canal):
        m = re.search(r"Painel: (\w+)", getattr(canal, "topic", None) or "")
        return self.painel(m[1]) if m else None

    def _painel_envio(self, p: dict) -> dict:
        msg = p["msg"] | {"botoes": []}
        if p["tipo"] == "menu" and p["opcoes"]:
            item = ui.Select(custom_id=f"cantpainel:{p['id']}", placeholder=p.get("rotulo") or "Escolha uma opção", options=[
                discord.SelectOption(label=o["nome"][:100], value=str(i), emoji=_emoji(o.get("emoji")),
                                     description=(o.get("descricao") or "")[:100] or None)
                for i, o in enumerate(p["opcoes"][:25])])
        else:
            item = ui.Button(custom_id=f"cantpainel:{p['id']}", label=p.get("rotulo") or p["nome"], emoji=_emoji(p.get("emoji")),
                             style=ESTILOS.get(p.get("estilo"), discord.ButtonStyle.secondary))
        saida = montar(msg, contexto(self.guild()))
        if msg.get("modo") == "container":
            saida["view"].add_item(ui.ActionRow(item))
        else:
            saida["view"] = ui.View(timeout=None).add_item(item)
        return saida

    async def _clique_painel(self, it: discord.Interaction, pid: str):
        p = self.painel(pid)
        if not p or not it.guild:
            await it.response.send_message("❌ Este painel não existe mais.", ephemeral=True)
            return
        opcao, escolhidos = "", (it.data or {}).get("values") or []
        if escolhidos:
            i = _int(escolhidos[0])
            if i >= len(p["opcoes"]):
                await it.response.send_message("❌ Essa opção não existe mais.", ephemeral=True)
                return
            opcao = p["opcoes"][i]["nome"]
        await self._segue_painel(it, p, opcao)

    # ---- /painel e /suporte antigos: quando existe um painel novo no lugar, é ele que vale
    def painel_no_lugar(self, qual: str):
        """Painel novo que substitui o antigo ("pedido" ou "suporte"), escolhido no site ou achado pelo nome."""
        escolha = self.secao("paineis_antigos").get(qual) or "auto"
        if escolha != "auto":
            return None if escolha == "antigo" else self.painel(escolha)
        achados = [p for p in self._lista_cfg("paineis") if re.search(NOME_SUPORTE, _slug(p["nome"]))]
        if qual != "suporte":
            achados = [p for p in self._lista_cfg("paineis") if p not in achados and re.search(NOME_PEDIDO, _slug(p["nome"]))]
        return achados[0] if achados else None

    async def usar_novo(self, it: discord.Interaction, qual: str, escolha: str = "") -> bool:
        """Clique em um painel antigo. Devolve True se o painel novo assumiu."""
        p = self.painel_no_lugar(qual) if it.guild else None
        if not p:
            return False
        if p["tipo"] == "menu" and p["opcoes"]:
            alvo = _slug(escolha)
            opcao = next((o["nome"] for o in p["opcoes"] if alvo and _slug(o["nome"]) and
                          (_slug(o["nome"]) in alvo or alvo in _slug(o["nome"]))), "")
            if not opcao:
                await it.response.send_message(**self._painel_envio(p), ephemeral=True)
                return True
            await self._segue_painel(it, p, opcao)
        else:
            await self._segue_painel(it, p, "")
        return True

    async def mandar_novo(self, it: discord.Interaction, qual: str, canal=None) -> bool:
        """/painel e /suporte: manda o painel novo, que depois se atualiza sozinho quando ela salva no site."""
        p = self.painel_no_lugar(qual) if it.guild else None
        canal = canal or it.channel
        if not p or not isinstance(canal, discord.TextChannel):
            return False
        await it.response.defer(ephemeral=True, thinking=True)
        try:
            await self._publicar(f"painel:{p['id']}", canal, self._painel_envio(p))
            await it.followup.send(f"✅ Painel **{p['nome']}** enviado em {canal.mention}. Ele é editado no site, em Tickets.", ephemeral=True)
        except (discord.HTTPException, ValueError) as e:
            await it.followup.send(f"❌ Não consegui enviar o painel: {erro_legivel(e)}", ephemeral=True)
        return True

    async def _segue_painel(self, it: discord.Interaction, p: dict, opcao: str):
        if p["um_por_vez"]:
            aberto = self._ja_aberto(it.guild, it.user, p["id"])
            if aberto:
                await it.response.send_message(f"✿ Você já tem um ticket aberto aqui: {aberto.mention}", ephemeral=True)
                return
        if p["perguntas"]:
            await it.response.send_modal(ModalPainel(self, p, opcao))
        else:
            await self.abrir_do_painel(it, p, opcao, [])

    @staticmethod
    def _ja_aberto(guild, user, pid):
        return next((c for c in guild.text_channels if (c.topic or "").startswith(f"Ticket de {user.id} |")
                     and f"Painel: {pid}" in c.topic and not c.name.startswith("✅")), None)

    def _nome_do_painel(self, p: dict, user, opcao: str) -> tuple[str, int]:
        base = _int(p.get("numero")) or 1
        with self._db2() as c:
            l = c.execute("SELECT base, n FROM contadores WHERE chave = ?", (p["id"],)).fetchone()
            numero = l[1] + 1 if l and l[0] == base else base
            c.execute("INSERT OR REPLACE INTO contadores VALUES (?, ?, ?)", (p["id"], base, numero))
        nome = preencher(p["canal"], {"numero": str(numero), "user": user.name, "opcao": _slug(opcao), "painel": _slug(p["nome"])})
        nome = re.sub(r"-{2,}", "-", re.sub(r"[\s#]+", "-", nome)).strip("-")[:100]
        return nome or f"ticket-{numero}", numero

    async def abrir_do_painel(self, it: discord.Interaction, p: dict, opcao: str, valores: list[str]):
        await it.response.defer(ephemeral=True, thinking=True)
        g, user = it.guild, it.user
        if (g.id, user.id, p["id"]) in self._abrindo:
            await it.followup.send("✿ Seu ticket já está sendo criado.", ephemeral=True)
            return
        self._abrindo.add((g.id, user.id, p["id"]))
        try:
            ver = dict(read_messages=True, send_messages=True, attach_files=True)
            equipe = [r for r in (g.get_role(_int(x)) for x in p["cargos"]) if r] or [
                r for r in (g.get_role(_int(self.g.get(k))) for k in ("ID_CARGO_OWNER", "ID_CARGO_ADM")) if r]
            marcar = self._cargos_da_escolha(g, p, opcao, valores)
            permissoes = {g.default_role: discord.PermissionOverwrite(read_messages=False),
                          user: discord.PermissionOverwrite(**ver),
                          g.me: discord.PermissionOverwrite(read_messages=True, send_messages=True, manage_channels=True)}
            permissoes |= {r: discord.PermissionOverwrite(**ver) for r in (*equipe, *marcar)}
            cat = g.get_channel(_int(p["categoria"]) or _int(self.g.get("ID_CATEGORIA_TICKETS")))
            nome, numero = self._nome_do_painel(p, user, opcao)
            canal = await g.create_text_channel(
                name=nome, category=cat if isinstance(cat, discord.CategoryChannel) else None, overwrites=permissoes,
                topic=f"Ticket de {user.id} | Painel: {p['id']} | {p['nome']}{' · ' + opcao if opcao else ''}"[:1000])
            await self._boas_vindas_ticket(canal, p, user, opcao, valores, numero, marcar or (equipe if p["mencionar"] else []))
            await it.followup.send(f"✅ Ticket criado em {canal.mention}!", ephemeral=True)
        except (discord.HTTPException, ValueError) as e:
            await it.followup.send(f"❌ Não consegui abrir o ticket: {erro_legivel(e)}", ephemeral=True)
        finally:
            self._abrindo.discard((g.id, user.id, p["id"]))

    @staticmethod
    def _cargos_da_escolha(g, p: dict, opcao: str, valores: list[str]) -> list:
        """Cargos escolhidos no site para a opção que a pessoa marcou. Vazio: vale quem atende o painel."""
        marcadas = [o for o in p.get("opcoes") or [] if p["tipo"] == "menu" and opcao and o["nome"] == opcao]
        for q, v in zip(p["perguntas"], valores):
            if q.get("tipo") == "opcoes" and v:
                dentro = f", {v.lower()}, "
                marcadas += [o for o in q.get("opcoes") or [] if (nome := o["nome"][:100].strip().lower()) == v.lower()
                             or (q.get("varias") and f", {nome}, " in dentro)]
        ids = dict.fromkeys(_int(x) for o in marcadas for x in o.get("cargos") or [])
        return [r for r in map(g.get_role, ids) if r]

    async def _boas_vindas_ticket(self, canal, p, user, opcao, valores, numero, marcar):
        linha = self.formulario().get("linha") or "**{pergunta}:** {resposta}"
        respostas = "\n".join(preencher(linha, {"n": f"{n:02d}", "pergunta": q["nome"], "resposta": v or "não informado"})
                              for n, (q, v) in enumerate(zip(p["perguntas"], valores), 1))
        ctx = contexto(canal.guild, user) | {"respostas": respostas, "opcao": opcao or p["nome"], "painel": p["nome"],
                                             "numero": str(numero), "cliente": user.mention, "motivo": opcao or p["nome"]}
        try:
            embed = montar((p.get("abertura") or {}) | {"modo": "embed", "botoes": []}, ctx).get("embed")
        except ValueError:
            embed = None
        embed = embed or discord.Embed(description=f"Olá, {user.mention}! Logo alguém da equipe vai te atender.",
                                       color=_cor(self.g.get("COR_CANTINHO")))
        if respostas and "{respostas}" not in json.dumps(p.get("abertura") or {}) and len(respostas) <= 1024:
            embed.add_field(name="Respostas", value=respostas, inline=False)  # com o enfeite escolhido em Tickets
        else:
            self.conferir_ticket(embed, {"perguntas": p["perguntas"]}, valores)
        controles = self.g.get("ControlesTicketView")
        texto = " ".join([user.mention, *(r.mention for r in marcar)])
        m = await canal.send(texto[:2000], embed=embed, allowed_mentions=discord.AllowedMentions(users=True, roles=True),
                             **({"view": controles()} if controles else {}))
        try:
            await m.pin()
        except discord.HTTPException:
            pass
        for nome, args in (("registrar_abertura_ticket_mensal", (user, canal)),
                           ("excluir_cupom_terca_ativo", ("ticket aberto por cliente", user.id))):
            fn = self.g.get(nome)
            if fn:
                try:
                    await fn(*args)
                except Exception as e:
                    print(f"[Cantinho] {nome}: {erro_legivel(e)}")

    def categoria_final(self, canal) -> int:
        """Para onde o ticket vai depois do /feedback: a do painel, ou a geral."""
        p = self.painel_do_canal(canal)
        return _int((p or {}).get("categoria_final")) or _int(self.g.get("ID_CATEGORIA_FINALIZADOS"))

    def canal_transcript(self, canal) -> int:
        p = self.painel_do_canal(canal)
        return _int((p or {}).get("canal_transcript")) or _int(self.g.get("ID_CANAL_LOGS"))

    # ---- fechamento do ticket
    def tempo_fechar(self) -> int:
        """Quanto tempo o fechamento deve levar, pela média dos últimos."""
        try:
            return max(8, round(float(self._guardado("tempo_fechar") or 10)))
        except ValueError:
            return 10

    def anotar_fechar(self, segundos: float):
        self._guardado("tempo_fechar", round((self.tempo_fechar() * 2 + min(segundos, 300)) / 3, 1))

    def fechando(self, canal_id: int) -> bool:
        """True se esse ticket já está sendo fechado."""
        if time.time() - self._fechando.get(canal_id, 0) < 180:
            return True
        self._fechando[canal_id] = time.time()
        return False

    # ---- parcerias
    def anotar_parceria(self, msg: discord.Message, servidor: str = ""):
        with self._db2() as c:
            c.execute("INSERT OR IGNORE INTO parcerias VALUES (?, ?, ?, ?, ?)",
                      (msg.id, msg.guild.id, msg.author.id, str(servidor or "")[:100], int(msg.created_at.timestamp())))

    def promotores(self, g) -> list[dict]:
        agora = datetime.now(_BRT)
        hoje = agora.replace(hour=0, minute=0, second=0, microsecond=0)
        semana, mes = hoje - timedelta(days=hoje.weekday()), hoje.replace(day=1)
        with self._db2() as c:
            linhas = c.execute("SELECT promotor, COUNT(*), SUM(at >= ?), SUM(at >= ?), MAX(at) FROM parcerias WHERE guild = ? "
                               "GROUP BY promotor", (int(mes.timestamp()), int(semana.timestamp()), g.id)).fetchall()
        lista = [{"id": str(p), "total": t, "mes": m or 0, "semana": s or 0, "ultima": u} for p, t, m, s, u in linhas]
        cargo = g.get_role(_int(self.g.get("ID_CARGO_PROMOTOR")))
        tem = {x["id"] for x in lista}
        lista += [{"id": str(m.id), "total": 0, "mes": 0, "semana": 0, "ultima": 0} for m in (cargo.members if cargo else [])
                  if not m.bot and str(m.id) not in tem]
        for x in lista:
            m = g.get_member(int(x["id"]))
            x["nome"] = m.display_name if m else "Saiu do servidor"
        return sorted(lista, key=lambda x: (-x["total"], x["nome"].lower()))

    def embed_promotores(self, g, membro=None, cor=0) -> discord.Embed:
        lista = self.promotores(g)
        e = discord.Embed(color=cor)
        if membro:
            x = next((x for x in lista if x["id"] == str(membro.id)), None) or {"total": 0, "mes": 0, "semana": 0, "ultima": 0}
            with self._db2() as c:
                ult = c.execute("SELECT servidor, at, msg FROM parcerias WHERE guild = ? AND promotor = ? ORDER BY at DESC LIMIT 5",
                                (g.id, membro.id)).fetchall()
            canal = _int(self.g.get("ID_CANAL_PARCERIAS"))
            e.title = "Parcerias do promotor"
            e.description = membro.mention
            e.set_thumbnail(url=membro.display_avatar.url)
            for nome, k in (("Total", "total"), ("Este mês", "mes"), ("Esta semana", "semana")):
                e.add_field(name=nome, value=f"**{x[k]}**")
            if ult:
                e.add_field(name="Últimas", inline=False, value="\n".join(
                    f"• [{discord.utils.escape_markdown(s or 'Parceria')[:60]}](https://discord.com/channels/{g.id}/{canal}/{m}) <t:{a}:R>"
                    for s, a, m in ult)[:1024])
            return e
        e.title = "Promotores"
        linhas = [f"`{n:02d}` <@{x['id']}> — **{x['total']}** parcerias · {x['mes']} no mês · {x['semana']} na semana"
                  for n, x in enumerate(lista[:30], 1)]
        e.description = "\n".join(linhas) or "Ainda não tem nenhuma parceria contada."
        e.set_footer(text=f"{sum(x['total'] for x in lista)} parcerias no total")
        return e

    async def contar_parcerias_antigas(self, de_novo=False) -> int:
        """Conta as parcerias postadas antes desta versão: são as mensagens que o bot respondeu no canal."""
        g, canal_id = self.guild(), _int(self.g.get("ID_CANAL_PARCERIAS"))
        canal = g.get_channel(canal_id) if g and canal_id else None
        if not isinstance(canal, discord.TextChannel) or (not de_novo and self._guardado(f"parcerias:{canal_id}")):
            return 0
        respondidas, mensagens = set(), {}
        async for m in canal.history(limit=10000):
            if m.author.id == self.bot.user.id and m.reference and m.reference.message_id:
                respondidas.add(m.reference.message_id)
            elif not m.author.bot:
                mensagens[m.id] = m
        nome = self.g.get("_extrair_nome_servidor_parceria")
        achadas = [mensagens[i] for i in respondidas if i in mensagens]
        for m in achadas:
            self.anotar_parceria(m, nome(m.content) if nome else "")
        self._guardado(f"parcerias:{canal_id}", len(achadas))
        return len(achadas)

    # ---- cargos por quantidade de boosts
    # O Discord não conta para os bots quantos boosts cada pessoa deu. O bot conta pelas mensagens de boost do servidor.
    def boosts_de(self, g, uid) -> int:
        with self._db2() as c:
            l = c.execute("SELECT n FROM boosts WHERE guild = ? AND uid = ?", (g.id, uid)).fetchone()
        return l[0] if l else 0

    async def definir_boosts(self, m: discord.Member, n: int):
        with self._db2() as c:
            c.execute("INSERT OR REPLACE INTO boosts VALUES (?, ?, ?)", (m.guild.id, m.id, max(0, min(n, 99))))
        cfg = self.secao("boostcargos")
        for chave, minimo in (("c1", 1), ("c2", 2)):
            cargo = m.guild.get_role(_int(cfg.get(chave)))
            if not cargo or (cargo in m.roles) == (n >= minimo):
                continue
            try:
                await self._mexer_cargo(m.guild, m, cargo.id, dar=n >= minimo)
                self.avisos.pop("boost", None)
            except (discord.HTTPException, ValueError) as e:
                self.avisos["boost"] = f"Cargo de boost {cargo.name}: {erro_legivel(e)}"

    async def _contou_boost(self, msg: discord.Message):
        novos = _int(msg.content.strip()) if msg.content.strip().isdigit() else 1
        await self.definir_boosts(msg.author, self.boosts_de(msg.guild, msg.author.id) + max(1, novos))

    async def sincronizar_boosts(self, de_novo=False):
        """Confere quem está dando boost agora e entrega os cargos certos."""
        g = self.guild()
        if not g:
            return
        ativos = [m for m in g.members if m.premium_since]
        faltam = {m.id: m for m in ativos if de_novo or not self.boosts_de(g, m.id)}
        achados: dict[int, int] = {}
        if faltam and g.system_channel:
            try:
                async for msg in g.system_channel.history(limit=5000, after=min(m.premium_since for m in faltam.values()) - timedelta(minutes=5)):
                    if msg.type.name.startswith("premium_guild") and msg.author.id in faltam \
                            and msg.created_at >= faltam[msg.author.id].premium_since - timedelta(minutes=5):
                        achados[msg.author.id] = achados.get(msg.author.id, 0) + (int(msg.content) if msg.content.strip().isdigit() else 1)
            except discord.HTTPException as e:
                print(f"[Boost] Não li o canal do sistema: {erro_legivel(e)}")
        for m in ativos:
            await self.definir_boosts(m, max(1, achados.get(m.id, 0)) if m.id in faltam else self.boosts_de(g, m.id))
        with self._db2() as c:
            antigos = [u for (u,) in c.execute("SELECT uid FROM boosts WHERE guild = ? AND n > 0", (g.id,))]
        quem = {m.id for m in ativos}
        for uid in antigos:
            m = g.get_member(uid)
            if uid not in quem and m:
                await self.definir_boosts(m, 0)

    def _boosts_info(self, g) -> list[dict]:
        return [{"id": str(m.id), "nome": m.display_name, "n": self.boosts_de(g, m.id)} for m in g.members if m.premium_since][:100]

    # ---- fixados: mensagens que ficam sempre por último no canal
    def _fixados(self) -> dict[int, dict]:
        """{canal: fixado} só dos que estão ligados."""
        return {_int(f["canal"]): f for f in self._lista_cfg("fixados") if f.get("ativo") and _int(f.get("canal"))}

    def _fix_db(self):
        c = self._db2()
        c.execute("CREATE TABLE IF NOT EXISTS fixados (canal INTEGER PRIMARY KEY, msg INTEGER NOT NULL, marca TEXT NOT NULL)")
        return c

    async def _apagar_fixado(self, g, canal_id: int, msg_id: int):
        canal = g.get_channel(canal_id)
        if canal:
            try:
                await canal.get_partial_message(msg_id).delete()
            except discord.NotFound:
                pass

    async def _descer_fixado(self, canal_id: int):
        """Manda o fixado de novo embaixo e apaga o de cima. Não faz nada se ele já é a última mensagem."""
        async with self._fix_trava:
            g, f = self.guild(), self._fixados().get(canal_id)
            canal = g.get_channel(canal_id) if g and f else None
            if not isinstance(canal, discord.TextChannel):
                return
            marca = hashlib.sha1(json.dumps(f["msg"], sort_keys=True).encode()).hexdigest()
            with self._fix_db() as c:
                velho = c.execute("SELECT msg, marca FROM fixados WHERE canal = ?", (canal_id,)).fetchone()
            if velho and velho[1] == marca and canal.last_message_id == velho[0]:
                return
            aviso = f"fixado:{canal_id}"
            try:
                m = await canal.send(**montar(f["msg"], contexto(g)), silent=True, allowed_mentions=discord.AllowedMentions.none())
                with self._fix_db() as c:
                    c.execute("INSERT OR REPLACE INTO fixados VALUES (?, ?, ?)", (canal_id, m.id, marca))
                if velho:  # só apaga depois que o novo saiu, então o canal nunca fica sem ele
                    await self._apagar_fixado(g, canal_id, velho[0])
                self.avisos.pop(aviso, None)
            except (discord.HTTPException, ValueError) as e:
                self.avisos[aviso] = f"Fixado de #{canal.name}: {erro_legivel(e)}"
                print(f"[Fixados] #{canal.name}: {erro_legivel(e)}")

    async def _sincronizar_fixados(self):
        """Salvou no site ou o bot ligou: tira os desligados e põe os ligados embaixo."""
        g, ligados = self.guild(), self._fixados()
        if not g:
            return
        with self._fix_db() as c:
            postados = c.execute("SELECT canal, msg FROM fixados").fetchall()
        for canal_id, msg_id in postados:
            if canal_id in ligados:
                continue
            try:
                await self._apagar_fixado(g, canal_id, msg_id)
            except discord.HTTPException as e:
                print(f"[Fixados] {erro_legivel(e)}")
                continue
            self.avisos.pop(f"fixado:{canal_id}", None)
            with self._fix_db() as c:
                c.execute("DELETE FROM fixados WHERE canal = ?", (canal_id,))
        for canal_id in ligados:
            await self._descer_fixado(canal_id)

    async def _fixado_ao_mensagem(self, msg: discord.Message):
        """Vale para mensagem de gente e de bot. Espera um pouco, para não mandar de novo a cada linha da conversa."""
        f = self._fixados().get(msg.channel.id) if self._daqui(msg.guild) else None
        if not f or msg.channel.id in self._fix_esperando:
            return
        self._fix_esperando.add(msg.channel.id)
        try:
            await asyncio.sleep(max(3, min(600, _int(f.get("espera")) or 5)))
        finally:
            self._fix_esperando.discard(msg.channel.id)
        await self._descer_fixado(msg.channel.id)

    # ---- pedidos do site
    async def _pedido_extra(self, g, a: dict):
        """Devolve o link, ou None se não é um pedido daqui."""
        fazer, canal = a.get("fazer"), g.get_channel(_int(a.get("canal")))
        if fazer == "tabela_publicar":
            t = self.tabela(a.get("pid"))
            nativa = self.g.get("_publicar_tabela_site")
            if a.get("pid") in ("script", "manual", "slot1", "slot2") and nativa:
                if not isinstance(canal, discord.TextChannel):
                    raise ValueError("Escolha um canal de texto.")
                return await nativa(g, a["pid"], canal)
            if not t:
                raise ValueError("Salve a tabela antes de mandar.")
            return await self._publicar(f"tabela:{t['id']}", canal, self._tabela_envio(t))
        if fazer == "tabela_salvar":
            fn = self.g.get("_salvar_tabela_site")
            if not fn:
                raise ValueError("Este bot não tem essa tabela.")
            await fn(g, a["tabela"])
            return ""
        if fazer == "painel_publicar":
            p = self.painel(a.get("pid"))
            if not p:
                raise ValueError("Salve o painel antes de mandar.")
            return await self._publicar(f"painel:{p['id']}", canal, self._painel_envio(p))
        if fazer == "parcerias_contar":
            self._fundo = asyncio.create_task(self.contar_parcerias_antigas(de_novo=True))  # demora, não segura o site
            return ""
        if fazer == "boosts_contar":
            self._fundo2 = asyncio.create_task(self.sincronizar_boosts(de_novo=True))
            return ""
        if fazer == "boost_definir":
            m = g.get_member(_int(a.get("pid")))
            if not m:
                raise ValueError("Essa pessoa não está no servidor.")
            await self.definir_boosts(m, _int(a.get("n")))
            return ""
        return None

    async def _tarefas_iniciais(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(20)  # espera a lista de membros carregar
        for nome, fn in (("Parcerias", self.contar_parcerias_antigas), ("Boost", self.sincronizar_boosts),
                         ("Painéis", self._republicar), ("Fixados", self._sincronizar_fixados)):
            try:
                await fn()
            except Exception as e:
                print(f"[{nome}] {erro_legivel(e)}")


class Cantinho(_Extras):
    """
    campos: lista de dicts {chave, rotulo, grupo, tipo, vars, ajuda?}
      tipo: canal, voz, categoria, forum, cargo (um) | categorias, cargos (vários) | imagem, texto, emoji
      vars: nomes das variáveis do bot que recebem o valor
    """

    def __init__(self, bot, g: dict, campos: list, *, padroes=None, guild_padrao="",
                 abrir_ticket=None, abrir_suporte=None, transporte=None, sorteio=False, extra=None,
                 textos=(), listas=(), formulario=None):
        self.bot, self.g, self.campos = bot, g, campos
        self.textos, self.listas, self.form_padrao = textos, listas, formulario or {}
        self._cat, self._originais, self._desc_original, self._listas_orig = None, {}, {}, {}
        self._descricoes_mudaram = False
        self._marcas, self._abrindo, self._fechando = {}, set(), {}
        self._fix_trava, self._fix_esperando = asyncio.Lock(), set()
        self.padroes_fn = padroes or (lambda guild: {})
        self.guild_padrao = guild_padrao
        self.abrir_ticket, self.abrir_suporte = abrir_ticket, abrir_suporte
        self.transporte = transporte
        self.sorteio = sorteio
        self.extra = extra  # ações próprias do bot, pedidas pelo site (ex.: cores)
        self._sujos: set[str] = set()  # sorteios com o contador do botão para atualizar
        self.cfg: dict = {}
        self.versao = -1
        self.avisos: dict[str, str] = {}
        self._meus: dict[int, list[str]] = {}
        self._assin_cmds = None
        self._nativos = {}  # comandos que vêm no código do bot
        self._boost_visto: dict[int, float] = {}
        self._tarefa = None
        self._resultados: list[dict] = []
        try:
            salvo = json.loads(ARQ_CACHE.read_text("utf-8"))
            self.cfg, self.versao = salvo["cfg"], salvo["versao"]
        except (OSError, ValueError, KeyError):
            pass
        self.aplicar()

    # ---- começo
    def iniciar(self):
        """Chame no setup_hook, depois de definir bot.tree.interaction_check."""
        if self.transporte is None:
            con = os.getenv("CANTINHO", "")
            if con.count("#") == 2:
                self.transporte = SiteRemoto(con)
            else:
                print("[Cantinho] Falta a variável CANTINHO. Pegue no site, em Conexão. "
                      "Até lá o bot usa a última configuração salva.")
        self._aplicar_desligados()
        antes = self.bot.tree.interaction_check

        async def checar(interaction: discord.Interaction) -> bool:
            if interaction.command and interaction.command.extras.get("cantinho"):
                return True  # a permissão do comando personalizado é conferida nele mesmo
            return await antes(interaction)

        self.bot.tree.interaction_check = checar
        for nome, fn in (
            ("on_interaction", self._ao_clicar), ("on_message", self._ao_mensagem),
            ("on_message", self._fixado_ao_mensagem),
            ("on_member_join", self._ao_entrar), ("on_member_remove", self._ao_sair),
            ("on_member_update", self._ao_mudar_membro), ("on_user_update", self._ao_mudar_usuario),
            ("on_raw_message_edit", self._ao_editar), ("on_raw_message_delete", self._ao_apagar),
            ("on_raw_bulk_message_delete", self._ao_apagar_varias),
        ):
            self.bot.add_listener(fn, nome)
        self._tarefa = asyncio.create_task(self._laco())
        self._tarefa3 = asyncio.create_task(self._tarefas_iniciais())
        if self.sorteio:
            self._tarefa2 = asyncio.create_task(self._laco_sorteios())

    # ---- configuração
    def secao(self, nome) -> dict:
        v = self.cfg.get(nome)
        return v if isinstance(v, dict) else {}

    def controla(self, nome) -> bool:
        """True quando a entrada/boost já foi salva no site (aí a mensagem antiga do código não sai)."""
        return bool(self.secao(nome))

    def guild_id(self) -> int:
        return _int(self.cfg.get("guild")) or _int(self.guild_padrao)

    def guild(self):
        g = self.bot.get_guild(self.guild_id()) if self.guild_id() else None
        return g or (self.bot.guilds[0] if self.bot.guilds and not self.guild_id() else None)

    def aplicar(self):
        self._aplicar_textos()
        self._aplicar_listas()
        valores = self.secao("campos")
        for c in self.campos:
            if c["chave"] not in valores:
                continue
            v = valores[c["chave"]]
            if c["tipo"] == "emoji":
                e = _emoji(v)
                if e:
                    self.g[c["vars"][0]] = str(e)
                    for nome in c["vars"][1:]:
                        self.g[nome] = e.id or 0
                continue
            for nome in c["vars"]:
                atual = self.g.get(nome)
                if c["tipo"] in ("imagem", "texto"):
                    self.g[nome] = str(v or "").strip()
                    continue
                ids = [_int(x) for x in (v if isinstance(v, list) else [v]) if _int(x)]
                if isinstance(atual, (set, frozenset)):
                    self.g[nome] = set(ids)
                elif isinstance(atual, (tuple, list)):
                    self.g[nome] = type(atual)(ids)
                else:
                    self.g[nome] = ids[0] if ids else 0

    def _valor_atual(self, c):
        v = self.g.get(c["vars"][0])
        if c["tipo"] in ("imagem", "texto", "emoji"):
            return str(v or "")
        if isinstance(v, (set, frozenset, tuple, list)):
            v = [str(x) for x in v if x]
            return v if c["tipo"] in ("categorias", "cargos") else (v[0] if v else "")
        v = str(v) if v else ""
        return ([v] if v else []) if c["tipo"] in ("categorias", "cargos") else v

    def _info(self) -> dict:
        b, g = self.bot, self.guild()
        info = {
            "bot": {"nome": b.user.name, "av": b.user.display_avatar.url, "id": str(b.user.id)},
            "guilds": [{"id": str(x.id), "nome": x.name} for x in b.guilds][:50],
            "tem_sorteio": self.sorteio, "sorteios": self._lista_sorteios() if self.sorteio else [],
            "guild": None, "tem_fixado": True, "avisos": list(self.avisos.values()),
            "nativos": sorted(c.name for c in b.tree.get_commands()),
            "campos": [{k: c.get(k) for k in ("chave", "rotulo", "grupo", "tipo", "ajuda")}
                       | {"valor": self._valor_atual(c)} for c in self.campos],
        }
        if g:
            tipos = {"text": "texto", "news": "texto", "voice": "voz", "category": "categoria", "forum": "forum"}
            topo = g.me.top_role if g.me else None
            info["guild"] = {
                "id": str(g.id), "nome": g.name, "icone": g.icon.url if g.icon else "", "membros": g.member_count,
                "canais": [{"id": str(c.id), "nome": c.name, "tipo": tipos[str(c.type)],
                            "cat": c.category.name if getattr(c, "category", None) else ""}
                           for cat, filhos in g.by_category() for c in ([cat] if cat else []) + filhos
                           if str(c.type) in tipos],
                "cargos": [{"id": str(r.id), "nome": r.name, "cor": str(r.color),
                            "ok": bool(topo and r < topo and not r.managed and not r.permissions.administrator)}
                           for r in reversed(g.roles) if not r.is_default()],
                "emojis": [str(e) for e in g.emojis][:250],
            }
            try:
                info["padroes"] = self.padroes_fn(g)
            except Exception as e:
                print(f"[Cantinho] Modelos do bot: {e}")
            info["comandos_bot"] = [{"nome": n, "descricao": c.description} for n, c in sorted(
                (self._nativos or {}).items())]
            info.setdefault("padroes", {}).update(login=LOGIN_PADRAO, exploracao=EXPLORACAO_PADRAO, formulario=self.form_padrao)
            if self._cat is None:
                self._cat = self._catalogo()
            tabelas = self._tabelas_info(g)
            self._giros_das_tabelas(tabelas)
            info |= {"textos": self._cat, "listas": self._listas_info(), "tabelas": tabelas,
                     "promotores": self.promotores(g)[:100], "boosters": self._boosts_info(g)}
        return info

    # ---- conversa com o site
    async def _laco(self):
        await self.bot.wait_until_ready()
        await self._atualizar_comandos()
        falhas = 0
        while not self.bot.is_closed():
            if self.transporte is None:
                return
            enviados = list(self._resultados)
            try:
                info = self._info()
                marca = hashlib.sha1(json.dumps(info, sort_keys=True).encode()).hexdigest()
                pedido = {"versao": self.versao, "marca": marca, "resultados": enviados}
                r = await self.transporte.sync(pedido)
                if r.get("precisa_info"):
                    r = await self.transporte.sync(pedido | {"info": info})
                self._resultados = self._resultados[len(enviados):]
                if falhas or self.versao == -1:
                    print("[Cantinho] Conectado ao site.")
                falhas = 0
                if "cfg" in r:
                    antes, antes_fix = self.secao("boostcargos"), self._lista_cfg("fixados")
                    self.cfg, self.versao = r["cfg"], r["versao"]
                    ARQ_CACHE.write_text(json.dumps({"cfg": self.cfg, "versao": self.versao}, ensure_ascii=False),
                                         "utf-8")
                    self.aplicar()
                    self._cat = None  # os textos originais citam cargos escolhidos no site
                    if self._aplicar_desligados() or self._descricoes_mudaram:
                        await self.bot.tree.sync()
                    await self._atualizar_comandos()
                    await self._republicar()
                    if self._lista_cfg("fixados") != antes_fix:
                        await self._sincronizar_fixados()
                    if self.secao("boostcargos") != antes:
                        await self.sincronizar_boosts()
                for a in r.get("acoes") or []:
                    self._resultados.append(await self._executar_pedido(a))
            except asyncio.CancelledError:
                raise
            except Exception as e:
                falhas += 1
                if falhas in (1, 10) or falhas % 100 == 0:
                    print(f"[Cantinho] Sem contato com o site: {erro_legivel(e)}")
                await asyncio.sleep(min(60, 3 * falhas))

    async def _executar_pedido(self, a: dict) -> dict:
        try:
            g = self.guild()
            if not g:
                raise ValueError("O bot não está no servidor escolhido.")
            if str(a.get("tipo", "")).startswith("sorteio_"):
                return {"id": a["id"], "ok": True, "link": await self._pedido_sorteio(g, a)}
            if a.get("tipo") == "extra":
                link = await self._pedido_extra(g, a)
                if link is not None:
                    return {"id": a["id"], "ok": True, "link": link}
                if not self.extra:
                    raise ValueError("Este bot não tem essa opção.")
                return {"id": a["id"], "ok": True, "link": await self.extra(g, a) or ""}
            canal = g.get_channel(_int(a.get("canal")))
            if not isinstance(canal, (discord.TextChannel, discord.VoiceChannel)):
                raise ValueError("Canal não encontrado.")
            quem = g.get_member(_int(a.get("por"))) or g.me
            ctx = contexto(g, quem)
            if a.get("tipo") == "testar":  # valores de exemplo para as mensagens de comando
                ctx = {"pedido": "10 giros", "cliente": quem.mention, "feito_por": quem.mention,
                       "tickets": "1", "fidelidade": "⏳ `1/3` tickets este mês", "mes": time.strftime("%Y-%m"),
                       "farm": quem.mention, "tempo": "26 horas", "ticket": "**#0007**",
                       "horas": str(self.secao("alertas").get("horas") or 24)} | ctx
            m = await canal.send(**montar(a["msg"], ctx),
                                 allowed_mentions=mencoes(a["msg"], everyone=a.get("tipo") == "enviar"))
            return {"id": a["id"], "ok": True, "link": m.jump_url}
        except Exception as e:
            return {"id": a["id"], "ok": False, "erro": erro_legivel(e)}

    async def salvar_transcript(self, canal, cliente_id, fechado_por, conteudo: bytes):
        """Guarda o transcript no cantinho deste bot e devolve o link (ou None)."""
        if self.transporte is None:
            return None
        nome_cli = ""
        if cliente_id:
            m = canal.guild.get_member(cliente_id)
            nome_cli = m.display_name if m else ""
        try:
            r = await self.transporte.transcript(
                {"canal": canal.name, "cliente": str(cliente_id or ""), "cliente_nome": nome_cli,
                 "por": fechado_por.display_name}, conteudo)
            return r.get("link")
        except Exception as e:
            print(f"[Cantinho] Não consegui guardar o transcript no site: {erro_legivel(e)}")
            return None

    # ---- ficha de login
    def ficha_login(self) -> dict:
        salvo = self.secao("login")
        return salvo if salvo.get("perguntas") else LOGIN_PADRAO

    def campos_login(self, modal, antes: dict | None = None) -> tuple[list[dict], list]:
        """Põe as perguntas da ficha de login no formulário: de escrever ou de escolher. antes: respostas para corrigir."""
        perguntas = self.ficha_login()["perguntas"][:5]
        numeradas = [p | {"pergunta": f"{n:02d} • {p['pergunta']}"[:45]} for n, p in enumerate(perguntas, 1)]
        return perguntas, campos_formulario(modal, numeradas, 200, 600, [(antes or {}).get(p["pergunta"], "") for p in perguntas])

    # ---- textos do bot
    def _aplicar_textos(self):
        _TEXTOS.clear()
        salvos = self.secao("textos")
        validos = {t["k"]: t for t in self.textos}
        _TEXTOS.update({k: v for k, v in salvos.items() if k in validos and isinstance(v, str)})
        # rótulos que o discord.py lê quando a classe é criada, por isso são trocados nela mesma
        for k, t in validos.items():
            if not t.get("alvo"):
                continue
            classe, membro, atributo = t["alvo"]
            dono = self.g.get(classe)
            if dono is None:
                continue
            m = getattr(dono, membro, None) if membro else dono
            guarda = getattr(m, "__discord_ui_model_kwargs__", None)
            valor = _TEXTOS.get(k)
            if k not in self._originais:
                if valor is None:
                    continue
                self._originais[k] = guarda[atributo] if guarda is not None else getattr(m, atributo)
            valor = self._originais[k] if valor is None else valor
            if guarda is not None:
                guarda[atributo] = valor
            else:
                setattr(m, atributo, valor or None)
        self._descricoes_mudaram = False
        for c in self.bot.tree.get_commands():
            if not isinstance(c, app_commands.Command):
                continue
            self._desc_original.setdefault(c.name, c.description)
            nova = (salvos.get(f"cmd:comando:{c.name}") or self._desc_original[c.name])[:100]
            if c.description != nova:
                c.description = nova
                self._descricoes_mudaram = True

    def _catalogo(self) -> list[dict]:
        """Textos originais para o site mostrar, com as constantes do bot já preenchidas."""
        lista = []
        for t in self.textos:
            try:
                original = eval(t["x"], self.g)  # expressão gerada junto com o código do bot, não vem do site
            except Exception as e:
                print(f"[Cantinho] Texto {t['k']}: {erro_legivel(e)}")
                continue
            if t["p"] == "cor":
                original = f"#{int(original):06x}"
            if isinstance(original, str):
                lista.append({k: t[k] for k in ("k", "g", "p", "e", "v", "painel") if k in t}
                             | {"t": original, "m": _LIMITES.get(t["p"], 2000)})
        for c in self.bot.tree.get_commands():
            if isinstance(c, app_commands.Command):
                lista.append({"k": f"cmd:comando:{c.name}", "g": f"/{c.name}", "p": "comando", "e": 0, "v": [],
                              "t": self._desc_original.get(c.name, c.description), "m": 100})
        return lista

    # ---- preços e outras listas
    def _aplicar_listas(self):
        salvos = self.secao("listas")
        for l in self.listas:
            ch, tipo = l["chave"], l["tipo"]
            if ch not in self._listas_orig:
                alvo = l["alvo"] if "alvo" in l else self.g[l["var"]]
                self._listas_orig[ch] = alvo.copy() if isinstance(alvo, (dict, list)) else alvo
            v = salvos.get(ch)
            orig = self._listas_orig[ch]
            if tipo == "precos":
                l["alvo"].clear()
                l["alvo"].update({int(a): float(b) for a, b in v} if v else orig)
            elif tipo == "regioes":
                l["alvo"][:] = [(str(a), float(b), n or None) for a, b, n in v] if v else orig
            elif tipo == "numeros":
                self.g[l["var"]] = tuple(int(x) for x in v) if v else orig
            else:
                self.g[l["var"]] = v if v else orig

    def _giros_das_tabelas(self, tabelas: list[dict]):
        """O /giros calcula com os valores escritos na categoria Giros das tabelas."""
        pacotes = self.g.get("PACOTES_GIROS")
        if not pacotes:
            return
        salvas = {t["id"]: t for t in self._lista_cfg("tabelas")}
        um_so = lambda texto: next(iter(m), "") if len(m := {x for x in pacotes if x in _slug(texto)}) == 1 else ""
        vistos = set()
        for t in [salvas.get(x["id"], x) for x in tabelas if x["id"] in salvas or x.get("direto")]:
            for i in t["itens"]:
                if "giro" not in _slug(i["rotulo"]) and i["id"] != "giros":
                    continue
                corpo = json.dumps(i.get("msg") or {}, ensure_ascii=False)
                metodo = t["id"] if t["id"] in pacotes else (um_so(i["rotulo"]) or um_so(
                    json.dumps(t.get("inicio") or {}, ensure_ascii=False)) or um_so(corpo))
                grupos = ler_giros(corpo)
                if metodo in vistos or metodo not in pacotes or not grupos:
                    continue
                vistos.add(metodo)
                for faixa, valores in zip(("abaixo", "acima"), grupos if len(grupos) == 2 else grupos * 2):
                    if faixa in pacotes[metodo]:
                        pacotes[metodo][faixa].clear()
                        pacotes[metodo][faixa].update(valores)

    def _listas_info(self) -> list[dict]:
        saida = []
        for l in self.listas:
            o = self._listas_orig.get(l["chave"])
            if isinstance(o, dict):
                o = [[a, b] for a, b in o.items()]
            elif isinstance(o, (list, tuple)):
                o = [list(x) if isinstance(x, tuple) else x for x in o]
            saida.append({k: l[k] for k in ("chave", "rotulo", "tipo", "min") if k in l} | {"v": o})
        return saida

    # ---- formulário e canal do ticket
    def formulario(self) -> dict:
        salvo = self.secao("formulario")
        return self.form_padrao | {k: v for k, v in salvo.items() if v}

    def campos_formulario(self, modal, perguntas: list[dict]) -> list:
        return campos_formulario(modal, perguntas, 100, 400)

    def opcoes(self, qual: str) -> list[discord.SelectOption]:
        return [discord.SelectOption(label=o["nome"][:100], description=(o.get("descricao") or "")[:100] or None,
                                     emoji=_emoji(o.get("emoji"))) for o in self.formulario()[qual][:25]]

    def linhas_ticket(self, form: dict, valores: list[str]) -> list[str]:
        linha = form.get("linha") or self.form_padrao["linha"]
        return [preencher(linha, {"n": f"{n:02d}", "pergunta": p["nome"], "resposta": v or "não informado"})
                for n, (p, v) in enumerate(zip(form["perguntas"], valores), 1)]

    def conferir_ticket(self, embed: discord.Embed, form: dict, valores: list[str]):
        """Se o texto da abertura foi editado e ficou sem alguma resposta, ela entra como campo."""
        texto = embed.description or ""
        for p, v in zip(form["perguntas"], valores):
            if v and v not in texto:
                embed.add_field(name=p["nome"][:256], value=v[:1024], inline=False)

    def nome_ticket(self, qual: str, user, **v) -> str:
        form = self.formulario()
        base = _int(form.get("numero")) or 1
        with _db() as c:
            c.execute("CREATE TABLE IF NOT EXISTS contador (id INTEGER PRIMARY KEY, base INTEGER, n INTEGER)")
            l = c.execute("SELECT base, n FROM contador WHERE id = 1").fetchone()
            # mudou o número inicial no site: recomeça dele
            numero = l[1] + 1 if l and l[0] == base else base
            c.execute("INSERT OR REPLACE INTO contador VALUES (1, ?, ?)", (base, numero))
        sem_acento = lambda t: unicodedata.normalize("NFKD", str(t)).encode("ascii", "ignore").decode()
        limpo = lambda t: re.sub(r"[^a-z0-9]+", "-", sem_acento(t).lower()).strip("-")
        ctx = {"numero": str(numero), "user": user.name} | {k: limpo(x) or "pedido" for k, x in v.items()}
        nome = preencher(form.get(qual) or self.form_padrao[qual], ctx)
        nome = re.sub(r"-{2,}", "-", re.sub(r"[\s#]+", "-", nome)).strip("-")[:100]
        return nome or f"ticket-{numero}"

    def eh_ticket(self, canal) -> bool:
        return ("Ticket de " in (getattr(canal, "topic", None) or "")
                or canal.name.startswith(("ticket-", "🪻・", "🍒・", "🦋・", "✅-")))

    def mensagem(self, msg: dict, extra: dict, guild, membro, arquivo: str = "") -> dict:
        """Mensagem editável no site usada por um comando. arquivo = nome da imagem anexada, que vai dentro dela."""
        msg = json.loads(json.dumps(msg))
        ctx = contexto(guild, membro) | extra
        if arquivo:
            link = f"attachment://{arquivo}"
            if msg.get("modo") == "container":
                msg.setdefault("container", {}).setdefault("blocos", []).append({"t": "imagens", "urls": [link]})
            else:
                msg.setdefault("embed", {})["imagem"] = link
        return montar(msg, ctx) | {"allowed_mentions": mencoes(msg)}

    def embeds(self, lista: list, ctx: dict) -> list:
        """Monta vários embeds do site e pula os que ficaram vazios."""
        prontos = []
        for e in lista:
            try:
                prontos.append(_montar_embed({"embed": e}, ctx)["embed"])
            except ValueError:
                pass
        return prontos

    # ---- mensagens automáticas
    async def _mandar(self, secao: str, guild, membro):
        s = self.secao(secao)
        canal = guild.get_channel(_int(s.get("canal")))
        if not s.get("ativo") or not canal:
            return
        try:
            await canal.send(**montar(s.get("msg") or {}, contexto(guild, membro)),
                             allowed_mentions=mencoes(s.get("msg") or {}))
        except Exception as e:
            print(f"[Cantinho] Mensagem de {secao}: {erro_legivel(e)}")

    def _daqui(self, guild) -> bool:
        g = self.guild()
        return bool(guild and g and guild.id == g.id)

    async def _ao_entrar(self, m: discord.Member):
        if not self._daqui(m.guild):
            return
        if m.bot or not m.pending:
            await self._cargo_automatico(m)
        if not m.bot:
            await self._mandar("entrada", m.guild, m)

    async def _ao_sair(self, m: discord.Member):
        if self._daqui(m.guild) and not m.bot:
            await self._mandar("saida", m.guild, m)

    async def _cargo_automatico(self, m: discord.Member):
        mod = self.secao("moderacao")
        ids = mod.get("cargos_bot" if m.bot else "cargos_membro") or []
        cargos = [r for r in (m.guild.get_role(_int(i)) for i in ids) if r and r not in m.roles]
        if not cargos:
            return
        try:
            await m.add_roles(*cargos, reason="Cantinho: cargo automático")
            self.avisos.pop("autocargo", None)
        except discord.HTTPException as e:
            self.avisos["autocargo"] = ("Não consegui dar o cargo automático. Coloque o cargo do bot acima dele "
                                        "e confira a permissão Gerenciar Cargos.")
            print(f"[Cantinho] Cargo automático: {erro_legivel(e)}")

    async def _ao_mudar_membro(self, antes: discord.Member, depois: discord.Member):
        if not self._daqui(depois.guild):
            return
        if antes.pending and not depois.pending:
            await self._cargo_automatico(depois)  # aceitou as regras do servidor
        if antes.premium_since is None and depois.premium_since is not None:
            await self._boost(depois)
            await asyncio.sleep(3)  # a mensagem de boost do servidor chega junto e já conta
            if not self.boosts_de(depois.guild, depois.id):
                await self.definir_boosts(depois, 1)
        elif antes.premium_since and depois.premium_since is None:
            await self.definir_boosts(depois, 0)
        if antes.nick != depois.nick:
            await self._nome(depois, "Trocou o apelido", antes.nick, depois.nick)
        if antes.guild_avatar != depois.guild_avatar:
            await self._foto(depois, antes.guild_avatar or depois.avatar, depois.guild_avatar or depois.avatar)

    async def _boost(self, m: discord.Member):
        agora = time.time()
        if agora - self._boost_visto.get(m.id, 0) < 60:
            return  # o Discord avisa duas vezes do mesmo boost
        self._boost_visto[m.id] = agora
        await self._mandar("boost", m.guild, m)

    async def _ao_mudar_usuario(self, antes: discord.User, depois: discord.User):
        g = self.guild()
        m = g.get_member(depois.id) if g else None
        if m and antes.avatar != depois.avatar:
            await self._foto(m, antes.avatar, depois.avatar)
        if m and antes.global_name != depois.global_name:
            await self._nome(m, "Trocou o nome de exibição", antes.global_name or antes.name, depois.global_name or depois.name)

    # ---- logs: foto, apelido, mensagens apagadas e editadas
    def _registra(self, o_que: str) -> bool:
        mod = self.secao("moderacao")
        # configuração salva antes de existirem os logs novos: começa com tudo ligado
        return bool(mod.get(o_que, True)) if "apagadas" in mod else True

    def _canal_log(self, guild):
        c = guild.get_channel(_int(self.secao("moderacao").get("canal_foto")) or _int(self.g.get("ID_CANAL_LOGS")))
        return c if isinstance(c, discord.TextChannel) else None

    def _embed_log(self, titulo: str, quem=None) -> discord.Embed:
        e = discord.Embed(title=titulo, color=_cor(self.g.get("COR_CANTINHO")), timestamp=discord.utils.utcnow())
        if quem:
            e.set_footer(text=f"ID {quem.id}", icon_url=quem.display_avatar.url)
        return e

    async def _logar(self, guild, embeds, arquivos=()):
        canal = self._canal_log(guild)
        if not canal:
            return
        try:
            await canal.send(embeds=embeds, files=list(arquivos), allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException as e:
            print(f"[Cantinho] Logs: {erro_legivel(e)}")

    async def _foto(self, m: discord.Member, velha, nova):
        if m.bot or not self._registra("foto") or not self._canal_log(m.guild):
            return
        arquivos, linhas = [], []
        for nome, foto in (("antes", velha), ("depois", nova)):
            if foto is None:
                linhas.append(f"**{nome.capitalize()}:** sem foto")
                continue
            try:
                # baixa a imagem porque o link da foto antiga para de funcionar
                ext = "gif" if foto.is_animated() else "png"
                dados = await foto.replace(size=512, format=ext).read()
                arquivos.append(discord.File(io.BytesIO(dados), f"{nome}.{ext}"))
                linhas.append(f"**{nome.capitalize()}:** {'à esquerda' if nome == 'antes' else 'à direita'}")
            except (discord.HTTPException, ValueError):
                linhas.append(f"**{nome.capitalize()}:** não consegui baixar a foto")
        e = self._embed_log("Trocou de foto", m)
        e.url = "https://discord.com"  # dois embeds com o mesmo link viram uma galeria lado a lado
        e.description = f"{m.mention}\n" + "\n".join(linhas)
        embeds = [e]
        for k, a in enumerate(arquivos):
            if k:
                embeds.append(discord.Embed(url=e.url, color=e.color))
            embeds[k].set_image(url=f"attachment://{a.filename}")
        await self._logar(m.guild, embeds, arquivos)

    async def _nome(self, m: discord.Member, titulo: str, antes, depois):
        if m.bot or not self._registra("apelido"):
            return
        e = self._embed_log(titulo, m)
        e.description = m.mention
        limpo = lambda t: discord.utils.escape_markdown(t)[:1000] if t else "*sem apelido*"
        e.add_field(name="Antes", value=limpo(antes)).add_field(name="Depois", value=limpo(depois))
        await self._logar(m.guild, [e])

    def _canal_fora(self, canal) -> bool:
        """Tickets nunca entram nos logs, porque é lá que fica a ficha de login do cliente."""
        base = getattr(canal, "parent", None) or canal
        cat = getattr(base, "category_id", None)
        tickets = {_int(self.g.get("ID_CATEGORIA_TICKETS")), _int(self.g.get("ID_CATEGORIA_FINALIZADOS")),
                   *(self.g.get("CATEGORIAS_TICKET_DEMANDA") or ())}
        log = self._canal_log(canal.guild)
        ignorar = self.secao("moderacao").get("ignorar") or []
        return (bool(cat and cat in tickets) or "Ticket de " in (getattr(base, "topic", None) or "")
                or base.name.startswith(("ticket-", "🪻・", "🍒・", "🦋・", "✅-"))
                or bool(log and base.id == log.id) or str(base.id) in ignorar or str(cat) in ignorar)

    def _lugar(self, p, o_que):
        """Canal do evento, ou None se não é para registrar."""
        g = self.guild()
        if not g or p.guild_id != g.id or not self._registra(o_que) or not self._canal_log(g):
            return None
        canal = g.get_channel_or_thread(p.channel_id)
        return canal if canal and not self._canal_fora(canal) else None

    @staticmethod
    def _texto_log(m) -> str:
        partes = [m.content] if m.content else []
        partes += [f"📎 {a.filename}" for a in m.attachments] + [f"Figurinha: {s.name}" for s in m.stickers]
        return "\n".join(partes)[:1800] or "*sem texto*"

    async def _ao_editar(self, p: discord.RawMessageUpdateEvent):
        canal, novo, velho = self._lugar(p, "editadas"), p.message, p.cached_message
        if not canal or novo.author.bot or novo.webhook_id:
            return
        if velho:
            if velho.content == novo.content:
                return  # o Discord também avisa quando só carrega a prévia de um link
        elif not novo.edited_at or (discord.utils.utcnow() - novo.edited_at).total_seconds() > 30:
            return
        e = self._embed_log("Mensagem editada", novo.author)
        antes = self._texto_log(velho) if velho else "*mensagem antiga, o bot não viu o texto de antes*"
        e.description = (f"{novo.author.mention} em {canal.mention} · [ver mensagem]({novo.jump_url})\n\n"
                         f"**Antes**\n{antes}\n\n**Depois**\n{self._texto_log(novo)}")
        await self._logar(canal.guild, [e])

    async def _ao_apagar(self, p: discord.RawMessageDeleteEvent):
        canal, m = self._lugar(p, "apagadas"), p.cached_message
        if not canal or (m and (m.author.bot or m.webhook_id)):
            return
        if not m:
            e = self._embed_log("Mensagem apagada")
            e.description = f"Em {canal.mention}\n*Mensagem antiga, o bot não viu o texto.*"
            await self._logar(canal.guild, [e])
            return
        e = self._embed_log("Mensagem apagada", m.author)
        e.description = (f"{m.author.mention} em {canal.mention} · enviada {discord.utils.format_dt(m.created_at, 'R')}"
                         f"{await self._quem_apagou(canal, m)}\n\n{self._texto_log(m)}")
        arquivos = []
        for a in m.attachments:
            if (a.content_type or "").startswith("image/") and a.size < 5_000_000 and not arquivos:
                try:  # logo depois de apagar a imagem ainda costuma existir
                    arquivos.append(await a.to_file(filename="apagada." + a.filename.rsplit(".", 1)[-1][:5], use_cached=True))
                    e.set_image(url=f"attachment://{arquivos[0].filename}")
                except (discord.HTTPException, ValueError):
                    pass
        await self._logar(canal.guild, [e], arquivos)

    async def _quem_apagou(self, canal, m) -> str:
        """O Discord só conta quem apagou quando foi outra pessoa, e nem sempre."""
        try:
            async for x in canal.guild.audit_logs(limit=5, action=discord.AuditLogAction.message_delete):
                recente = (discord.utils.utcnow() - x.created_at).total_seconds() < 10
                if recente and x.target and x.target.id == m.author.id and x.extra.channel.id == canal.id:
                    return f"\nApagada por {x.user.mention}"
        except discord.HTTPException:
            pass
        return ""

    async def _ao_apagar_varias(self, p: discord.RawBulkMessageDeleteEvent):
        canal = self._lugar(p, "apagadas")
        if not canal:
            return
        e = self._embed_log("Várias mensagens apagadas")
        e.description = f"**{len(p.message_ids)}** mensagens em {canal.mention}"
        linhas = [f"[{m.created_at:%d/%m/%Y %H:%M} UTC] {m.author}: {self._texto_log(m)}"
                  for m in sorted(p.cached_messages, key=lambda m: m.id)]
        arq = [discord.File(io.BytesIO("\n".join(linhas).encode()), "apagadas.txt")] if linhas else []
        await self._logar(canal.guild, [e], arq)

    # ---- comandos personalizados
    def _modelo(self, mid):
        return next((x for x in self.cfg.get("modelos") or [] if x.get("id") == mid), None)

    def _eh_equipe(self, m) -> bool:
        if not isinstance(m, discord.Member):
            return False
        ids = set(self.g.get("IDS_CARGOS_EQUIPE") or ())
        return (m.id in (self.g.get("IDS_USUARIOS_TOTAL") or ()) or m.guild_permissions.administrator
                or any(r.id in ids for r in m.roles))

    def _pode(self, c: dict, m) -> bool:
        quem = c.get("quem") or "equipe"
        if quem == "todos" or self._eh_equipe(m):
            return True
        return quem == "cargos" and any(str(r.id) in (c.get("cargos") or []) for r in m.roles)

    @staticmethod
    def _usa_alvo(c) -> bool:
        return any(a.get("em") == "alvo" for a in c.get("acoes") or []) or "{alvo" in json.dumps(c)

    def _aplicar_desligados(self) -> bool:
        """Tira do servidor os comandos do bot que foram desligados no site e devolve os religados."""
        tree, mudou = self.bot.tree, False
        ativos = {c.name: c for c in tree.get_commands() if isinstance(c, (app_commands.Command, app_commands.Group))}
        self._nativos |= ativos
        fora = set(self.cfg.get("cmds_off") or [])
        for nome, cmd in self._nativos.items():
            if nome in fora and nome in ativos:
                tree.remove_command(nome)
                mudou = True
            elif nome not in fora and nome not in ativos:
                tree.add_command(cmd)
                mudou = True
        return mudou

    async def _atualizar_comandos(self):
        g = self.guild()
        cmds = [c for c in self.cfg.get("comandos") or [] if c.get("tipo", "barra") == "barra" and c.get("ativo", True)]
        assin = json.dumps([g.id if g else 0, [[c["nome"], c.get("descricao"), self._usa_alvo(c)] for c in cmds]])
        if assin == self._assin_cmds:
            return
        tree, mexer = self.bot.tree, set()
        for gid, nomes in self._meus.items():
            for n in nomes:
                tree.remove_command(n, guild=discord.Object(gid))
            mexer.add(gid)
        self._meus = {}
        if g:
            mexer.add(g.id)
            nativos = {c.name for c in tree.get_commands()}
            for c in cmds:
                if c["nome"] in nativos:
                    continue
                tree.add_command(self._comando(c), guild=g, override=True)
                self._meus.setdefault(g.id, []).append(c["nome"])
        try:
            for gid in mexer:
                await tree.sync(guild=discord.Object(gid))
            self._assin_cmds = assin
            self.avisos.pop("comandos", None)
        except discord.HTTPException as e:
            self.avisos["comandos"] = f"Não consegui registrar os comandos com barra: {erro_legivel(e)}"
            print(f"[Cantinho] {self.avisos['comandos']}")

    def _comando(self, c: dict) -> app_commands.Command:
        cid = c["id"]
        if self._usa_alvo(c):
            async def rodar(interaction: discord.Interaction, membro: discord.Member):
                await self._por_barra(interaction, cid, membro)
            app_commands.describe(membro="Membro que recebe a ação")(rodar)
        else:
            async def rodar(interaction: discord.Interaction):
                await self._por_barra(interaction, cid, None)
        return app_commands.Command(name=c["nome"], description=(c.get("descricao") or "Comando do servidor")[:100],
                                    callback=rodar, extras={"cantinho": True})

    async def _por_barra(self, it: discord.Interaction, cid: str, alvo):
        c = next((x for x in self.cfg.get("comandos") or [] if x.get("id") == cid), None)
        if not c or not c.get("ativo", True) or not it.guild:
            await it.response.send_message("❌ Este comando não existe mais.", ephemeral=True)
            return
        if not self._pode(c, it.user):
            await it.response.send_message("❌ Você não pode usar este comando.", ephemeral=True)
            return
        publico = any(a.get("tipo") == "mensagem" and a.get("onde", "aqui") == "aqui" for a in c.get("acoes") or [])
        await it.response.defer(ephemeral=not publico)

        async def responder(kw, privado):
            await it.followup.send(**kw, ephemeral=privado)

        falou, erros = await self._rodar(c, it.guild, it.user, alvo, responder)
        if erros:
            await it.followup.send("⚠️ " + "\n⚠️ ".join(erros)[:1900], ephemeral=True)
        elif not falou:
            await it.followup.send("✅ Pronto!", ephemeral=True)

    async def _rodar(self, c, guild, autor, alvo, responder):
        """Executa as ações do comando. Devolve (respondeu?, erros)."""
        ctx = contexto(guild, autor, alvo)
        falou, erros = False, []
        # a resposta pública vem primeiro por causa do jeito que o Discord trata respostas
        acoes = sorted(c.get("acoes") or [], key=lambda a: a.get("onde", "aqui") != "aqui" or a.get("tipo") != "mensagem")
        for a in acoes:
            try:
                pessoa = alvo if a.get("em") == "alvo" else autor
                if a.get("tipo") in ("cargo_dar", "cargo_tirar"):
                    await self._mexer_cargo(guild, pessoa, a.get("cargo"), a["tipo"] == "cargo_dar")
                    continue
                msg = a.get("msg") or {}
                if a.get("modelo"):
                    modelo = self._modelo(a["modelo"])
                    if not modelo:
                        raise ValueError("O modelo deste comando foi apagado.")
                    msg = modelo["msg"]
                kw = montar(msg, ctx) | {"allowed_mentions": mencoes(msg)}
                onde = a.get("onde", "aqui")
                if onde in ("aqui", "privado"):
                    await responder(kw, onde == "privado")
                    falou = True
                elif onde == "pv":
                    await pessoa.send(**kw)
                else:
                    canal = guild.get_channel(_int(a.get("canal")))
                    if not canal:
                        raise ValueError("O canal deste comando não existe mais.")
                    await canal.send(**kw)
            except Exception as e:
                erros.append(erro_legivel(e))
        return falou, erros

    @staticmethod
    async def _mexer_cargo(guild, pessoa, cargo_id, dar=None):
        cargo = guild.get_role(_int(cargo_id))
        if not cargo or not isinstance(pessoa, discord.Member):
            raise ValueError("Cargo ou membro não encontrado.")
        if cargo.permissions.administrator:
            raise ValueError("Por segurança, o bot não entrega cargo de administrador.")
        tem = cargo in pessoa.roles
        dar = (not tem) if dar is None else dar
        if dar and not tem:
            await pessoa.add_roles(cargo, reason="Cantinho")
        elif tem and not dar:
            await pessoa.remove_roles(cargo, reason="Cantinho")
        return cargo, dar

    async def _ao_mensagem(self, msg: discord.Message):
        if not self._daqui(msg.guild):
            return
        if msg.type.name.startswith("premium_guild") and isinstance(msg.author, discord.Member):
            await self._boost(msg.author)
            await self._contou_boost(msg)
            return
        if msg.author.bot:
            return
        if self.sorteio:
            self._contar_mensagem(msg.author.id)
        if not msg.content.startswith("!"):
            return
        nome = msg.content[1:].split(maxsplit=1)[0].lower() if len(msg.content) > 1 else ""
        c = next((x for x in self.cfg.get("comandos") or []
                  if x.get("tipo") == "texto" and x["nome"] == nome and x.get("ativo", True)), None)
        if not c or not self._pode(c, msg.author):
            return
        alvo = next((m for m in msg.mentions if isinstance(m, discord.Member)), None)
        if self._usa_alvo(c) and not alvo:
            await msg.reply(f"Marque a pessoa. Exemplo: `!{nome} @membro`", mention_author=False)
            return

        async def responder(kw, privado):
            # mensagem comum não tem resposta "só para quem usou", então vai no PV
            await (msg.author if privado else msg.channel).send(**kw)

        _, erros = await self._rodar(c, msg.guild, msg.author, alvo, responder)
        if erros:
            await msg.channel.send("⚠️ " + "\n⚠️ ".join(erros)[:1900], delete_after=15)

    # ---- cliques nos botões dos modelos
    async def _ao_clicar(self, it: discord.Interaction):
        cid = (it.data or {}).get("custom_id", "") if it.type == discord.InteractionType.component else ""
        if cid.startswith("cantsorteio:"):
            await self._participar(it, cid.split(":", 1)[1])
            return
        if cid.startswith("canttab:"):
            await self._clique_tabela(it, cid)
            return
        if cid.startswith("cantpainel:"):
            await self._clique_painel(it, cid.split(":", 1)[1])
            return
        if not cid.startswith("cantinho:"):
            return
        with _db() as con:
            linha = con.execute("SELECT dados FROM botoes WHERE id = ?", (cid[9:],)).fetchone()
        if not linha or not it.guild:
            await it.response.send_message("❌ Este botão não funciona mais.", ephemeral=True)
            return
        b = json.loads(linha[0])
        acao = b.get("acao")
        try:
            if acao == "ticket" and self.abrir_ticket:
                await self.abrir_ticket(it)
                return
            if acao == "suporte" and self.abrir_suporte:
                await self.abrir_suporte(it)
                return
            await it.response.defer(ephemeral=True, thinking=True)
            ctx = contexto(it.guild, it.user)
            if acao == "cargo":
                cargo, deu = await self._mexer_cargo(it.guild, it.user, b.get("cargo"))
                texto = preencher(b.get("resposta"), ctx) if deu and b.get("resposta") else (
                    f"{'✅ Você recebeu' if deu else '➖ Você tirou'} o cargo {cargo.mention}.")
                await it.followup.send(texto[:2000], ephemeral=True, allowed_mentions=discord.AllowedMentions.none())
                return
            modelo = self._modelo(b.get("modelo")) if b.get("modelo") else None
            msg = modelo["msg"] if modelo else {"modo": "texto", "conteudo": b.get("resposta") or "✿"}
            await it.followup.send(**montar(msg, ctx), ephemeral=True,
                                   allowed_mentions=discord.AllowedMentions.none())
        except Exception as e:
            texto = "❌ " + erro_legivel(e)
            if it.response.is_done():
                await it.followup.send(texto, ephemeral=True)
            else:
                await it.response.send_message(texto, ephemeral=True)

    # ---- sorteios montados no site
    @staticmethod
    def _ler_sorteio(sid):
        with _db() as c:
            l = c.execute("SELECT dados, msg_id, termina, status, ganhadores, "
                          "(SELECT COUNT(*) FROM sorteio_gente WHERE sid = s.id) FROM sorteios s WHERE id = ?",
                          (sid,)).fetchone()
        return None if not l else {**json.loads(l[0]), "id": sid, "msg_id": l[1], "termina": l[2], "status": l[3],
                                   "ganhadores": json.loads(l[4]), "n": l[5]}

    def _lista_sorteios(self):
        with _db() as c:
            ids = [x[0] for x in c.execute("SELECT id FROM sorteios ORDER BY rowid DESC LIMIT 20")]
        return [{k: s.get(k) for k in ("id", "premio", "canal", "termina", "status", "n", "vencedores", "link", "extras", "somar")}
                for s in map(self._ler_sorteio, ids)]

    def _ctx_sorteio(self, g, s):
        c = contexto(g, g.get_member(_int(s.get("por"))) or g.me)
        return c | {"premio": s["premio"], "vencedores": str(s["vencedores"]), "termina": f"<t:{s['termina']}:R>",
                    "data": f"<t:{s['termina']}:f>", "extras": self._txt_extras(s), "participantes": str(s["n"]), "host": c["user"],
                    "ganhadores": ", ".join(f"<@{u}>" for u in s["ganhadores"]) or "ninguém"}

    @staticmethod
    def _txt_extras(s) -> str:
        """O que aparece no lugar de {extras}: um cargo por linha."""
        return "\n".join(f"<@&{x['cargo']}> +{x['n']} {'entrada' if x['n'] == 1 else 'entradas'}" for x in s.get("extras") or [])

    @staticmethod
    def _entradas(s, m) -> int:
        """Quantas vezes a pessoa conta no sorteio: 1 + as extras dos cargos que ela tem na hora."""
        ids = {str(r.id) for r in m.roles}
        tem = [_int(x["n"]) for x in s.get("extras") or [] if str(x["cargo"]) in ids]
        return 1 + (sum(tem) if s.get("somar", True) else max(tem, default=0))

    def _render_sorteio(self, g, s) -> dict:
        kw = montar(s["msg"], self._ctx_sorteio(g, s))
        fim = s["status"] != "ativo"
        botao = ui.Button(label=f"{'Encerrado' if fim else s.get('botao') or 'Participar'} ({s['n']})"[:80],
                          emoji=_emoji(s.get("emoji") or "🎉"), custom_id=f"cantsorteio:{s['id']}", disabled=fim,
                          style=ESTILOS.get(s.get("estilo"), discord.ButtonStyle.secondary))
        v = kw.get("view")
        if isinstance(v, ui.LayoutView):
            caixa = next((x for x in v.children if isinstance(x, ui.Container)), None)
            (caixa if caixa and s.get("lugar") != "fora" else v).add_item(ui.ActionRow(botao))
        else:
            kw["view"] = (v or ui.View(timeout=None)).add_item(botao)
        return kw

    async def _pedido_sorteio(self, g, a) -> str:
        if a["tipo"] == "sorteio_criar":
            s = a["sorteio"]
            canal = g.get_channel(_int(s.get("canal")))
            if not isinstance(canal, discord.TextChannel):
                raise ValueError("Canal não encontrado.")
            termina = int(time.time()) + int(s["segundos"])
            s = {**s, "id": a["id"], "por": a.get("por"), "termina": termina, "status": "ativo", "ganhadores": [], "n": 0}
            m = await canal.send(**self._render_sorteio(g, s), allowed_mentions=mencoes(s["msg"], everyone=True))
            s["link"] = m.jump_url
            with _db() as c:
                c.execute("INSERT INTO sorteios (id, dados, msg_id, termina, status) VALUES (?, ?, ?, ?, 'ativo')",
                          (s["id"], json.dumps(s, ensure_ascii=False), m.id, termina))
            return m.jump_url
        s = self._ler_sorteio(a.get("sid"))
        if not s:
            raise ValueError("Sorteio não encontrado.")
        if a["tipo"] == "sorteio_extras" and s["status"] == "ativo":
            with _db() as c:
                dados = json.loads(c.execute("SELECT dados FROM sorteios WHERE id = ?", (s["id"],)).fetchone()[0])
                dados |= {"extras": a.get("extras") or [], "somar": bool(a.get("somar"))}
                c.execute("UPDATE sorteios SET dados = ? WHERE id = ?", (json.dumps(dados, ensure_ascii=False), s["id"]))
            await self._editar_sorteio(g, s["id"])
        elif a["tipo"] == "sorteio_encerrar" and s["status"] == "ativo":
            await self._encerrar(g, s)
        elif a["tipo"] == "sorteio_cancelar" and s["status"] == "ativo":
            self._marcar(s["id"], "cancelado", [])
            await self._editar_sorteio(g, s["id"])
        elif a["tipo"] == "sorteio_resortear" and s["status"] == "encerrado":
            novos = self._sortear(g, s, 1, fora=s["ganhadores"])
            if not novos:
                raise ValueError("Não sobrou ninguém para sortear.")
            self._marcar(s["id"], "encerrado", s["ganhadores"] + novos)
            await self._anunciar(g, {**s, "ganhadores": novos})
        else:
            raise ValueError("Esse sorteio já acabou." if s["status"] != "ativo" else "Encerre o sorteio primeiro.")
        return s.get("link", "")

    @staticmethod
    def _marcar(sid, status, ganhadores):
        with _db() as c:
            c.execute("UPDATE sorteios SET status = ?, ganhadores = ? WHERE id = ?", (status, json.dumps(ganhadores), sid))

    def _falta(self, s, m) -> str:
        """Devolve o que falta para a pessoa poder participar ('' = pode)."""
        ids = {str(r.id) for r in m.roles}
        if s.get("exige_cargo") and str(s["exige_cargo"]) not in ids:
            return f"Você precisa do cargo <@&{s['exige_cargo']}>."
        if s.get("bloqueia_cargo") and str(s["bloqueia_cargo"]) in ids:
            return f"Quem tem o cargo <@&{s['bloqueia_cargo']}> não pode participar."
        if s.get("exige_tag"):
            tag = getattr(m, "primary_guild", None)
            if not tag or tag.id != m.guild.id or not tag.identity_enabled:
                return "Você precisa usar a tag deste servidor no seu perfil."
        minimo = _int(s.get("min_msgs"))
        if minimo:
            with _db() as c:
                l = c.execute("SELECT n FROM sorteio_msgs WHERE sid = ? AND uid = ?", (s["id"], m.id)).fetchone()
            n = l[0] if l else 0
            if n < minimo:
                return f"Você precisa de {minimo} mensagens desde o começo do sorteio. Agora você tem {n}."
        return ""

    def _contar_mensagem(self, uid):
        with _db() as c:
            for sid, dados in c.execute("SELECT id, dados FROM sorteios WHERE status = 'ativo'").fetchall():
                if _int(json.loads(dados).get("min_msgs")):
                    c.execute("INSERT INTO sorteio_msgs VALUES (?, ?, 1) ON CONFLICT(sid, uid) DO UPDATE SET n = n + 1",
                              (sid, uid))

    async def _participar(self, it: discord.Interaction, sid: str):
        s = self._ler_sorteio(sid)
        if not s or s["status"] != "ativo" or s["termina"] <= time.time() or not isinstance(it.user, discord.Member):
            await it.response.send_message("🔒 Este sorteio já acabou.", ephemeral=True)
            return
        with _db() as c:
            saiu = c.execute("DELETE FROM sorteio_gente WHERE sid = ? AND uid = ?", (sid, it.user.id)).rowcount
        if saiu:
            texto = "Você saiu do sorteio. Se quiser voltar, é só clicar de novo."
        else:
            falta = self._falta(s, it.user)
            if falta:
                await it.response.send_message(f"❌ {falta}", ephemeral=True)
                return
            with _db() as c:
                c.execute("INSERT OR IGNORE INTO sorteio_gente VALUES (?, ?)", (sid, it.user.id))
            texto = "🎉 Você entrou no sorteio! Boa sorte!"
            total = self._entradas(s, it.user)
            if total > 1:
                texto += f"\n✨ Pelos seus cargos, você tem **{total} entradas**."
        self._sujos.add(sid)
        await it.response.send_message(texto, ephemeral=True)

    def _sortear(self, g, s, n, fora=()):
        with _db() as c:
            ids = [x[0] for x in c.execute("SELECT uid FROM sorteio_gente WHERE sid = ?", (s["id"],))]
        # quem saiu do servidor ou perdeu o requisito não entra no sorteio
        # cada um pesa pelas entradas que tem agora, e ninguém ganha duas vezes
        valem = {u: self._entradas(s, m) for u in ids if u not in fora and (m := g.get_member(u)) and not self._falta(s, m)}
        ganhou, sorte = [], random.SystemRandom()
        while valem and len(ganhou) < n:
            u = sorte.choices(list(valem), weights=list(valem.values()))[0]
            ganhou.append(u)
            del valem[u]
        return ganhou

    async def _editar_sorteio(self, g, sid):
        s = self._ler_sorteio(sid)
        canal = g.get_channel(_int(s["canal"]))
        if canal:
            await canal.get_partial_message(s["msg_id"]).edit(**self._render_sorteio(g, s))

    async def _anunciar(self, g, s):
        canal = g.get_channel(_int(s["canal"]))
        if not canal:
            return
        padrao = "🎉 Parabéns {ganhadores}! Vocês ganharam **{premio}**!"
        texto = preencher(s.get("msg_fim") or padrao, self._ctx_sorteio(g, s)) if s["ganhadores"] else (
            f"O sorteio de **{s['premio']}** acabou sem participantes válidos.")
        await canal.send(texto[:2000], reference=canal.get_partial_message(s["msg_id"]).to_reference(fail_if_not_exists=False),
                         allowed_mentions=discord.AllowedMentions(users=True, roles=False, everyone=False))

    async def _encerrar(self, g, s):
        s["ganhadores"] = self._sortear(g, s, int(s["vencedores"]))
        self._marcar(s["id"], "encerrado", s["ganhadores"])  # marca antes de avisar para nunca sortear duas vezes
        try:
            await self._editar_sorteio(g, s["id"])
        except discord.HTTPException as e:
            print(f"[Sorteio] Não consegui editar a mensagem: {erro_legivel(e)}")
        await self._anunciar(g, s)

    async def _laco_sorteios(self):
        await self.bot.wait_until_ready()
        while not self.bot.is_closed():
            await asyncio.sleep(5)
            g = self.guild()
            if not g or g.unavailable:
                continue
            with _db() as c:
                fim = [x[0] for x in c.execute("SELECT id FROM sorteios WHERE status = 'ativo' AND termina <= ?",
                                               (int(time.time()),))]
            for sid in fim:
                self._sujos.discard(sid)
                try:
                    await self._encerrar(g, self._ler_sorteio(sid))
                except Exception as e:
                    print(f"[Sorteio] Erro ao encerrar: {erro_legivel(e)}")
            for sid in list(self._sujos):
                self._sujos.discard(sid)
                try:
                    await self._editar_sorteio(g, sid)
                except Exception as e:
                    print(f"[Sorteio] Erro ao atualizar o contador: {erro_legivel(e)}")
