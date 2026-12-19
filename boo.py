import ast
import asyncio
import base64
import io
import json
import math
import operator
import os
import re
import sqlite3
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import aiohttp
import aiosqlite
import discord
from discord import app_commands
from discord.ext import commands, tasks

from transcript_html import gerar_transcript_html
from cantinho import Cantinho, TX, TXC, contexto, embed_para_msg, embed_ficha, montar

# ==============================================================================
# 🎨 PADRÃO VISUAL — BOO TAO SERVICES (TUDO VERMELHO) + MODELOS DE TEXTO
# ==============================================================================
NOME_LOJA = "Boo Tao Services"
COR_VERMELHO = 0xE62E2E

# Garante que TODO embed do bot saia vermelho (a menos que o código passe outra
# cor de propósito, ex.: cor de cargo). Embeds sem cor também ficam vermelhos.
_embed_init_original = discord.Embed.__init__


def _embed_init_vermelho(self, *args, **kwargs):
    if kwargs.get("color") is None and kwargs.get("colour") is None:
        kwargs["color"] = COR_VERMELHO
    _embed_init_original(self, *args, **kwargs)


discord.Embed.__init__ = _embed_init_vermelho

_set_image_original = discord.Embed.set_image


def _set_image_seguro(self, *, url):
    if not url:
        return self
    return _set_image_original(self, url=url)


discord.Embed.set_image = _set_image_seguro

SEP_TEXTO = "﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒"
CREDITO_DECO = "-# ◟﹒❜𖹭﹒nf2u﹒ deco: damselette.y﹒꣑"
FECHO_MODELO_1 = "⠀⟡⠀*︶ ֢ ⏝ ֢ ︶ ︶ ֢ ⏝ ֢ ︶⠀*⟡⠀**"
FECHO_MODELO_2 = "⠀⟡⠀⠀*︶ ֢ ⏝ ֢ ︶ ︶ ֢ ⏝ ֢ ︶⠀*⠀⟡⠀**"


def _letras(texto: str) -> str:
    """'texto' -> `T` `E` `X` `T` `O`"""
    return " ".join(f"`{c}`" for c in texto.upper() if c != " ")


def _sublinhar(texto: str) -> str:
    """'TEXTO' -> TE__XTO__ (sublinha a parte final, como nos modelos)"""
    n = max(1, round(len(texto) * 0.4))
    return f"{texto[:n]}__{texto[n:]}__"


def modelo_texto_1(titulo: str, subtitulo: str, pequeno: str, grande: str) -> str:
    """Modelo de texto 1 (título + subtítulo + texto pequeno + texto grande)."""
    return (
        f"**❜❜⠀﹒⠀<:hutao:1467229432615010316> ⠀﹒⠀{_letras(titulo)} ﹑⠀꣑𓍢\n"
        f"＞⠀﹒⠀⨳१⠀﹒⠀{_sublinhar(subtitulo)}⠀﹒⠀<:zmkstred:1580280715159932988> \n"
        f"𓄲⠀﹒⠀<a:v_bow:1580280726841204846> १⠀﹒⠀❜{pequeno}\n"
        f"{SEP_TEXTO}\n"
        f"<:emoji_86:1511368263643299851> ⠀﹒⠀⩇⩇⠀﹒{grande}⠀﹒⠀꒱꒱⠀﹒⠀⏒⏒\n"
        f"{CREDITO_DECO}\n"
        f"{FECHO_MODELO_1}"
    )


def modelo_texto_2(
    titulo: str, subtitulo: str, pequeno: str, citacoes: list[str]
) -> str:
    """Modelo de texto 2 (título + subtítulo + texto pequeno + lista de citações)."""
    linhas_citacao = "\n".join(
        f"⪩⠀﹒⠀❜<:v_lacinho:1580280717093503148> ⠀﹒⠀{c}" for c in citacoes
    )
    return (
        f"**爱⠀﹒⠀<a:v_bow:1580280726841204846>  ⠀﹒⠀{_letras(titulo)} ﹑⠀꣑𓍢\n"
        f"꣑९⠀﹒⠀▧१⠀﹒⠀{_sublinhar(subtitulo)}⠀﹒⠀<a:e_red_noodle:1558939792224297080>  \n"
        f"𓄲⠀﹒⠀`🍓` १⠀﹒⠀❜{pequeno}\n"
        f"{SEP_TEXTO}\n"
        f"{linhas_citacao}\n"
        f"{SEP_TEXTO}\n"
        f"{CREDITO_DECO}\n"
        f"{FECHO_MODELO_2}"
    )


def texto_placeholder_1(titulo: str, subtitulo: str) -> str:
    return modelo_texto_1(
        titulo, subtitulo, "texto pequeno.", "Texto grande " * 7 + "Texto grande"
    )


def texto_placeholder_2(titulo: str, subtitulo: str) -> str:
    return modelo_texto_2(
        titulo,
        subtitulo,
        "texto pequeno de informação.",
        ["Citação", "Citação", "Citação"],
    )

DECOR_FECHO_A = 'ㅤ*𖹭ㅤㅤ︶͏⏝︶͏⏝︶͏⏝︶⏝︶ ⠀  𖹭*\n                      ⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**'
DECOR_FECHO_B = '*𖹭ㅤㅤ︶͏⏝︶͏⏝︶͏⏝︶⏝︶ ⠀  𖹭*\n                      ⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**'
MARCA_RODAPE_PEDIDO = "-# ◟⠀﹒⠀❜✿"


DESCRICAO_TRANSCRIPT_PV = modelo_texto_1(
    "TRANSCRIPT",
    "ATENDIMENTO",
    "Aqui está o seu transcript de atendimento.",
    "Qualquer dúvida, chame <@1417364418618069084>",
)

# ==============================================================================
# 🔒 CONTROLE DE ACESSO GLOBAL DOS COMANDOS
# ==============================================================================
# IDs dos cargos da sua equipe
IDS_CARGOS_EQUIPE = {
    1512114340885696602,  # cargo Staff / Adm
}

# Usuários com permissão TOTAL em todos os comandos (por ID, sem depender de cargo)
IDS_USUARIOS_TOTAL = {
    1417364418618069084,  # dona principal
    754515307942510739,  # dona secundária
}

# IDs dos cargos de Farms (pilots/farmers)
IDS_CARGOS_FARMS = {
    1462892514423078984,  # ID do cargo Farm / Pilot
}

# Liberado para Farms (além da equipe e dona)
COMANDOS_FARMS = {"feedback"}

# Liberado para TODOS os membros
COMANDOS_PUBLICOS = {"contarmensagens"}


def usuario_eh_equipe(interaction: discord.Interaction) -> bool:
    if interaction.user.id in IDS_USUARIOS_TOTAL:
        return True

    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False

    if (
        interaction.user.id == interaction.guild.owner_id
        or interaction.user.guild_permissions.administrator
    ):
        return True

    return any(cargo.id in IDS_CARGOS_EQUIPE for cargo in interaction.user.roles)


def usuario_eh_farm(interaction: discord.Interaction) -> bool:
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False

    return any(cargo.id in IDS_CARGOS_FARMS for cargo in interaction.user.roles)


async def checar_permissao_global(interaction: discord.Interaction) -> bool:
    # Não bloqueia botões/menus dos embeds
    if interaction.type != discord.InteractionType.application_command:
        return True

    nome_comando = interaction.command.name if interaction.command else ""

    # 0. Comandos públicos (qualquer membro)
    if nome_comando in COMANDOS_PUBLICOS:
        return True

    # 1. Equipe e dona: podem usar todos os comandos
    if usuario_eh_equipe(interaction):
        return True

    # 2. Farms: podem usar /feedback
    if nome_comando in COMANDOS_FARMS and usuario_eh_farm(interaction):
        return True

    # Mensagem de bloqueio personalizada
    if not interaction.response.is_done():
        if nome_comando in COMANDOS_FARMS:
            aviso = TX("checar_permissao_global:resposta:b6088804", "❌ Apenas **Farms** e a **equipe** podem usar `/feedback`.")
        else:
            aviso = TX("checar_permissao_global:resposta:2d81fa18", "❌ Apenas a **dona** e a **equipe** podem usar este comando.")
        await interaction.response.send_message(aviso, ephemeral=True)

    return False


# bot.tree.interaction_check é configurado dentro de BooTaoBot.setup_hook()
# ==============================================================================
# ⚙️ CONFIGURAÇÕES DO SERVIDOR, BANCOS DE DADOS E CAMINHOS
# ==============================================================================
TOKEN = os.getenv("DISCORD_TOKEN")
# ==============================================================================
# ⚙️ CONFIGURAÇÕES MERCADO PAGO
# ==============================================================================
BASE_DIR = Path(__file__).resolve().parent

MP_ACCESS_TOKEN = os.getenv("MERCADO_PAGO_ACCESS_TOKEN", "")
DB_PAGAMENTOS_MP = str(BASE_DIR / "pagamentos_mp.db")

INTERVALO_CHECK_MP_SEGUNDOS = 2.0
EXPIRACAO_PIX_MINUTOS = 15

_MP_SESSION: aiohttp.ClientSession | None = None
_PAGAMENTOS_EM_MONITORAMENTO: set[str] = set()
DB_LOJA = str(BASE_DIR / "loja.db")
DB_MP = str(BASE_DIR / "pagamentos_mp.db")

ID_CARGO_FIDELIDADE = 1485359649292292178
META_TICKETS_MES = 3


CATEGORIAS_TICKET_DEMANDA: tuple[int, ...] = ()
ID_CANAL_VOZ_DEMANDA = 0
PREFIXO_DEMANDA = "⩇⩇﹒demanda﹒⚘१﹕"

ID_CATEGORIA_TICKETS = 0
ID_CANAL_PEDIDOS = 0
ID_CANAL_LOGS = 0
ID_CARGO_STAFF = 1512114340885696602
ID_CANAL_ENTREGAS = 0
ID_CANAL_FEEDBACK = 0

# ==============================================================================
# 🤝 CONFIGURAÇÕES DE PARCERIA
# ==============================================================================
ID_CANAL_PARCERIAS = 0
ID_CARGO_PING_PARCERIA = 1545870930134437970
ID_CARGO_PARCEIRO = 1478016451616047185
ID_CARGO_PROMOTOR = 1568424915303141386
ID_CARGO_LOGIN_PREENCHIDO = 1466081617620504793  # cargo dado a quem preenche a Ficha de Login

IMAGEM_BANNER_PARCERIA = ""
ID_CATEGORIA_FINALIZADOS = 0
ID_CARGO_OWNER = 1460795857644421190
ID_CARGO_ADM = 1512114340885696602
ID_CARGO_CLIENTE = 1485359647392141392

ID_CARGO_EQUIPE_SCRIPT = 1541265330159099975
ID_CARGO_EQUIPE_MANUAL = 1541265269622575134

CANAL_CONTADOR_ID = 0
PREFIXO_NOME = "⩇⩇﹒membros﹒⚘१﹕"

pedidos_ativos: dict[int, int] = {}
responsaveis_ticket: dict[int, list[int]] = {}
_lock_demanda = asyncio.Lock()

# ==============================================================================
# 🎨 EMOJIS E IMAGENS
# ==============================================================================
EMOJI_ASSUMIR = "<a:hutaolick1:1511450421263208460>"
ID_EMOJI_ASSUMIR = 1511450421263208460
EMOJI_REACAO_PEDIDO = "<a:hutaolick1:1511450421263208460>"
ID_EMOJI_REACAO_PEDIDO = 1511450421263208460

IMAGEM_BANNER_SUPORTE = ""
IMAGEM_BANNER_PAINEL = ""
IMAGEM_THUMB_PEDIDO = ""
IMAGEM_BANNER_LOGIN = ""
IMAGEM_BANNER_REGRAS = ""
IMAGEM_BANNER_PADRAO = ""
IMAGEM_BANNER_PAGAMENTO = ""
IMAGEM_BANNER_EXPLORACAO = ""
IMAGEM_BANNER_FEEDBACK = ""
IMAGEM_BANNER_PEDIDO_SCRIPT = ""
IMAGEM_BANNER_PEDIDO_MANUAL = ""
IMAGEM_EXEMPLO_FEEDBACK_FARM = ""

COR_EMBED = COR_VERMELHO
COR_CANTINHO = "#e62e2e"

OPCOES_JOGO_PEDIDO = [
    app_commands.Choice(name="Genshin", value="Genshin"),
    app_commands.Choice(name="Honkai", value="Honkai"),
]

_GIROS_ABAIXO = {5: 8.00, 10: 16.00, 20: 26.00, 30: 36.00, 40: 46.00, 50: 56.00,
                  60: 66.00, 70: 76.00, 80: 86.00, 90: 96.00, 100: 106.00}
_GIROS_ACIMA = {5: 9.00, 10: 18.00, 20: 28.00, 30: 38.00, 40: 48.00, 50: 58.00,
                60: 68.00, 70: 78.00, 80: 88.00, 90: 98.00, 100: 108.00}

# Mesma tabela para Manual e Script. Para separar, troque os valores de um dos lados.
PACOTES_GIROS = {
    "script": {"abaixo": dict(_GIROS_ABAIXO), "acima": dict(_GIROS_ACIMA)},
    "manual": {"abaixo": dict(_GIROS_ABAIXO), "acima": dict(_GIROS_ACIMA)},
}


def calcular_valor_giros(quantidade: int, metodo: str, exploracao: str) -> float:
    tabela = PACOTES_GIROS[metodo][exploracao]
    faixas = sorted(tabela)
    if quantidade in tabela:
        base = tabela[quantidade]
    elif quantidade < faixas[0]:
        base = quantidade * (tabela[faixas[0]] / faixas[0])
    elif quantidade > faixas[-1]:
        base = quantidade * (tabela[faixas[-1]] / faixas[-1])
    else:
        base = 0.0
        for q1, q2 in zip(faixas, faixas[1:]):
            if q1 < quantidade < q2:
                unit = (tabela[q2] - tabela[q1]) / (q2 - q1)
                base = tabela[q1] + (quantidade - q1) * unit
                break
    return round(base, 2)

# ==============================================================================
# 🗄️ PERSISTÊNCIA SQLITE (LOJA/FIDELIDADE, SORTEIOS E MERCADO PAGO)
# ==============================================================================
async def init_db_loja():
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS entregas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pedido TEXT NOT NULL,
                cliente_id INTEGER NOT NULL,
                feito_por_id INTEGER NOT NULL,
                criado_em TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS tickets_mensais (
                user_id INTEGER NOT NULL,
                ano_mes TEXT NOT NULL,
                quantidade INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (user_id, ano_mes)
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS avaliacoes_ticket (
                canal_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                canal_nome TEXT NOT NULL,
                cliente_id INTEGER,
                responsaveis_json TEXT NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS farm_pedidos (
                canal_id INTEGER NOT NULL,
                farm_id INTEGER NOT NULL,
                registrado_em TEXT,
                PRIMARY KEY (canal_id, farm_id)
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS farm_avaliacoes (
                canal_id INTEGER NOT NULL,
                farm_id INTEGER NOT NULL,
                avaliador_id INTEGER NOT NULL,
                estrelas INTEGER NOT NULL,
                registrado_em TEXT,
                PRIMARY KEY (canal_id, farm_id, avaliador_id)
            )
            """
        )
        await db.commit()


def registrar_responsavel_ticket(canal_id: int, user_id: int):
    lista = responsaveis_ticket.setdefault(canal_id, [])
    if user_id not in lista:
        lista.append(user_id)
    try:
        asyncio.get_running_loop().create_task(_gravar_pedido_farm(canal_id, user_id))
    except RuntimeError:
        pass


def remover_responsavel_ticket(canal_id: int, user_id: int):
    lista = responsaveis_ticket.get(canal_id)
    if lista and user_id in lista:
        lista.remove(user_id)


# ------------------------------------------------------------------------------
# 📊 ESTATÍSTICAS DOS FARMS (pedidos pegos + avaliações recebidas)
# ------------------------------------------------------------------------------
async def _gravar_pedido_farm(canal_id: int, farm_id: int):
    try:
        await init_db_loja()
        async with aiosqlite.connect(DB_LOJA) as db:
            await db.execute(
                "INSERT OR IGNORE INTO farm_pedidos (canal_id, farm_id, registrado_em) "
                "VALUES (?, ?, ?)",
                (canal_id, farm_id, datetime.now(timezone.utc).isoformat()),
            )
            await db.commit()
    except Exception as e:
        print(f"Erro ao registrar pedido do farm {farm_id}: {e}")


async def buscar_stats_farms() -> dict[int, dict]:
    await init_db_loja()
    stats: dict[int, dict] = {}
    async with aiosqlite.connect(DB_LOJA) as db:
        async with db.execute(
            "SELECT farm_id, COUNT(*) FROM farm_pedidos GROUP BY farm_id"
        ) as cur:
            for farm_id, qtd in await cur.fetchall():
                stats[farm_id] = {"pedidos": qtd}
    return stats


async def registrar_abertura_ticket_mensal(
    membro: discord.Member, canal_aviso: discord.abc.Messageable | None = None
) -> int:
    mes = datetime.now(timezone.utc).strftime("%Y-%m")
    await init_db_loja()
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            """
            INSERT INTO tickets_mensais (user_id, ano_mes, quantidade)
            VALUES (?, ?, 1)
            ON CONFLICT(user_id, ano_mes)
            DO UPDATE SET quantidade = quantidade + 1
            """,
            (membro.id, mes),
        )
        await db.commit()
        async with db.execute(
            "SELECT quantidade FROM tickets_mensais WHERE user_id = ? AND ano_mes = ?",
            (membro.id, mes),
        ) as cursor:
            row = await cursor.fetchone()
            total_mes = row[0] if row else 1

    if total_mes >= META_TICKETS_MES and ID_CARGO_FIDELIDADE:
        cargo = membro.guild.get_role(ID_CARGO_FIDELIDADE)
        if cargo and cargo not in membro.roles:
            try:
                await membro.add_roles(cargo, reason=f"Abriu {total_mes} tickets em {mes}")
                if canal_aviso:
                    await canal_aviso.send(
                        TX("registrar_abertura_ticket_mensal:resposta:71cd7693", f"🍵 Parabéns {membro.mention}! Você abriu **{total_mes} tickets** em `{mes}` e recebeu o cargo **{cargo.name}** para descontos nos cupons de fidelidade!", membro=membro.mention, total_mes=total_mes, mes=mes, nome_do_cargo=cargo.name)
                    )
            except discord.Forbidden:
                print("Sem permissão para adicionar o cargo de fidelidade.")

    return total_mes


# ==============================================================================
# 🎭 CARGOS DOS FARMS (BOTÕES MANUAL / SCRIPT)
# ==============================================================================
class CargosFarmView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def _alternar_cargo(
        self, interaction: discord.Interaction, cargo_id: int, nome_modalidade: str
    ):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                TX("CargosFarmView._alternar_cargo:resposta:d9ff57a2", "❌ Este botão só funciona dentro do servidor."), ephemeral=True
            )
            return

        cargo = interaction.guild.get_role(cargo_id)
        if not cargo:
            await interaction.response.send_message(
                TX("CargosFarmView._alternar_cargo:resposta:7a5fbff4", f"❌ Cargo de {nome_modalidade} não encontrado. Avise a administração!", nome_modalidade=nome_modalidade),
                ephemeral=True,
            )
            return

        try:
            if cargo in interaction.user.roles:
                await interaction.user.remove_roles(
                    cargo, reason=f"Removeu cargo de Farm {nome_modalidade}"
                )
                await interaction.response.send_message(
                    TX("CargosFarmView._alternar_cargo:resposta:2f7f1047", f"🗑️ Cargo {cargo.mention} removido!", cargo=cargo.mention), ephemeral=True
                )
            else:
                await interaction.user.add_roles(
                    cargo, reason=f"Assumiu cargo de Farm {nome_modalidade}"
                )
                await interaction.response.send_message(
                    TX("CargosFarmView._alternar_cargo:resposta:24bbb0f1", f"✅ Cargo {cargo.mention} adicionado com sucesso!", cargo=cargo.mention), ephemeral=True
                )
        except discord.Forbidden:
            await interaction.response.send_message(
                TX("CargosFarmView._alternar_cargo:resposta:ddd4c0af", "❌ Não tenho permissão para gerenciar esse cargo. Verifique a hierarquia de cargos do bot!"),
                ephemeral=True,
            )

    @discord.ui.button(
        label="Cargo Manual",
        style=discord.ButtonStyle.secondary,
        emoji="<:BinaHeadpiece:1574885006260838520>",
        custom_id="damselette_cargo_farm_manual",
    )
    async def btn_cargo_manual(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self._alternar_cargo(interaction, ID_CARGO_EQUIPE_MANUAL, "Manual")

    @discord.ui.button(
        label="Cargo Script",
        style=discord.ButtonStyle.secondary,
        emoji="<:Lunnotar:1571007172035346533>",
        custom_id="damselette_cargo_farm_script",
    )
    async def btn_cargo_script(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self._alternar_cargo(interaction, ID_CARGO_EQUIPE_SCRIPT, "Script")


# ==============================================================================
# 📋 REGRAS DO SERVIDOR
# ==============================================================================
ID_CANAL_REGRAS_SERVIDOR = 0
IMAGEM_BANNER_REGRAS_SERVIDOR = ""
IMAGEM_BANNER_BOASVINDAS = ""
IMAGEM_BANNER_FEEDBACK_GALERIA = ""


# ==============================================================================
# 📋 REGRAS DO SERVIDOR E AVALIAÇÃO NO PV
# ==============================================================================
def montar_embeds_regras_servidor() -> list[discord.Embed]:
    embed_topo = discord.Embed(description=texto_placeholder_1("REGRAS", "SERVIDOR"))
    embed_regras = discord.Embed(description=texto_placeholder_2("REGRAS", "GERAIS"))
    embed_regras.set_image(url=IMAGEM_BANNER_REGRAS_SERVIDOR)
    embed_regras.set_footer(text=TX("montar_embeds_regras_servidor:rodape:0ea04fd9", f"{NOME_LOJA} • Regras do Servidor"))
    return [embed_topo, embed_regras]


def montar_embed_galeria_feedback() -> discord.Embed:
    embed = discord.Embed(color=TXC("montar_embed_galeria_feedback:cor:1", COR_VERMELHO))
    embed.set_image(url=IMAGEM_BANNER_FEEDBACK_GALERIA)
    return embed


# ==============================================================================
# 📝 FORMULÁRIO DE TICKET, LOGIN E VIEWS PERSISTENTES
# ==============================================================================
# Formulário de abrir ticket. Tudo aqui muda no site, em Cantinho > Formulário.
FORMULARIO_PADRAO = {
    "titulo": "Abrir Ticket: {jogo}",
    "perguntas": [
        {"id": "cupom", "pergunta": "୨ . Possui cupom de desconto?", "nome": "Cupom de desconto",
         "dica": "Se sim digite aqui, caso contrário digite Não", "longa": False, "obrigatoria": True},
        {"id": "servico", "pergunta": "୨ . Qual o tipo de serviço desejado?", "nome": "Serviço desejado",
         "dica": "Ex: giros, exploração, farm, build...", "longa": True, "obrigatoria": True},
        {"id": "metodo", "pergunta": "୨ . Método desejado (Script ou Manual)?", "nome": "Método",
         "dica": "", "longa": False, "obrigatoria": True, "tipo": "opcoes", "opcoes": [
             {"nome": "Manual", "descricao": "Feito à mão, sem risco de ban"},
             {"nome": "Script", "descricao": "Mais rápido e barato, mas tem risco de ban"}]},
        {"id": "banner", "pergunta": "୨ . O pedido é para este banner?", "nome": "Para este banner?",
         "dica": "Sim (dias restantes) ou Não", "longa": False, "obrigatoria": True},
        {"id": "prioridade", "pergunta": "୨ . Deseja taxa de prioridade?", "nome": "Taxa de prioridade",
         "dica": "Reduz o prazo de entrega em 25%", "longa": False, "obrigatoria": True, "tipo": "opcoes", "opcoes": [
             {"nome": "Não", "descricao": ""}, {"nome": "Sim", "descricao": "Com a taxa de prioridade"}]},
    ],
    # como cada resposta aparece na mensagem de abertura do ticket
    "linha": "⪩⠀﹒⠀❜<:v_lacinho:1580280717093503148> ⠀﹒⠀{pergunta}: {resposta}",
    "jogos": [
        {"nome": "꣑९⠀﹒⠀Genshin impact⠀﹒⠀⏒⏒", "descricao": "Exploração, missões, farm, abismo...", "emoji": ""},
        {"nome": "꣑९⠀﹒⠀Honkai: Star Rail⠀﹒⠀⏒⏒", "descricao": "Missões, universo simulado, farm...", "emoji": ""},
    ],
    "motivos": [
        {"nome": "Suporte geral", "descricao": "Opções não citadas abaixo", "emoji": ""},
        {"nome": "Denúncias", "descricao": "venha com provas.", "emoji": ""},
        {"nome": "Parcerias", "descricao": "Veja os requisitos.", "emoji": ""},
        {"nome": "intermediário/mid", "descricao": "não negociei sozinho.", "emoji": ""},
        {"nome": "Recompensas", "descricao": "Resgatar Sorteio e eventos.", "emoji": ""},
    ],
    "canal_pedido": "🍒・{jogo}",
    "canal_suporte": "🍒・{motivo}-{user}",
    "numero": 1,
}


class FormularioTicketModal(discord.ui.Modal):
    """As perguntas são editadas no site, em Cantinho > Formulário."""

    def __init__(self, jogo_selecionado: str):
        self.form = CANTINHO.formulario()
        super().__init__(title=self.form["titulo"].replace("{jogo}", jogo_selecionado)[:45] or "Abrir Ticket")
        self.jogo = jogo_selecionado
        self.campos = CANTINHO.campos_formulario(self, self.form["perguntas"])

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            await interaction.response.send_message(
                TX("FormularioTicketModal.on_submit:resposta:e7652ba0", "❌ Este formulário só funciona em um servidor."), ephemeral=True
            )
            return

        categoria = guild.get_channel(ID_CATEGORIA_TICKETS)
        cargo_owner = guild.get_role(ID_CARGO_OWNER)
        cargo_adm = guild.get_role(ID_CARGO_ADM)

        overwrites = {
            guild.default_role: discord.PermissionOverwrite(read_messages=False),
            interaction.user: discord.PermissionOverwrite(
                read_messages=True, send_messages=True, attach_files=True
            ),
            guild.me: discord.PermissionOverwrite(
                read_messages=True, send_messages=True, manage_channels=True
            ),
        }
        if cargo_owner:
            overwrites[cargo_owner] = discord.PermissionOverwrite(
                read_messages=True, send_messages=True, attach_files=True
            )
        if cargo_adm:
            overwrites[cargo_adm] = discord.PermissionOverwrite(
                read_messages=True, send_messages=True, attach_files=True
            )

        jogo_limpo = self.jogo.lower()
        for nome_jogo in ("genshin", "star rail", "honkai"):
            if nome_jogo in jogo_limpo:
                jogo_limpo = nome_jogo
                break
        else:
            jogo_limpo = re.sub(r"[^a-z0-9-]+", "-", jogo_limpo).strip("-")

        nome_canal = CANTINHO.nome_ticket("canal_pedido", interaction.user, jogo=jogo_limpo)
        canal_ticket = await guild.create_text_channel(
            name=nome_canal,
            category=categoria if isinstance(categoria, discord.CategoryChannel) else None,
            overwrites=overwrites,
            topic=f"Ticket de {interaction.user.id} | Jogo: {self.jogo}",
        )

        if isinstance(interaction.user, discord.Member):
            await registrar_abertura_ticket_mensal(interaction.user, canal_ticket)

        valores = [c.value.strip() for c in self.campos]
        respostas = "\n".join(CANTINHO.linhas_ticket(self.form, valores))
        embed_resumo = discord.Embed(
            description=TX("FormularioTicketModal.on_submit:descricao:8530e784", (modelo_texto_2(
                "TICKET",
                "ATENDIMENTO",
                f"Olá {interaction.user.mention}, seja bem-vindo(a) ao seu ticket! Nossa equipe já foi notificada.",
                [f"Categoria: {self.jogo}\n{respostas}"],
            )), user=interaction.user.mention, jogo=self.jogo, respostas=respostas)
        )
        CANTINHO.conferir_ticket(embed_resumo, self.form, valores)
        embed_resumo.set_footer(text=TX("FormularioTicketModal.on_submit:rodape:a23cd3ae", "Use os botões abaixo para gerenciar o ticket"))

        mencoes = " ".join(c.mention for c in (cargo_owner, cargo_adm) if c)

        msg_resumo = await canal_ticket.send(
            content=f"{interaction.user.mention} {mencoes}",
            embed=embed_resumo,
            view=ControlesTicketView(),
            allowed_mentions=discord.AllowedMentions(users=True, roles=True),
        )
        try:
            await msg_resumo.pin()
        except discord.Forbidden:
            print("Sem permissão 'Gerenciar Mensagens' para fixar a ficha do ticket.")
        except discord.HTTPException as e:
            print(f"Não foi possível fixar a mensagem do ticket: {e}")

        await interaction.response.send_message(
            TX("FormularioTicketModal.on_submit:resposta:ac1dbebd", f"✅ Ticket criado em {canal_ticket.mention}!", ticket=canal_ticket.mention), ephemeral=True
        )


class SeletorJogoSelect(discord.ui.Select):
    def __init__(self):
        options = CANTINHO.opcoes("jogos")
        super().__init__(
            placeholder=TX("SeletorJogoSelect.__init__:placeholder:87eda9ec", "❜⪩⪨⠀﹒⠀selecione⠀﹒⠀seu⠀﹒⠀jogo﹒⠀✿९"),
            min_values=1,
            max_values=1,
            options=options,
            custom_id="select_jogo_damsalette",
        )

    async def callback(self, interaction: discord.Interaction):
        jogo = self.values[0]
        if await CANTINHO.usar_novo(interaction, "pedido", jogo):
            return
        await interaction.response.send_modal(FormularioTicketModal(jogo))


class NovoPedidoView(discord.ui.View):
    """Botão do /feedback: abre o formulário para um pedido novo (novo ticket)."""

    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(label="⚘१﹒⠀Fazer novo pedido﹑ 𖹭", style=discord.ButtonStyle.primary,
                       custom_id="boo_novo_pedido")
    async def novo_pedido(self, interaction: discord.Interaction, button: discord.ui.Button):
        if await CANTINHO.usar_novo(interaction, "pedido"):
            return
        v = discord.ui.View(timeout=600)
        v.add_item(SeletorJogoSelect())
        await interaction.response.send_message(
            TX("NovoPedidoView.novo_pedido:resposta:29b85ed1", "✿ Escolha o jogo do seu novo pedido e preencha o formulário. Um ticket novo será aberto pra você."),
            view=v, ephemeral=True,
        )


class PainelTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(SeletorJogoSelect())


class ControlesTicketView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Assumir ticket",
        style=discord.ButtonStyle.secondary,
        custom_id="btn_assumir_ticket",
    )
    async def assumir_ticket(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if isinstance(interaction.channel, discord.TextChannel):
            registrar_responsavel_ticket(interaction.channel.id, interaction.user.id)
        await interaction.response.send_message(
            TX("ControlesTicketView.assumir_ticket:resposta:2a05bfb5", f"📌 {interaction.user.mention} assumiu este ticket!", user=interaction.user.mention)
        )


class ModalLoginCliente(discord.ui.Modal):
    """As perguntas são editadas no site, em Cantinho > Login."""

    def __init__(self):
        ficha = CANTINHO.ficha_login()
        super().__init__(title=ficha["titulo"][:45])
        self.perguntas = ficha["perguntas"][:5]
        self.campos = []
        for n, p in enumerate(self.perguntas, 1):
            campo = discord.ui.TextInput(
                label=f"{n:02d} • {p['pergunta']}"[:45],
                placeholder=p.get("dica") or None,
                style=discord.TextStyle.paragraph if p.get("longa") else discord.TextStyle.short,
                required=bool(p.get("obrigatoria")),
                max_length=600 if p.get("longa") else 200,
            )
            self.campos.append(campo)
            self.add_item(campo)

    async def on_submit(self, interaction: discord.Interaction):
        respostas = [(p["pergunta"], c.value.strip(), p.get("copiar", True)) for p, c in zip(self.perguntas, self.campos)]
        embed_login = embed_ficha(respostas, COR_VERMELHO)
        await interaction.response.defer()
        msg_login = await interaction.followup.send(
            embed=embed_login, ephemeral=False, wait=True
        )
        try:
            await msg_login.pin()
        except discord.Forbidden:
            print("Sem permissão 'Gerenciar Mensagens' para fixar a ficha de login.")
        except discord.HTTPException as e:
            print(f"Não foi possível fixar a ficha de login: {e}")

        # Dá o cargo para quem preencheu a ficha de login
        cargo_login = (
            interaction.guild.get_role(ID_CARGO_LOGIN_PREENCHIDO)
            if interaction.guild
            else None
        )
        if cargo_login and isinstance(interaction.user, discord.Member):
            if cargo_login not in interaction.user.roles:
                try:
                    await interaction.user.add_roles(
                        cargo_login, reason="Preencheu a Ficha de Login"
                    )
                except (discord.Forbidden, discord.HTTPException) as e:
                    print(f"[Login] Não consegui dar o cargo de login a {interaction.user.id}: {e}")
        elif not cargo_login:
            print("[Login] Cargo de login preenchido não encontrado no servidor.")


class ViewBotaoLogin(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="⚘१﹒⠀Clique aqui﹑ 𖹭",
        style=discord.ButtonStyle.blurple,
        custom_id="botao_abrir_form_login",
    )
    async def abrir_formulario(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await interaction.response.send_modal(ModalLoginCliente())


# ==============================================================================
# 🗄️ BANCO DE DADOS (SQLITE)
# ==============================================================================
def inicializar_db_mp() -> None:
    with sqlite3.connect(DB_PAGAMENTOS_MP) as conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pagamentos_mp (
                payment_id TEXT PRIMARY KEY,
                guild_id INTEGER NOT NULL DEFAULT 0,
                channel_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                valor REAL NOT NULL,
                descricao TEXT NOT NULL,
                status TEXT NOT NULL,
                qr_code TEXT,
                expira_em INTEGER NOT NULL,
                criado_em INTEGER NOT NULL DEFAULT 0
            )
            """
        )
        colunas = {row[1] for row in conn.execute("PRAGMA table_info(pagamentos_mp)").fetchall()}
        if "canal_id" in colunas and "channel_id" not in colunas:
            conn.execute("ALTER TABLE pagamentos_mp RENAME COLUMN canal_id TO channel_id")
        if "mensagem_id" in colunas and "message_id" not in colunas:
            conn.execute("ALTER TABLE pagamentos_mp RENAME COLUMN mensagem_id TO message_id")
        if "autor_id" in colunas and "user_id" not in colunas:
            conn.execute("ALTER TABLE pagamentos_mp RENAME COLUMN autor_id TO user_id")
        if "guild_id" not in colunas:
            conn.execute("ALTER TABLE pagamentos_mp ADD COLUMN guild_id INTEGER NOT NULL DEFAULT 0")
        if "criado_em" not in colunas:
            conn.execute("ALTER TABLE pagamentos_mp ADD COLUMN criado_em INTEGER NOT NULL DEFAULT 0")
        conn.commit()


def salvar_pagamento_mp(dados: dict) -> None:
    inicializar_db_mp()
    with sqlite3.connect(DB_PAGAMENTOS_MP) as conn:
        conn.execute(
            """
            INSERT OR REPLACE INTO pagamentos_mp (
                payment_id, guild_id, channel_id, message_id, user_id,
                valor, descricao, status, qr_code, expira_em, criado_em
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(dados["payment_id"]),
                int(dados["guild_id"]),
                int(dados["channel_id"]),
                int(dados["message_id"]),
                int(dados["user_id"]),
                float(dados["valor"]),
                str(dados["descricao"]),
                str(dados["status"]),
                str(dados.get("qr_code") or ""),
                int(dados["expira_em"]),
                int(dados.get("criado_em") or datetime.now(timezone.utc).timestamp()),
            ),
        )
        conn.commit()


def buscar_pagamento_mp(payment_id: str) -> dict | None:
    inicializar_db_mp()
    with sqlite3.connect(DB_PAGAMENTOS_MP) as conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute(
            "SELECT * FROM pagamentos_mp WHERE payment_id = ?",
            (str(payment_id),),
        ).fetchone()
        return dict(row) if row else None


def atualizar_status_pagamento_mp(payment_id: str, novo_status: str) -> None:
    inicializar_db_mp()
    with sqlite3.connect(DB_PAGAMENTOS_MP) as conn:
        conn.execute(
            "UPDATE pagamentos_mp SET status = ? WHERE payment_id = ?",
            (str(novo_status), str(payment_id)),
        )
        conn.commit()


def listar_pagamentos_pendentes_mp() -> list[dict]:
    inicializar_db_mp()
    with sqlite3.connect(DB_PAGAMENTOS_MP) as conn:
        conn.row_factory = sqlite3.Row
        rows = conn.execute(
            "SELECT * FROM pagamentos_mp WHERE status = 'pending'"
        ).fetchall()
        return [dict(r) for r in rows]


# ==============================================================================
# 💳 PAGAMENTO AUTOMÁTICO VIA MERCADO PAGO
# ==============================================================================
def formatar_brl_mp(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def parse_valor_mp(texto: str) -> float | None:
    limpo = texto.strip().replace("R$", "").replace("r$", "").strip()
    if "," in limpo and "." in limpo:
        limpo = limpo.replace(".", "").replace(",", ".")
    else:
        limpo = limpo.replace(",", ".")
    try:
        val = float(limpo)
        return round(val, 2) if val > 0 else None
    except ValueError:
        return None


def decodificar_qr_base64(qr_base64: str | None) -> io.BytesIO | None:
    if not qr_base64:
        return None
    try:
        raw = base64.b64decode(qr_base64)
        buf = io.BytesIO(raw)
        buf.seek(0)
        return buf
    except Exception:
        return None


async def _obter_sessao_mp() -> aiohttp.ClientSession:
    global _MP_SESSION
    if _MP_SESSION is None or _MP_SESSION.closed:
        connector = aiohttp.TCPConnector(limit=25, keepalive_timeout=30)
        timeout = aiohttp.ClientTimeout(total=6, connect=3)
        _MP_SESSION = aiohttp.ClientSession(connector=connector, timeout=timeout)
    return _MP_SESSION


async def criar_cobranca_pix_mp(
    valor: float, descricao: str, expira_em_dt: datetime
) -> dict:
    token = os.getenv("MERCADO_PAGO_ACCESS_TOKEN", "") or MP_ACCESS_TOKEN
    if not token:
        raise RuntimeError(
            "Defina MERCADO_PAGO_ACCESS_TOKEN nas variáveis de ambiente."
        )

    url = "https://api.mercadopago.com/v1/payments"
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "X-Idempotency-Key": str(uuid.uuid4()),
    }
    payload = {
        "transaction_amount": round(float(valor), 2),
        "description": descricao[:200],
        "payment_method_id": "pix",
        "date_of_expiration": expira_em_dt.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
        "payer": {
            "email": "cliente@bootaoservices.com",
        },
    }

    session = await _obter_sessao_mp()
    async with session.post(url, json=payload, headers=headers) as resp:
        data = await resp.json(content_type=None)
        if resp.status not in (200, 201):
            raise RuntimeError(
                f"Erro ao criar Pix no Mercado Pago ({resp.status}): {data}"
            )

    tx_data = (data.get("point_of_interaction") or {}).get("transaction_data") or {}
    return {
        "payment_id": str(data["id"]),
        "status": data.get("status", "pending"),
        "qr_code": tx_data.get("qr_code", ""),
        "qr_code_base64": tx_data.get("qr_code_base64"),
    }


async def consultar_status_mp(payment_id: str) -> str:
    token = os.getenv("MERCADO_PAGO_ACCESS_TOKEN", "") or MP_ACCESS_TOKEN
    if not token:
        return "pending"

    url = f"https://api.mercadopago.com/v1/payments/{payment_id}"
    headers = {
        "Authorization": f"Bearer {token}",
    }

    try:
        session = await _obter_sessao_mp()
        async with session.get(url, headers=headers) as resp:
            if resp.status != 200:
                return "pending"
            data = await resp.json(content_type=None)
            return str(data.get("status", "pending")).lower()
    except Exception as e:
        print(f"[Mercado Pago] Erro ao consultar status {payment_id}: {e}")
        return "pending"


class CopiarCodigoPixView(discord.ui.View):
    def __init__(self, payment_id: str | None = None, qr_code: str | None = None):
        super().__init__(timeout=None)
        self.payment_id = payment_id
        self.qr_code = qr_code

        botao = discord.ui.Button(
            label=TX("CopiarCodigoPixView.__init__:botao:132ac07d", "१⠀﹒⠀copiar codigo⠀﹒⠀⨳ᰍ"),
            style=discord.ButtonStyle.secondary,
            custom_id=(
                f"copiar_codigo_pix:{payment_id}"
                if payment_id
                else "copiar_codigo_pix"
            ),
        )
        botao.callback = self.copiar_codigo_callback
        self.add_item(botao)

    async def copiar_codigo_callback(self, interaction: discord.Interaction):
        codigo = self.qr_code
        if not codigo and self.payment_id:
            dados = buscar_pagamento_mp(self.payment_id)
            if dados:
                codigo = dados.get("qr_code")

        if not codigo:
            await interaction.response.send_message(
                TX("CopiarCodigoPixView.copiar_codigo_callback:resposta:1d18118e", "Não encontrei o código Pix para esta cobrança."),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            codigo,
            ephemeral=True,
        )


def criar_view_mp(dados: dict) -> discord.ui.View | None:
    if dados.get("status") == "pending" and dados.get("qr_code"):
        return CopiarCodigoPixView(
            payment_id=str(dados["payment_id"]),
            qr_code=str(dados["qr_code"]),
        )
    return None


def montar_embed_mp(dados: dict, incluir_qr_anexo: bool = False) -> discord.Embed:
    valor_fmt = formatar_brl_mp(dados["valor"])
    status = dados["status"]
    ts_exp = f"<t:{int(dados['expira_em'])}:R>"
    servico_valor = f"Serviço: {dados['descricao']} | Valor: {valor_fmt}"

    if status == "approved":
        embed = discord.Embed(
            description=TX("montar_embed_mp:descricao:0adf1cfe", (modelo_texto_2(
                "PAGAMENTO",
                "CONFIRMADO",
                "O pagamento via Mercado Pago foi confirmado! Seu pedido já pode seguir para atendimento.",
                [
                    servico_valor,
                    f"ID Mercado Pago: {dados['payment_id']}",
                    f"Obrigado por fazer parte da {NOME_LOJA}",
                ],
            )), servico_valor=servico_valor, pagamento=dados['payment_id'])
        )
        embed.set_image(url=IMAGEM_BANNER_PAGAMENTO)
        return embed

    if status in ("cancelled", "expired", "rejected"):
        return discord.Embed(
            description=TX("montar_embed_mp:descricao:c784ce98", (modelo_texto_2(
                "PIX",
                "EXPIRADO",
                "Esta cobrança Pix no Mercado Pago não foi concluída dentro do prazo. Gere uma nova com /pix.",
                [servico_valor],
            )), servico_valor=servico_valor)
        )

    embed = discord.Embed(
        description=TX("montar_embed_mp:descricao:e76cdfbf", (modelo_texto_2(
            "PIX",
            "MERCADO PAGO",
            "Escaneie o QR Code ou aperte o botão abaixo para pegar o Pix Copia e Cola.",
            [
                servico_valor,
                f"Expira {ts_exp} | ID: {dados['payment_id']}",
            ],
        )), servico_valor=servico_valor, expira=ts_exp, pagamento=dados['payment_id'])
    )
    if incluir_qr_anexo:
        embed.set_image(url="attachment://qrcode_mp.png")
    return embed


async def entregar_cargo_cliente(
    guild: discord.Guild, canal: discord.abc.GuildChannel, fallback_user_id: int
) -> int:
    cliente_id = fallback_user_id

    if isinstance(canal, discord.TextChannel) and canal.topic:
        match = re.search(r"Ticket de (\d+)", canal.topic)
        if match:
            cliente_id = int(match.group(1))

    if not ID_CARGO_CLIENTE:
        return cliente_id

    cargo = guild.get_role(ID_CARGO_CLIENTE)
    if not cargo:
        print(f"Cargo Cliente ({ID_CARGO_CLIENTE}) não encontrado no servidor.")
        return cliente_id

    membro = guild.get_member(cliente_id)
    if membro is None:
        try:
            membro = await guild.fetch_member(cliente_id)
        except Exception:
            return cliente_id

    if cargo not in membro.roles:
        try:
            await membro.add_roles(
                cargo, reason="Pagamento Pix confirmado via Mercado Pago"
            )
        except discord.Forbidden:
            print(
                "Sem permissão 'Gerenciar Cargos' ou cargo do bot está abaixo do cargo Cliente."
            )
        except Exception as e:
            print(f"Erro ao adicionar cargo Cliente para {cliente_id}: {e}")

    return cliente_id


# ==============================================================================
# ⚡ MONITORAMENTO INSTANTÂNEO DE PAGAMENTOS (POLLING RÁPIDO 2s)
# ==============================================================================
async def _aplicar_mudanca_status_mp(dados: dict) -> None:
    payment_id = str(dados["payment_id"])
    novo_status = str(dados["status"])
    atualizar_status_pagamento_mp(payment_id, novo_status)

    guild = bot.get_guild(int(dados["guild_id"]))
    if not guild:
        return

    canal = guild.get_channel(int(dados["channel_id"]))
    if not isinstance(canal, discord.TextChannel):
        try:
            canal = await guild.fetch_channel(int(dados["channel_id"]))
        except Exception:
            return

    if not isinstance(canal, discord.TextChannel):
        return

    try:
        msg = await canal.fetch_message(int(dados["message_id"]))
        await msg.edit(
            embed=montar_embed_mp(dados, incluir_qr_anexo=False),
            attachments=[],
            view=criar_view_mp(dados),
        )
    except Exception as e:
        print(f"[Mercado Pago] Não foi possível editar mensagem {dados['message_id']}: {e}")

    if novo_status == "approved":
        cliente_id = await entregar_cargo_cliente(guild, canal, int(dados["user_id"]))
        await canal.send(
            TX("_aplicar_mudanca_status_mp:resposta:98a8b3ae", f"✅ <@{cliente_id}> Pagamento confirmado! Valor: **{formatar_brl_mp(dados['valor'])}**.", cliente_id=cliente_id, pagamento=formatar_brl_mp(dados['valor']))
        )


async def monitorar_pagamento_mp(dados: dict) -> None:
    payment_id = str(dados["payment_id"])
    if payment_id in _PAGAMENTOS_EM_MONITORAMENTO:
        return

    _PAGAMENTOS_EM_MONITORAMENTO.add(payment_id)
    try:
        while True:
            if dados.get("status") != "pending":
                break

            agora = datetime.now(timezone.utc).timestamp()
            if agora >= float(dados["expira_em"]):
                dados["status"] = "expired"
                await _aplicar_mudanca_status_mp(dados)
                break

            status_api = await consultar_status_mp(payment_id)
            if status_api and status_api != dados["status"]:
                dados["status"] = status_api
                await _aplicar_mudanca_status_mp(dados)
                if status_api in ("approved", "cancelled", "expired", "rejected"):
                    break

            await asyncio.sleep(INTERVALO_CHECK_MP_SEGUNDOS)
    finally:
        _PAGAMENTOS_EM_MONITORAMENTO.discard(payment_id)


def iniciar_monitoramento_pagamento(dados: dict) -> None:
    asyncio.create_task(monitorar_pagamento_mp(dados))


async def retomar_pagamentos_pendentes_mp() -> None:
    """Chame esta função dentro do seu on_ready() para retomar cobranças após reiniciar o bot."""
    pendentes = listar_pagamentos_pendentes_mp()
    for p in pendentes:
        bot.add_view(
            CopiarCodigoPixView(
                payment_id=str(p["payment_id"]),
                qr_code=str(p.get("qr_code") or ""),
            )
        )
        iniciar_monitoramento_pagamento(p)


# ==============================================================================
# 📊 DEMANDA DE TICKETS (CANAL DE VOZ)
# ==============================================================================
# Canais dentro das categorias de ticket que NÃO são tickets (não entram na demanda)
NOMES_FORA_DEMANDA = ("entrega", "sorteio")


def canal_conta_na_demanda(canal: discord.abc.GuildChannel) -> bool:
    if ID_CANAL_ENTREGAS and canal.id == ID_CANAL_ENTREGAS:
        return False
    if "Ticket de " in (getattr(canal, "topic", None) or ""):
        return True  # o nome do ticket é livre, então quem manda é o tópico
    nome = canal.name.lower()
    return not any(trecho in nome for trecho in NOMES_FORA_DEMANDA)


def obter_total_tickets_abertos(guild: discord.Guild | None) -> int:
    if not guild or not CATEGORIAS_TICKET_DEMANDA:
        return 0

    total = 0
    for cat_id in CATEGORIAS_TICKET_DEMANDA:
        categoria = guild.get_channel(cat_id)
        if isinstance(categoria, discord.CategoryChannel):
            total += sum(
                1 for c in categoria.text_channels if canal_conta_na_demanda(c)
            )
        else:
            print(
                f"[⩇⩇﹒demanda﹒⚘१﹕] Aviso: categoria {cat_id} não encontrada ou não é CategoryChannel."
            )
    return total


async def atualizar_canal_voz_demanda(
    guild: discord.Guild | None, total: int
) -> bool:
    if not guild or not ID_CANAL_VOZ_DEMANDA:
        return False

    canal = guild.get_channel(ID_CANAL_VOZ_DEMANDA)
    if canal is None:
        try:
            canal = await guild.fetch_channel(ID_CANAL_VOZ_DEMANDA)
        except discord.HTTPException as e:
            print(
                f"[Demanda] Erro ao buscar canal de voz {ID_CANAL_VOZ_DEMANDA}: {e}"
            )
            return False

    if not isinstance(canal, discord.VoiceChannel):
        print(f"[Demanda] Canal {ID_CANAL_VOZ_DEMANDA} não é um canal de voz.")
        return False

    novo_nome = f"{PREFIXO_DEMANDA}{total}"

    async with _lock_demanda:
        if canal.name == novo_nome:
            return True
        try:
            await canal.edit(
                name=novo_nome, reason="Atualização automática da demanda de tickets"
            )
            print(f"[Demanda] Canal de voz atualizado para: {novo_nome}")
            return True
        except discord.Forbidden:
            print(
                "[Demanda] Sem permissão para renomear o canal de voz (verifique Gerenciar Canais)."
            )
            return False
        except discord.HTTPException as e:
            print(f"[Demanda] Erro HTTP ao renomear canal de voz: {e}")
            return False


# ==============================================================================
# 🤖 CONFIGURAÇÃO PRINCIPAL DO BOT
# ==============================================================================
class BooTaoBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.reactions = True
        super().__init__(command_prefix="!", intents=intents, max_messages=5000)

    async def setup_hook(self):
        await init_db_loja()
        await init_db_cores()
        await carregar_config()  # valores salvos antes do site
        CANTINHO.aplicar()  # o que foi escolhido no site vale mais
        await init_db_paineis()
        self.add_dynamic_items(PainelBotaoDinamico)  # botões dos painéis /setuptabelas
        self.add_view(PainelTicketView())
        self.add_view(NovoPedidoView())
        self.add_view(ControlesTicketView())
        self.add_view(ViewBotaoLogin())
        self.add_view(CargosFarmView())
        self.add_view(CopiarCodigoPixView())
        self.add_view(PainelSuporteView())
        self.add_view(CoresView())

        self.usuario_eh_equipe = usuario_eh_equipe

        try:
            await retomar_pagamentos_pendentes_mp()
        except Exception as e:
            print(f"Erro ao retomar pagamentos Mercado Pago pendentes: {e}")

        if not atualizar_contador.is_running():
            atualizar_contador.start()
        self.tree.interaction_check = checar_permissao_global
        CANTINHO.iniciar()
        cmds = await self.tree.sync()
        print(f"[Boo Tao] {len(cmds)} comandos sincronizados")


bot = BooTaoBot()





@tasks.loop(minutes=5)
async def atualizar_contador():
    if not CANAL_CONTADOR_ID:
        return
    canal = bot.get_channel(CANAL_CONTADOR_ID)
    if canal is None:
        try:
            canal = await bot.fetch_channel(CANAL_CONTADOR_ID)
        except discord.NotFound:
            print(f"Canal com ID {CANAL_CONTADOR_ID} não encontrado.")
            return
        except discord.Forbidden:
            print(f"Sem permissão para aceder ao canal {CANAL_CONTADOR_ID}.")
            return

    if not isinstance(canal, discord.abc.GuildChannel) or not canal.guild:
        return

    novo_nome = f"{PREFIXO_NOME}{canal.guild.member_count}"
    if canal.name != novo_nome:
        try:
            await canal.edit(name=novo_nome)
            print(f"Contador atualizado para: {novo_nome}")
        except discord.Forbidden:
            print("Sem permissão 'Gerir Canais' para renomear o canal.")
        except discord.HTTPException as e:
            print(f"Erro ao atualizar o canal: {e}")


@atualizar_contador.before_loop
async def antes_do_loop():
    await bot.wait_until_ready()


ID_CARGO_FARM = 1462892514423078984


async def init_db_aprovacoes_farm():
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS aprovacoes_farm_pendentes (
                user_id INTEGER PRIMARY KEY,
                guild_id INTEGER NOT NULL,
                cargo_id INTEGER NOT NULL
            )
            """
        )
        await db.commit()


async def salvar_aprovacao_farm_pendente(
    user_id: int, guild_id: int, cargo_id: int
):
    await init_db_aprovacoes_farm()
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            """
            INSERT OR REPLACE INTO aprovacoes_farm_pendentes (user_id, guild_id, cargo_id)
            VALUES (?, ?, ?)
            """,
            (user_id, guild_id, cargo_id),
        )
        await db.commit()


async def buscar_aprovacao_farm_pendente(user_id: int) -> tuple[int, int] | None:
    await init_db_aprovacoes_farm()
    async with aiosqlite.connect(DB_LOJA) as db:
        async with db.execute(
            "SELECT guild_id, cargo_id FROM aprovacoes_farm_pendentes WHERE user_id = ?",
            (user_id,),
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return None
    return int(row[0]), int(row[1])


async def remover_aprovacao_farm_pendente(user_id: int):
    await init_db_aprovacoes_farm()
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            "DELETE FROM aprovacoes_farm_pendentes WHERE user_id = ?",
            (user_id,),
        )
        await db.commit()


async def _entregar_cargo_aprovacao_farm(
    user_or_message: int | discord.Message,
) -> tuple[bool, str, int | None]:
    user_id = (
        user_or_message.author.id
        if isinstance(user_or_message, discord.Message)
        else int(user_or_message)
    )

    dados = await buscar_aprovacao_farm_pendente(user_id)
    if not dados:
        return False, "Você não possui uma aprovação pendente no momento.", None

    guild_id, cargo_id = dados
    guild = bot.get_guild(guild_id)
    if guild is None:
        try:
            guild = await bot.fetch_guild(guild_id)
        except Exception:
            guild = None

    if not guild:
        return False, "Não consegui localizar o servidor para entregar o cargo.", None

    membro = guild.get_member(user_id)
    if membro is None:
        try:
            membro = await guild.fetch_member(user_id)
        except Exception:
            return False, "Não encontrei você como membro ativo no servidor.", None

    cargo = guild.get_role(cargo_id)
    if not cargo:
        return False, "O cargo de farm configurado não foi encontrado no servidor.", None

    try:
        if cargo not in membro.roles:
            await membro.add_roles(
                cargo, reason="Aprovado no formulário de farm e confirmou por DM"
            )
        await remover_aprovacao_farm_pendente(user_id)
        return (
            True,
            (
                f"✅ Confirmado! Você recebeu o cargo **{cargo.name}** no servidor **{guild.name}**. Bom trabalho!"
            ),
            guild.id,
        )
    except discord.Forbidden:
        return (
            False,
            "❌ Não tenho permissão para entregar esse cargo. Verifique se o cargo do bot está acima dele.",
            None,
        )
    except discord.HTTPException:
        return (
            False,
            "❌ Ocorreu um erro ao tentar adicionar o cargo agora. Tente novamente em instantes.",
            None,
        )


@bot.event
async def on_ready():
    print(f"✅ {bot.user} (Boo Tao Services) está online e pronto!")
    await bot.change_presence(
        activity=discord.CustomActivity(name="🍒 Boo Tao Services")
    )
    for guild in bot.guilds:
        total = obter_total_tickets_abertos(guild)
        await atualizar_canal_voz_demanda(guild, total)
        await _atualizar_cache_convites(guild)


_lock_feedback_rodape = asyncio.Lock()


def _url_base_sem_query(url: str | None) -> str:
    if not url:
        return ""
    return url.split("?", 1)[0]


async def _limpar_banners_feedback_antigos(canal: discord.TextChannel):
    if not bot.user:
        return

    url_alvo = _url_base_sem_query(IMAGEM_BANNER_FEEDBACK_GALERIA)

    async for msg_antiga in canal.history(limit=30):
        if msg_antiga.author.id != bot.user.id or not msg_antiga.embeds:
            continue

        emb = msg_antiga.embeds[0]
        url_emb = _url_base_sem_query(emb.image.url if emb.image else None)

        if not msg_antiga.content and not emb.description and url_emb == url_alvo:
            try:
                await msg_antiga.delete()
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                pass


async def atualizar_sticky_feedback(canal: discord.TextChannel):
    if not IMAGEM_BANNER_FEEDBACK_GALERIA:
        return  # sem imagem no site, sem banner fixo
    async with _lock_feedback_rodape:
        await _limpar_banners_feedback_antigos(canal)
        await canal.send(embed=montar_embed_galeria_feedback())


EMOJIS_REACAO_FEEDBACK = [
    "<:ColumbinaHeart:1559531697777807390>",
    "<a:CyreneSmallClap:1574885059222184228>",
    "<:dawg_heartEyes:1577712890658693130>",
    "<a:emoji_169:1571478566028447744>",
    "<:friendly_heart:1559531718732685363>",
]


@bot.listen("on_message")
async def _sticky_feedback_on_message(message: discord.Message):
    if message.author.bot or not isinstance(message.channel, discord.TextChannel):
        return
    if message.channel.id != ID_CANAL_FEEDBACK:
        return

    for emoji_reacao in EMOJIS_REACAO_FEEDBACK:
        try:
            await message.add_reaction(emoji_reacao)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            pass

    await atualizar_sticky_feedback(message.channel)


# ==============================================================================
# 🤝 SISTEMA AUTOMÁTICO DE PARCERIAS
# ==============================================================================
def _extrair_nome_servidor_parceria(texto: str) -> str:
    match = re.search(
        r"(?:servidor|server|loja|store)\s*[:\-]\s*(.+)", texto, re.IGNORECASE
    )
    if match:
        nome = re.sub(r"[*_`~<>]", "", match.group(1)).strip()
        if nome:
            return nome[:60]

    for linha in texto.splitlines():
        limpa = re.sub(r"<a?:[A-Za-z0-9_]+:\d+>", "", linha)
        limpa = re.sub(r"<@!?\d+>|<@&\d+>|<#\d+>", "", limpa)
        limpa = re.sub(r"[*_`~•﹒・：:\-]", " ", limpa).strip()
        if len(limpa) >= 3 and "discord.gg" not in limpa.lower():
            return limpa[:60]

    return "Servidor Parceiro"


def _extrair_convite_parceria(texto: str) -> str | None:
    match = re.search(
        r"(https?://(?:www\.)?(?:discord\.gg|discord\.com/invite)/[A-Za-z0-9\-]+)",
        texto,
        re.IGNORECASE,
    )
    if match:
        return match.group(1)

    match_curto = re.search(r"(discord\.gg/[A-Za-z0-9\-]+)", texto, re.IGNORECASE)
    if match_curto:
        return f"https://{match_curto.group(1)}"

    return None


async def _extrair_representantes_parceria(message: discord.Message) -> list:
    """Representante = pessoa marcada no texto da parceria (nunca quem postou)."""
    ids: list[int] = []

    def _add(uid: int):
        if uid != message.author.id and uid not in ids:
            ids.append(uid)

    # 1) linha com rótulo (Representante / Rep / Responsável / Dono...)
    for linha in message.content.splitlines():
        if re.search(
            r"\b(representante|rep|resp|respons[aá]vel|owner|dono|dona)\b",
            linha,
            re.IGNORECASE,
        ):
            for uid in re.findall(r"<@!?(\d+)>", linha):
                _add(int(uid))

    # 2) qualquer pessoa marcada no texto (exceto quem postou)
    for m in message.mentions:
        if not m.bot:
            _add(m.id)
    for uid in re.findall(r"<@!?(\d+)>", message.content):
        _add(int(uid))

    membros = []
    for uid in ids:
        membro = message.guild.get_member(uid)
        if membro is None:
            try:
                membro = await message.guild.fetch_member(uid)
            except (discord.NotFound, discord.Forbidden, discord.HTTPException):
                continue
        if not membro.bot:
            membros.append(membro)
    return membros


@bot.listen("on_message")
async def _processar_parceria_on_message(message: discord.Message):
    if (
        message.author.bot
        or not message.guild
        or not isinstance(message.channel, discord.TextChannel)
    ):
        return
    if not ID_CANAL_PARCERIAS or message.channel.id != ID_CANAL_PARCERIAS:
        return
    if not isinstance(message.author, discord.Member):
        return

    # 1. Verifica se quem postou tem o cargo de Promotor (ou é ADM/Dona)
    eh_promotor = any(r.id == ID_CARGO_PROMOTOR for r in message.author.roles)
    eh_admin = (
        message.author.id == message.guild.owner_id
        or message.author.guild_permissions.administrator
    )

    if not eh_promotor and not eh_admin:
        try:
            await message.delete()
            aviso = await message.channel.send(
                TX("_processar_parceria_on_message:resposta:85d550bb", f"❌ {message.author.mention}, apenas membros com o cargo <@&{ID_CARGO_PROMOTOR}> podem postar parcerias aqui!", autor=message.author.mention),
                allowed_mentions=discord.AllowedMentions(users=True, roles=False),
            )
            await asyncio.sleep(6)
            await aviso.delete()
        except (discord.Forbidden, discord.HTTPException):
            pass
        return

    # 2. Identifica o representante mencionado no texto (ignorando o próprio promotor e bots)
    representantes = await _extrair_representantes_parceria(message)

    cargo_parceiro = message.guild.get_role(ID_CARGO_PARCEIRO)
    if representantes and cargo_parceiro:
        for rep in representantes:
            if isinstance(rep, discord.Member) and cargo_parceiro not in rep.roles:
                try:
                    await rep.add_roles(
                        cargo_parceiro,
                        reason=f"Representante de parceria postada por {message.author}",
                    )
                except (discord.Forbidden, discord.HTTPException):
                    print(f"[Parceria] Sem permissão para dar cargo parceiro a {rep.id}")

    # Só marca o representante; se não achar ninguém no texto, não marca ninguém
    nome_rep = f"{representantes[0].mention}" if representantes else ""
    link_convite = _extrair_convite_parceria(message.content)

    # 3. Monta o embed no estilo da foto enviada
    embed_parceria = discord.Embed(
        description=TX("_processar_parceria_on_message:descricao:14268f2a", (modelo_texto_1(
            "PARCERIA",
            "OBRIGADA",
            f"Muito obrigada pela parceria{' ' + nome_rep if nome_rep else ''}!",
            "Renove daqui 2 dias.",
        )), valor=' ' + nome_rep if nome_rep else '')
    )
    embed_parceria.set_image(url=IMAGEM_BANNER_PARCERIA)

    # 4. Botões inferiores (Ver esta mensagem + Entrar no servidor)
    view_parceria = discord.ui.View()
    view_parceria.add_item(
        discord.ui.Button(
            label=TX("_processar_parceria_on_message:botao:d7cb6bb6", "Ver esta mensagem"),
            style=discord.ButtonStyle.link,
            url=message.jump_url,
        )
    )
    if link_convite:
        view_parceria.add_item(
            discord.ui.Button(
                label=TX("_processar_parceria_on_message:botao:1cb8101b", "Entrar no servidor"),
                style=discord.ButtonStyle.link,
                url=link_convite,
            )
        )

    CANTINHO.anotar_parceria(message, _extrair_nome_servidor_parceria(message.content))
    await message.reply(
        content=TX("_processar_parceria_on_message:resposta:5f27cc01", f"<@&{ID_CARGO_PING_PARCERIA}>"),
        embed=embed_parceria,
        view=view_parceria,
        allowed_mentions=discord.AllowedMentions(
            roles=True, users=False, replied_user=False
        ),
        mention_author=False,
    )


@bot.tree.command(
    name="listpromotor",
    description="Mostra quantas parcerias cada promotor já fez",
)
@app_commands.describe(promotor="Ver só este promotor (se vazio, mostra todos)")
async def cmd_listpromotor(interaction: discord.Interaction, promotor: discord.Member | None = None):
    if not interaction.guild:
        await interaction.response.send_message(TX("cmd_listpromotor:resposta:55090f38", "❌ Use este comando dentro do servidor."), ephemeral=True)
        return
    await interaction.response.send_message(
        embed=CANTINHO.embed_promotores(interaction.guild, promotor, COR_VERMELHO),
        allowed_mentions=discord.AllowedMentions.none(),
    )


# ==============================================================================
# 💤 SISTEMA DE AFK
# ==============================================================================
_afk_pronto = False


async def _afk_garantir_tabela(db):
    global _afk_pronto
    if _afk_pronto:
        return
    await db.execute(
        """
        CREATE TABLE IF NOT EXISTS afk_usuarios (
            user_id INTEGER PRIMARY KEY,
            motivo TEXT NOT NULL,
            desde TEXT NOT NULL
        )
        """
    )
    await db.commit()
    _afk_pronto = True


async def _afk_definir(user_id: int, motivo: str):
    async with aiosqlite.connect(DB_LOJA) as db:
        await _afk_garantir_tabela(db)
        await db.execute(
            "INSERT OR REPLACE INTO afk_usuarios (user_id, motivo, desde) VALUES (?, ?, ?)",
            (user_id, motivo, datetime.now(timezone.utc).isoformat()),
        )
        await db.commit()


async def _afk_buscar(user_id: int):
    async with aiosqlite.connect(DB_LOJA) as db:
        await _afk_garantir_tabela(db)
        async with db.execute(
            "SELECT motivo, desde FROM afk_usuarios WHERE user_id = ?", (user_id,)
        ) as cur:
            return await cur.fetchone()


async def _afk_remover(user_id: int):
    async with aiosqlite.connect(DB_LOJA) as db:
        await _afk_garantir_tabela(db)
        await db.execute("DELETE FROM afk_usuarios WHERE user_id = ?", (user_id,))
        await db.commit()


def _afk_desde_dt(desde: str) -> datetime:
    dt = datetime.fromisoformat(desde)
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _afk_duracao(desde: str) -> str:
    total = int((datetime.now(timezone.utc) - _afk_desde_dt(desde)).total_seconds())
    dias, resto = divmod(max(total, 0), 86400)
    horas, resto = divmod(resto, 3600)
    minutos = resto // 60
    if dias:
        return f"{dias}d {horas}h"
    if horas:
        return f"{horas}h {minutos}min"
    return f"{max(minutos, 1)}min"


@bot.tree.command(name="afk", description="Fica AFK: o bot avisa quem te marcar")
@app_commands.describe(motivo="Motivo de estar AFK (opcional)")
async def cmd_afk(interaction: discord.Interaction, motivo: str | None = None):
    motivo = (motivo or "AFK").strip()[:150]
    await _afk_definir(interaction.user.id, motivo)
    await interaction.response.send_message(
        TX("cmd_afk:resposta:ba7667a8", (f"💤 {interaction.user.mention} agora está **AFK**: {discord.utils.escape_markdown(motivo)}\n"
        f"-# Quando você mandar uma mensagem, eu tiro seu AFK automaticamente."), user=interaction.user.mention, texto=discord.utils.escape_markdown(motivo)),
        allowed_mentions=discord.AllowedMentions.none(),
    )


@bot.listen("on_message")
async def _processar_afk_on_message(message: discord.Message):
    if message.author.bot or not message.guild:
        return

    # 1. Quem estava AFK voltou a falar -> remove o AFK
    registro = await _afk_buscar(message.author.id)
    if registro:
        motivo, desde = registro
        await _afk_remover(message.author.id)
        try:
            await message.channel.send(
                TX("_processar_afk_on_message:resposta:392ccca8", (f"👋 Bem-vindo(a) de volta, {message.author.mention}! "
                f"Você ficou AFK por **{_afk_duracao(desde)}**."), autor=message.author.mention, desde=_afk_duracao(desde)),
                allowed_mentions=discord.AllowedMentions(users=[message.author]),
                delete_after=10,
            )
        except (discord.Forbidden, discord.HTTPException):
            pass

    # 2. Alguém marcou (ou respondeu) uma pessoa AFK -> avisa
    alvos = {m.id: m for m in message.mentions if not m.bot and m.id != message.author.id}
    ref = message.reference.resolved if message.reference else None
    if isinstance(ref, discord.Message) and not ref.author.bot and ref.author.id != message.author.id:
        alvos.setdefault(ref.author.id, ref.author)

    avisos = []
    for uid, membro in alvos.items():
        reg = await _afk_buscar(uid)
        if reg:
            motivo, desde = reg
            avisos.append(
                TX("_processar_afk_on_message:resposta:06f4994d", (f"💤 **{discord.utils.escape_markdown(membro.display_name)}** está AFK: "
                f"{discord.utils.escape_markdown(motivo)} "
                f"(desde {discord.utils.format_dt(_afk_desde_dt(desde), 'R')})"), texto=discord.utils.escape_markdown(membro.display_name), texto2=discord.utils.escape_markdown(motivo), tempo=discord.utils.format_dt(_afk_desde_dt(desde), 'R'))
            )

    if avisos:
        try:
            await message.reply(
                "\n".join(avisos[:5]),
                allowed_mentions=discord.AllowedMentions.none(),
                mention_author=False,
                delete_after=20,
            )
        except (discord.Forbidden, discord.HTTPException):
            pass


@bot.listen("on_message")
async def _confirmar_aprovacao_farm_pv(message: discord.Message):
    if message.author.bot or message.guild is not None:
        return

    pendente = await buscar_aprovacao_farm_pendente(message.author.id)
    if not pendente:
        return

    resposta = message.content.strip().lower()
    if resposta not in ("sim", "s", "yes"):
        return

    _, retorno, _ = await _entregar_cargo_aprovacao_farm(
        message.author.id
    )
    try:
        await message.channel.send(retorno)
    except discord.HTTPException:
        pass


@bot.listen("on_guild_channel_create")
async def _demanda_canal_criado(channel: discord.abc.GuildChannel):
    if (
        isinstance(channel, discord.TextChannel)
        and channel.category_id in CATEGORIAS_TICKET_DEMANDA
    ):
        await asyncio.sleep(3)
        total = obter_total_tickets_abertos(channel.guild)
        await atualizar_canal_voz_demanda(channel.guild, total)


@bot.listen("on_guild_channel_delete")
async def _demanda_canal_removido(channel: discord.abc.GuildChannel):
    if (
        isinstance(channel, discord.TextChannel)
        and channel.category_id in CATEGORIAS_TICKET_DEMANDA
    ):
        await asyncio.sleep(3)
        total = obter_total_tickets_abertos(channel.guild)
        await atualizar_canal_voz_demanda(channel.guild, total)


@bot.event
async def on_raw_reaction_add(payload: discord.RawReactionActionEvent):
    if not bot.user or payload.user_id == bot.user.id:
        return

    if payload.message_id not in pedidos_ativos:
        return

    if not _emoji_eh_assumir(payload.emoji):
        return

    guild = bot.get_guild(payload.guild_id) if payload.guild_id else None
    if not guild:
        return

    member = guild.get_member(payload.user_id)
    if member is None:
        try:
            member = await guild.fetch_member(payload.user_id)
        except discord.NotFound:
            return

    if not member or member.bot:
        return

    canal_ticket_id = pedidos_ativos.pop(payload.message_id)
    canal_pedidos = guild.get_channel(payload.channel_id)
    canal_ticket = guild.get_channel(canal_ticket_id)

    if isinstance(canal_ticket, discord.TextChannel):
        registrar_responsavel_ticket(canal_ticket.id, member.id)
        try:
            await canal_ticket.set_permissions(
                member,
                read_messages=True,
                send_messages=True,
                attach_files=True,
            )
            await canal_ticket.send(
                linha_pedido_assumido(member)
            )
        except discord.Forbidden:
            print(
                f"Sem permissão para gerenciar permissões/enviar mensagem em {canal_ticket.id}"
            )

    if isinstance(canal_pedidos, discord.TextChannel):
        try:
            msg_original = await canal_pedidos.fetch_message(payload.message_id)
            if msg_original.embeds:
                await msg_original.edit(
                    embed=embed_pedido_assumido(msg_original.embeds[0], member),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
            else:
                await msg_original.reply(
                    linha_pedido_assumido(member),
                    allowed_mentions=discord.AllowedMentions.none(),
                )
        except discord.NotFound:
            pass
        except discord.Forbidden:
            print(
                f"Sem permissão para editar o pedido no canal {canal_pedidos.id}"
            )


# ==============================================================================
# 📌 COMANDOS SLASH
# ==============================================================================
# ==============================================================================
# 🧾 COMANDO /pix
# ==============================================================================
@bot.tree.command(
    name="pix",
    description="Gera uma cobrança Pix automática via Mercado Pago",
)
@app_commands.describe(
    valor="Valor da cobrança (ex: 25,00 ou 25.50)",
    descricao="Descrição do serviço",
)
async def cmd_pix(
    interaction: discord.Interaction,
    valor: str,
    descricao: str = "Serviço Boo Tao Services",
):
    if not interaction.guild or not isinstance(interaction.channel, discord.TextChannel):
        await interaction.response.send_message(
            TX("cmd_pix:resposta:c8f31118", "❌ Use este comando dentro de um canal de ticket."), ephemeral=True
        )
        return

    valor_num = parse_valor_mp(valor)
    if valor_num is None:
        await interaction.response.send_message(
            TX("cmd_pix:resposta:5ef03875", "❌ Valor inválido. Exemplo: `25,00` ou `15.50`."), ephemeral=True
        )
        return

    await interaction.response.defer()

    agora_dt = datetime.now(timezone.utc)
    expira_dt = agora_dt + timedelta(minutes=EXPIRACAO_PIX_MINUTOS)

    try:
        cobranca = await criar_cobranca_pix_mp(valor_num, descricao, expira_dt)
    except Exception as e:
        await interaction.followup.send(TX("cmd_pix:resposta:ec96de5a", f"❌ Erro ao gerar Pix: `{e}`", erro=e), ephemeral=True)
        return

    dados = {
        "payment_id": cobranca["payment_id"],
        "guild_id": interaction.guild.id,
        "channel_id": interaction.channel.id,
        "message_id": 0,
        "user_id": interaction.user.id,
        "valor": valor_num,
        "descricao": descricao,
        "status": cobranca["status"],
        "qr_code": cobranca["qr_code"],
        "expira_em": int(expira_dt.timestamp()),
        "criado_em": int(agora_dt.timestamp()),
    }

    qr_buf = decodificar_qr_base64(cobranca.get("qr_code_base64"))
    view = criar_view_mp(dados)

    if qr_buf:
        arquivo = discord.File(qr_buf, filename="qrcode_mp.png")
        embed = montar_embed_mp(dados, incluir_qr_anexo=True)
        msg = await interaction.followup.send(embed=embed, file=arquivo, view=view, wait=True)
    else:
        embed = montar_embed_mp(dados, incluir_qr_anexo=False)
        msg = await interaction.followup.send(embed=embed, view=view, wait=True)

    dados["message_id"] = msg.id
    salvar_pagamento_mp(dados)
    iniciar_monitoramento_pagamento(dados)


@bot.tree.command(
    name="aprovarfarm",
    description="Envia mensagem no PV informando aprovação no formulário de farm",
)
@app_commands.default_permissions(manage_roles=True)
@app_commands.describe(
    membro="Membro aprovado no formulário",
    cargo="Cargo de farm opcional (padrão: cargo oficial de farm)",
)
async def cmd_aprovar_farm(
    interaction: discord.Interaction,
    membro: discord.Member,
    cargo: discord.Role | None = None,
):
    if membro.bot:
        await interaction.response.send_message(
            TX("cmd_aprovar_farm:resposta:aad73540", "❌ Você não pode enviar isso para um bot."), ephemeral=True
        )
        return

    if not interaction.guild:
        await interaction.response.send_message(
            TX("cmd_aprovar_farm:resposta:55090f38", "❌ Use este comando dentro do servidor."), ephemeral=True
        )
        return

    cargo_alvo = cargo or interaction.guild.get_role(ID_CARGO_FARM)
    if not cargo_alvo:
        await interaction.response.send_message(
            TX("cmd_aprovar_farm:resposta:8a57b454", "❌ Cargo de farm não encontrado no servidor. Verifique se o cargo existe e se o bot está no servidor."),
            ephemeral=True,
        )
        return

    embed_pv = discord.Embed(
        title=TX("cmd_aprovar_farm:titulo:b4b77b5f", "🍒 Formulário de Farm — Aprovado!"),
        description=(
            TX("cmd_aprovar_farm:descricao:213b3e0c", (f"Olá, {membro.mention}! Você **passou no formulário** da **Boo Tao Services** "
            f"no servidor **{interaction.guild.name}**.\n\n"
            f"Para confirmar e receber o cargo **{cargo_alvo.name}**, basta responder **`sim`** aqui neste PV!"), membro=membro.mention, servidor=interaction.guild.name, nome_do_cargo=cargo_alvo.name)
        ),
        color=TXC("cmd_aprovar_farm:cor:1", COR_VERMELHO),
    )
    embed_pv.set_footer(text=TX("cmd_aprovar_farm:rodape:0c1bbafd", "Boo Tao Services • Confirmação de Farm"))

    try:
        await membro.send(embed=embed_pv)
    except discord.Forbidden:
        await interaction.response.send_message(
            TX("cmd_aprovar_farm:resposta:5d6d9581", f"❌ Não consegui enviar mensagem no PV de {membro.mention} (DM bloqueada).", membro=membro.mention),
            ephemeral=True,
        )
        return

    await salvar_aprovacao_farm_pendente(
        membro.id, interaction.guild.id, cargo_alvo.id
    )

    await interaction.response.send_message(
        TX("cmd_aprovar_farm:resposta:c5f25f5b", f"✅ Mensagem de aprovação enviada no PV de {membro.mention} (cargo previsto: {cargo_alvo.mention}). Aguardando responder **`sim`**.", membro=membro.mention, cargo_alvo=cargo_alvo.mention),
        ephemeral=True,
    )


@bot.tree.command(
    name="painelcargosfarm",
    description="Envia o painel sem imagem para o Farm escolher os cargos Manual e/ou Script",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(
    canal="Canal onde enviar (se vazio, envia no canal atual)"
)
async def cmd_painel_cargos_farm(
    interaction: discord.Interaction,
    canal: discord.TextChannel | None = None,
):
    destino = canal or interaction.channel
    if not isinstance(destino, discord.abc.Messageable):
        await interaction.response.send_message(
            TX("cmd_painel_cargos_farm:resposta:628e8fe0", "❌ Canal inválido para enviar o painel."), ephemeral=True
        )
        return

    embed = discord.Embed(
        description=TX("cmd_painel_cargos_farm:descricao:9bddb37f", (modelo_texto_1(
            "CARGOS",
            "FARM",
            "Clique nos botões abaixo para pegar ou remover seus cargos de atendimento.",
            "Você pode ativar Manual, Script ou ambos.",
        )))
    )

    await destino.send(embed=embed, view=CargosFarmView())
    mencao = destino.mention if hasattr(destino, "mention") else "o canal escolhido"
    await interaction.response.send_message(
        TX("cmd_painel_cargos_farm:resposta:d6209371", f"✅ Painel de cargos de farm enviado em {mencao}!", mencao=mencao), ephemeral=True
    )


# texto de antes, só para reconhecer quem já tinha salvado ele no site e trocar pelo novo
ENTREGA_ANTIGA = modelo_texto_2(
    "ENTREGA",
    "REALIZADA",
    f"Obrigada por comprar na {NOME_LOJA}! Aqui estão os detalhes.",
    [
        "Pedido: `{pedido}`",
        "Cliente: {cliente}",
        "Feito por: {feito_por}",
        "Fidelidade ({mes}): `{tickets}` tickets no mês • {fidelidade}",
        "Qualquer dúvida sobre sua entrega, abra um ticket de suporte.",
    ],
)
# título novo no lugar das duas primeiras linhas, e sem a linha da fidelidade
ENTREGA_PADRAO = embed_para_msg(
    discord.Embed(
        description="**爱⠀﹒⠀<a:v_bow:1580280726841204846>  ⠀﹒⠀𝓝ew  delivery.⠀﹒⠀<a:e_red_noodle:1558939792224297080>\n"
        + "\n".join(linha for linha in ENTREGA_ANTIGA.split("\n")[2:] if "{fidelidade}" not in linha)
    )
)


def _msg_entrega() -> dict:
    """O texto salvo no site, sem a fidelidade que existia antes."""
    msg = CANTINHO.secao("entrega").get("msg")
    if not msg or (msg.get("embed") or {}).get("descricao") == ENTREGA_ANTIGA:
        return ENTREGA_PADRAO
    msg = json.loads(json.dumps(msg))
    texto = (msg.get("embed") or {}).get("descricao") or ""
    if texto:
        msg["embed"]["descricao"] = "\n".join(
            linha for linha in texto.split("\n") if "{fidelidade}" not in linha and "{tickets}" not in linha
        )
    return msg


EXTENSOES_IMAGEM = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}


@bot.tree.command(name="entrega", description="Posta a entrega de um pedido, com a foto dentro do embed")
@app_commands.describe(
    pedido="O que foi entregue",
    cliente="Cliente que recebeu a entrega",
    imagem="Foto da entrega (anexe o arquivo, não precisa de link)",
    feito_por="Quem fez o pedido (se vazio, é você)",
    canal="Canal onde postar (se vazio, usa o escolhido no site)",
)
async def cmd_entrega(
    interaction: discord.Interaction,
    pedido: str,
    cliente: discord.Member,
    imagem: discord.Attachment | None = None,
    feito_por: discord.Member | None = None,
    canal: discord.TextChannel | None = None,
):
    if not interaction.guild:
        await interaction.response.send_message(TX("cmd_entrega:resposta:55090f38", "❌ Use este comando dentro do servidor."), ephemeral=True)
        return
    extensao = EXTENSOES_IMAGEM.get((imagem.content_type or "").split(";")[0]) if imagem else None
    if imagem and not extensao:
        await interaction.response.send_message(TX("cmd_entrega:resposta:360f14ad", "❌ Anexe uma imagem (PNG, JPG, WEBP ou GIF)."), ephemeral=True)
        return
    await interaction.response.defer(ephemeral=True)
    destino = canal or interaction.guild.get_channel(ID_CANAL_ENTREGAS) or interaction.channel
    feito_por = feito_por or interaction.user

    valores = {"pedido": pedido[:300], "cliente": cliente.mention, "feito_por": feito_por.mention}
    try:
        nome = f"entrega.{extensao}" if extensao else ""
        envio = CANTINHO.mensagem(_msg_entrega(), valores, interaction.guild, interaction.user, nome)
        if imagem:
            envio["file"] = discord.File(io.BytesIO(await imagem.read()), filename=nome)
        elif envio.get("embed") and not envio["embed"].image.url:
            envio["embed"].set_image(url=IMAGEM_BANNER_FEEDBACK)
        msg = await destino.send(**envio)
    except discord.Forbidden:
        await interaction.followup.send(TX("cmd_entrega:resposta:a1e11a98", f"❌ Não tenho permissão para postar em {destino.mention}.", destino=destino.mention), ephemeral=True)
        return
    except (discord.HTTPException, ValueError) as e:
        await interaction.followup.send(TX("cmd_entrega:resposta:6e52b27c", f"❌ Não consegui postar a entrega: {str(e)[:300]}", erro=str(e)[:300]), ephemeral=True)
        return

    await init_db_loja()
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            "INSERT INTO entregas (pedido, cliente_id, feito_por_id, criado_em) VALUES (?, ?, ?, ?)",
            (pedido, cliente.id, feito_por.id, datetime.now(timezone.utc).isoformat()),
        )
        await db.commit()
    await interaction.followup.send(TX("cmd_entrega:resposta:c2208194", f"✅ Entrega postada: {msg.jump_url}", link=msg.jump_url), ephemeral=True)


@bot.tree.command(
    name="painel",
    description="Envia o painel de abertura de tickets da Boo Tao Services",
)
@app_commands.check(
    lambda i: i.user.id in IDS_USUARIOS_TOTAL
    or (isinstance(i.user, discord.Member) and i.user.guild_permissions.administrator)
)
async def enviar_painel(interaction: discord.Interaction):
    if await CANTINHO.mandar_novo(interaction, "pedido"):
        return
    await interaction.response.send_message(TX("enviar_painel:resposta:da4b354c", "✅ Enviando o painel..."), ephemeral=True)

    embed = discord.Embed(
        description=TX("enviar_painel:descricao:eb1f7d62", (modelo_texto_2(
            "TICKET",
            "SERVIÇOS",
            "Abra seu ticket e veja seu orçamento. Antes, confira os canais abaixo.",
            [
                f"{mencao_canal(ID_CANAL_SERVICOS, 'o canal de serviços')} ﹒ Veja nossos preços.",
                "Evite muitas menções no ticket, o bot já marca por você.",
            ],
        )), id_canal_servicos=mencao_canal(ID_CANAL_SERVICOS, 'o canal de serviços'))
    )
    embed.set_image(url=IMAGEM_BANNER_PAINEL)
    await interaction.followup.send(embed=embed, view=PainelTicketView())


def montar_embed_pedido(
    *,
    metodo_label: str,
    cargo_id: int,
    banner_url: str,
    jogo: str,
    servico: str,
    valor: str,
    prazo: str,
    exploracao: str,
    restricoes: str,
) -> discord.Embed:
    descricao = (
        TX("montar_embed_pedido:descricao:06713f2e", ("** *❜❜*⠀﹒⠀<:hutao:1467229432615010316>꣑⠀﹒⠀`P` `E` `D` `I` `D` `O`⠀﹒⠀⏒⏒\n"
        "＞＜⠀﹒⠀꒱꒱⠀﹒⠀SOLI__CITADO__⠀﹒⠀<a:v_bow:1580280726841204846> ᰍ\n"
        f"<:hutao1:1461473699529097268> १⠀﹒⠀⪩⠀﹒⠀Um novo pedido acaba de chegar! Reaja com {EMOJI_REACAO_PEDIDO}  para assumir o atendimento.\n"
        f"{SEP_TEXTO}\n"
        "`01`ᰍ⠀﹒⠀❜`🍒`⠀﹒⠀`Serviço`:\n"
        f"⪩⠀﹒⠀{servico} ﹒ {jogo}\n"
        "`02`ᰍ⠀﹒⠀❜`🍒`⠀﹒`Valor`:\n"
        f"⪩⠀﹒⠀{valor}\n"
        "`03`ᰍ⠀﹒⠀❜`🍒`⠀﹒`Prazo`:\n"
        f"⪩⠀﹒⠀{prazo}\n"
        "`04`ᰍ⠀﹒⠀❜`🍒`⠀﹒`Exploração`:\n"
        f"⪩⠀﹒⠀{exploracao}\n"
        "`05`ᰍ⠀﹒⠀❜`🍒`⠀﹒`Restrições`:\n"
        f"⪩⠀﹒⠀{restricoes}\n"
        f"{SEP_TEXTO}\n"
        f"{MARCA_RODAPE_PEDIDO}⠀﹒⠀nf2u﹒ deco: damselette.y\n"
        f"{DECOR_FECHO_A}"), servico=servico, jogo=jogo, valor=valor, prazo=prazo, exploracao=exploracao, restricoes=restricoes)
    )
    embed = discord.Embed(description=descricao)
    if banner_url and banner_url.startswith("http"):
        embed.set_image(url=banner_url)
    embed.set_footer(text=TX("montar_embed_pedido:rodape:ef6b7d02", f"{NOME_LOJA} • Reaja para assumir"))
    return embed


def linha_pedido_assumido(membro: discord.abc.User) -> str:
    return (
        f"꣑𓍢⠀﹒⠀`👻`⠀﹒⠀O Farm {membro.mention} assumiu o pedido e foi adicionado ao ticket*!*!"
    )


def embed_pedido_assumido(
    embed_original: discord.Embed, membro: discord.abc.User
) -> discord.Embed:
    """Mesmo embed do pedido, com a linha 'O Farm @ assumiu o pedido...' no rodapé."""
    desc = embed_original.description or ""
    linha = linha_pedido_assumido(membro) + "\n"
    i = desc.find(MARCA_RODAPE_PEDIDO)
    nova = desc[:i] + linha + desc[i:] if i != -1 else desc + "\n" + linha
    novo = embed_original.copy()
    novo.description = nova
    return novo


@bot.tree.command(
    name="pedidoscript",
    description="Posta um novo pedido Script para a equipe assumir",
)
@app_commands.describe(
    jogo="Escolha o jogo do pedido",
    servico="Ex: 15 giros",
    valor="Ex: R$15,00",
    prazo="Ex: 2 dias (ou -)",
    exploracao="Mapa / Exploração (Ex: Fontaine 100% ou -)",
    restricoes="Restrições do pedido (Ex: Não gastar resinas ou -)",
    metodo="Script ou Manual",
    ticket="Canal do ticket onde o Booster será adicionado ao assumir",
)
@app_commands.choices(jogo=OPCOES_JOGO_PEDIDO)
async def criar_pedido_script(
    interaction: discord.Interaction,
    jogo: app_commands.Choice[str],
    servico: str,
    valor: str,
    prazo: str = "-",
    exploracao: str = "-",
    restricoes: str = "-",
    metodo: str = "Script",
    ticket: discord.TextChannel | None = None,
):
    canal_destino = (
        interaction.guild.get_channel(ID_CANAL_PEDIDOS)
        if interaction.guild
        else None
    ) or interaction.channel
    canal_ticket_alvo = ticket or interaction.channel

    if not isinstance(canal_destino, discord.abc.Messageable) or not canal_ticket_alvo:
        await interaction.response.send_message(
            TX("criar_pedido_script:resposta:dfbfea78", "❌ Canal inválido para postar o pedido."), ephemeral=True
        )
        return

    if not ID_CARGO_EQUIPE_SCRIPT:
        await interaction.response.send_message(
            TX("criar_pedido_script:resposta:f568faa6", "❌ O cargo **Script** ainda não foi definido. Escolha no site, no Cantinho Boo."),
            ephemeral=True,
        )
        return

    embed = montar_embed_pedido(
        metodo_label=metodo,
        cargo_id=ID_CARGO_EQUIPE_SCRIPT,
        banner_url=IMAGEM_BANNER_PEDIDO_SCRIPT,
        jogo=jogo.value,
        servico=servico,
        valor=valor,
        prazo=prazo,
        exploracao=exploracao,
        restricoes=restricoes,
    )

    msg_pedido = await canal_destino.send(
        content=TX("criar_pedido_script:resposta:0b3f8546", f"❛❜⠀﹒⠀<:v_lacinho:1580280717093503148> ﹕<@&{ID_CARGO_EQUIPE_SCRIPT}>"),
        embed=embed,
        allowed_mentions=discord.AllowedMentions(roles=True),
    )
    await msg_pedido.add_reaction(EMOJI_REACAO_PEDIDO)

    pedidos_ativos[msg_pedido.id] = canal_ticket_alvo.id

    mencao_destino = (
        canal_destino.mention if hasattr(canal_destino, "mention") else "o canal"
    )
    mencao_ticket = (
        canal_ticket_alvo.mention
        if hasattr(canal_ticket_alvo, "mention")
        else "o ticket"
    )
    await interaction.response.send_message(
        TX("criar_pedido_script:resposta:086dec16", f"✅ Pedido (**{jogo.value}** • **{metodo}**) postado em {mencao_destino} vinculado ao ticket {mencao_ticket}!", jogo=jogo.value, metodo=metodo, destino=mencao_destino, ticket=mencao_ticket),
        ephemeral=True,
    )


@bot.tree.command(
    name="pedidomanual",
    description="Posta um novo pedido manual para a equipe assumir",
)
@app_commands.describe(
    jogo="Escolha o jogo do pedido",
    servico="Ex: 15 giros",
    valor="Ex: R$15,00",
    prazo="Ex: 2 dias (ou -)",
    exploracao="Mapa / Exploração (Ex: Fontaine 100% ou -)",
    restricoes="Restrições do pedido (Ex: Não gastar resinas ou -)",
    ticket="Canal do ticket onde o Booster será adicionado ao assumir",
)
@app_commands.choices(jogo=OPCOES_JOGO_PEDIDO)
async def criar_pedido_manual(
    interaction: discord.Interaction,
    jogo: app_commands.Choice[str],
    servico: str,
    valor: str,
    prazo: str = "-",
    exploracao: str = "-",
    restricoes: str = "-",
    metodo: str = "Manual",
    ticket: discord.TextChannel | None = None,
):
    canal_destino = (
        interaction.guild.get_channel(ID_CANAL_PEDIDOS)
        if interaction.guild
        else None
    ) or interaction.channel
    canal_ticket_alvo = ticket or interaction.channel

    if not isinstance(canal_destino, discord.abc.Messageable) or not canal_ticket_alvo:
        await interaction.response.send_message(
            TX("criar_pedido_manual:resposta:dfbfea78", "❌ Canal inválido para postar o pedido."), ephemeral=True
        )
        return

    if not ID_CARGO_EQUIPE_MANUAL:
        await interaction.response.send_message(
            TX("criar_pedido_manual:resposta:a0c501ab", "❌ O cargo **Manual** ainda não foi definido. Escolha no site, no Cantinho Boo."),
            ephemeral=True,
        )
        return

    embed = montar_embed_pedido(
        metodo_label=metodo,
        cargo_id=ID_CARGO_EQUIPE_MANUAL,
        banner_url=IMAGEM_BANNER_PEDIDO_MANUAL,
        jogo=jogo.value,
        servico=servico,
        valor=valor,
        prazo=prazo,
        exploracao=exploracao,
        restricoes=restricoes,
    )

    msg_pedido = await canal_destino.send(
        content=TX("criar_pedido_manual:resposta:7d2ff624", f"❛❜⠀﹒⠀<:v_lacinho:1580280717093503148> ﹕<@&{ID_CARGO_EQUIPE_MANUAL}>"),
        embed=embed,
        allowed_mentions=discord.AllowedMentions(roles=True),
    )
    await msg_pedido.add_reaction(EMOJI_REACAO_PEDIDO)

    pedidos_ativos[msg_pedido.id] = canal_ticket_alvo.id

    mencao_destino = (
        canal_destino.mention if hasattr(canal_destino, "mention") else "o canal"
    )
    mencao_ticket = (
        canal_ticket_alvo.mention
        if hasattr(canal_ticket_alvo, "mention")
        else "o ticket"
    )
    await interaction.response.send_message(
        TX("criar_pedido_manual:resposta:086dec16", f"✅ Pedido (**{jogo.value}** • **{metodo}**) postado em {mencao_destino} vinculado ao ticket {mencao_ticket}!", jogo=jogo.value, metodo=metodo, destino=mencao_destino, ticket=mencao_ticket),
        ephemeral=True,
    )


@bot.tree.command(
    name="add_membro", description="Adiciona um membro ao ticket atual"
)
@app_commands.describe(membro="Membro que será adicionado ao ticket")
async def add_membro(interaction: discord.Interaction, membro: discord.Member):
    if isinstance(interaction.channel, discord.TextChannel):
        registrar_responsavel_ticket(interaction.channel.id, membro.id)
        await interaction.channel.set_permissions(
            membro,
            read_messages=True,
            send_messages=True,
            attach_files=True,
        )
    await interaction.response.send_message(
        TX("add_membro:resposta:781604ff", f"✅ {membro.mention} foi adicionado(a) ao ticket por {interaction.user.mention}!", membro=membro.mention, user=interaction.user.mention)
    )


@bot.tree.command(
    name="remove_membro", description="Remove um membro do ticket atual"
)
@app_commands.describe(membro="Membro que será removido do ticket")
async def remove_membro(interaction: discord.Interaction, membro: discord.Member):
    if isinstance(interaction.channel, discord.TextChannel):
        remover_responsavel_ticket(interaction.channel.id, membro.id)
        await interaction.channel.set_permissions(membro, overwrite=None)
    await interaction.response.send_message(
        TX("remove_membro:resposta:4bd4560d", f"🚫 {membro.mention} foi removido(a) do ticket por {interaction.user.mention}!", membro=membro.mention, user=interaction.user.mention)
    )


@bot.tree.command(
    name="fechar", description="Salva o transcript e deleta o ticket atual"
)
async def fechar_ticket(interaction: discord.Interaction):
    canal = interaction.channel
    if not isinstance(canal, discord.TextChannel) or not CANTINHO.eh_ticket(canal):
        await interaction.response.send_message(
            TX("fechar_ticket:resposta:66f004f9", "❌ Este comando só pode ser usado dentro de um canal de ticket!"),
            ephemeral=True,
        )
        return

    if CANTINHO.fechando(canal.id):
        await interaction.response.send_message(TX("fechar_ticket:resposta:2b5c27ed", "✿ Este ticket já está sendo fechado."), ephemeral=True)
        return
    inicio_fechar = time.time()
    estimativa = CANTINHO.tempo_fechar()
    quando = f"<t:{int(inicio_fechar) + estimativa}:R>"
    embed_fechando = discord.Embed(
        description=TX("fechar_ticket:descricao:0cef98a8", (modelo_texto_2(
        "TICKET", "FECHANDO", "🔒 Preparando o transcript...",
        [f"Tempo estimado: `{estimativa} segundos`", f"Fechando {quando}", f"Fechado por: {interaction.user.mention}"],
    )), estimativa=estimativa, quando=quando, user=interaction.user.mention),
        color=TXC("fechar_ticket:cor:1", COR_VERMELHO),
    )
    await interaction.response.send_message(embed=embed_fechando)

    nome_arquivo = f"transcript-{canal.name}.html"
    conteudo_bytes = await gerar_transcript_html(canal, interaction.user)

    # 🌐 guarda no cantinho do site (só o cliente do ticket e quem cuida do bot conseguem abrir)
    _m = re.search(r"Ticket de (\d+)", canal.topic or "")
    link_transcript_site = await CANTINHO.salvar_transcript(
        canal, int(_m.group(1)) if _m else None, interaction.user, conteudo_bytes
    )

    def _arquivo_transcript() -> dict:
        # o arquivo só vai junto quando o site não guardou o transcript
        if link_transcript_site and link_transcript_site.startswith("https://"):
            return {}
        return {"file": discord.File(io.BytesIO(conteudo_bytes), filename=nome_arquivo)}

    def _botao_transcript_site():
        if not link_transcript_site or not link_transcript_site.startswith("https://"):
            return discord.utils.MISSING
        v = discord.ui.View(timeout=None)
        v.add_item(discord.ui.Button(label=TX("fechar_ticket._botao_transcript_site:botao:64f579dc", "Ver transcript no site"), emoji="🌐",
                                     style=discord.ButtonStyle.link, url=link_transcript_site))
        baixar = link_transcript_site + ("&" if "?" in link_transcript_site else "?") + "baixar=1"
        v.add_item(discord.ui.Button(label=TX("fechar_ticket._botao_transcript_site:botao:f4040680", "Baixar"), emoji="📥", style=discord.ButtonStyle.link, url=baixar))
        return v

    canal_logs = (
        interaction.guild.get_channel(CANTINHO.canal_transcript(canal)) if interaction.guild else None
    )
    if isinstance(canal_logs, discord.TextChannel):
        await canal_logs.send(
            content=TX("fechar_ticket:resposta:931165d1", f"📄 Transcript de **#{canal.name}** (fechado por {interaction.user.mention})", nome_do_canal=canal.name, user=interaction.user.mention),
            **_arquivo_transcript(),
            view=_botao_transcript_site(),
        )

    cliente_id: int | None = None
    if canal.topic:
        match = re.search(r"Ticket de (\d+)", canal.topic)
        if match:
            cliente_id = int(match.group(1))

    responsaveis_ticket.pop(canal.id, None)

    if cliente_id:
        try:
            cliente = await bot.fetch_user(cliente_id)
            await cliente.send(
                embed=discord.Embed(
                    description=TX("fechar_ticket:descricao:bad4b36d", DESCRICAO_TRANSCRIPT_PV),
                    color=TXC("fechar_ticket:cor:2", COR_VERMELHO),
                ),
                **_arquivo_transcript(),
                view=_botao_transcript_site(),
            )
        except discord.Forbidden:
            print(
                f"Não foi possível enviar o transcript no PV do usuário {cliente_id} (DM bloqueada)."
            )
        except discord.HTTPException as e:
            print(
                f"Erro ao enviar transcript no PV do usuário {cliente_id}: {e}"
            )

    CANTINHO.anotar_fechar(time.time() - inicio_fechar + 5)
    quando = f"<t:{int(time.time()) + 5}:R>"
    embed_pronto = discord.Embed(
        description=TX("fechar_ticket:descricao:80773c1d", (modelo_texto_2(
        "TICKET", "FECHADO", "✅ Transcript pronto!", [f"Este canal fecha {quando}"],
    )), quando=quando),
        color=TXC("fechar_ticket:cor:3", COR_VERMELHO),
    )
    try:
        await interaction.edit_original_response(embed=embed_pronto)
    except discord.HTTPException:
        pass
    await asyncio.sleep(5)
    await canal.delete(reason=f"Ticket fechado por {interaction.user}")


@bot.tree.command(
    name="feedback",
    description="Marca o pedido como entregue e envia o pedido de feedback",
)
@app_commands.describe(
    responsavel="Quem realizou o atendimento (opcional, padrão é você)",
)
async def concluido(
    interaction: discord.Interaction,
    responsavel: discord.Member | None = None,
):
    await interaction.response.defer(ephemeral=True)

    canal = interaction.channel
    atendente = responsavel or interaction.user
    cliente = None

    # 🍒 o bot descobre sozinho quem abriu o ticket (está no tópico do canal: "Ticket de <id>")
    if cliente is None and isinstance(canal, discord.TextChannel) and canal.topic:
        _m = re.search(r"Ticket de (\d+)", canal.topic)
        if _m and interaction.guild:
            _uid = int(_m.group(1))
            cliente = interaction.guild.get_member(_uid)
            if cliente is None:
                try:
                    cliente = await interaction.guild.fetch_member(_uid)
                except discord.HTTPException:
                    cliente = None
    if cliente is None:
        await interaction.followup.send(
            TX("concluido:resposta:6e8e23b9", "❌ Não achei quem abriu este ticket. Use o comando dentro do canal do ticket."),
            ephemeral=True,
        )
        return

    if isinstance(canal, discord.TextChannel):
        registrar_responsavel_ticket(canal.id, atendente.id)
        novo_nome = canal.name if canal.name.startswith("✅") else f"✅-{canal.name}"
        categoria_destino = (
            interaction.guild.get_channel(CANTINHO.categoria_final(canal))
            if interaction.guild
            else canal.category
        )

        try:
            await canal.edit(
                name=novo_nome[:100],
                category=categoria_destino
                if isinstance(categoria_destino, discord.CategoryChannel)
                else canal.category,
            )
        except discord.Forbidden:
            pass

    guild_id = interaction.guild.id if interaction.guild else 0
    embed_entregue = discord.Embed(
        description=TX("concluido:descricao:ba185a78", (modelo_texto_2(
            "PEDIDO",
            "FINALIZADO",
            "Sua opinião faz a diferença! Deixe uma avaliação no "
            + _link_canal(guild_id, ID_CANAL_FEEDBACK, "canal de feedback") + ".",
            [
                "Além de nos ajudar a melhorar, sua avaliação transmite confiança para novos clientes.",
                f"Obrigado por fazer parte da {NOME_LOJA}",
                f"Na sua avaliação, marque quem te atendeu: {atendente.mention}",
                "Quer fazer outro pedido? Aperte Fazer novo pedido aqui embaixo.",
            ],
        )), guild_id=_link_canal(guild_id, ID_CANAL_FEEDBACK, "canal de feedback"), atendente=atendente.mention)
    )

    icone_guild = (
        interaction.guild.icon.url
        if interaction.guild and interaction.guild.icon
        else None
    )
    embed_entregue.set_footer(text=TX("concluido:rodape:5222707a", "Boo Tao Services"), icon_url=icone_guild)
    embed_entregue.timestamp = discord.utils.utcnow()
    embed_entregue.set_image(url=IMAGEM_BANNER_FEEDBACK)

    view_entregue = NovoPedidoView()
    if ID_CANAL_FEEDBACK:
        view_entregue.add_item(
            discord.ui.Button(
                label=TX("concluido:botao:b0cb8265", "⚘१﹒⠀Avaliar atendimento﹑ 𖹭"),
                style=discord.ButtonStyle.link,
                url=f"https://discord.com/channels/{guild_id}/{ID_CANAL_FEEDBACK}",
            )
        )

    if isinstance(canal, discord.TextChannel):
        await canal.send(
            content=cliente.mention,
            embed=embed_entregue,
            view=view_entregue,
            allowed_mentions=discord.AllowedMentions(users=True),
        )

    await interaction.followup.send(
        TX("concluido:resposta:54ea7fac", "✅ Pedido marcado como concluído!"), ephemeral=True
    )


@bot.tree.command(
    name="login",
    description="Envia um painel com botão para abrir o formulário de login",
)
async def cmd_login(interaction: discord.Interaction):
    embed_aviso = discord.Embed(
        description=TX("cmd_login:descricao:19d57d46", (modelo_texto_1(
            "FICHA",
            "LOGIN",
            "Preencha com suas informações para facilitar na hora de entrar na conta.",
            "Se sua conta usa login Google, Twitter ou Facebook, crie um usuário no site oficial: "
            "[account.hoyoverse](https://account.hoyoverse.com/#/login?cb_route=account-overview)",
        )))
    )
    embed_aviso.set_image(url=IMAGEM_BANNER_LOGIN)
    await interaction.response.send_message(
        embed=embed_aviso, view=ViewBotaoLogin()
    )


@bot.tree.command(
    name="exploracao",
    description="Envia o aviso para envio de capturas de exploração, missões, end game e eventos",
)
async def cmd_exploracao(interaction: discord.Interaction):
    embed_exploracao = discord.Embed(
        description=TX("cmd_exploracao:descricao:eac58e30", (modelo_texto_1(
            "EXPLORAÇÃO",
            "CAPTURAS",
            "Envie capturas de tela da sua exploração, missões, end game e eventos.",
            "Capturas falsas resultam em banimento imediato.",
        )))
    )
    embed_exploracao.set_image(url=IMAGEM_BANNER_EXPLORACAO)
    await interaction.response.send_message(embed=embed_exploracao)


@bot.tree.command(
    name="farm",
    description="Envia o encaminhamento do farm e as regras",
)
async def cmd_farm(interaction: discord.Interaction):
    embed_farm = discord.Embed(
        description=TX("cmd_farm:descricao:28c8ffa5", (modelo_texto_2(
            "FARM",
            "REGRAS",
            "Encaminhamos o seu pedido para o andamento do farm.",
            [
                "Sem conversas no privado",
                "Sem pressão, respeite os prazos",
                "Proibido qualquer desrespeito com o funcionário",
            ],
        )))
    )
    embed_farm.set_image(url=IMAGEM_BANNER_REGRAS)
    await interaction.response.send_message(embed=embed_farm)


@bot.tree.command(
    name="diferenca",
    description="Explica a diferença entre os métodos Manual e Script",
)
async def cmd_diferenca(interaction: discord.Interaction):
    embed_diferenca = discord.Embed(
        description=TX("cmd_diferenca:descricao:ffd4d1bd", (modelo_texto_2(
            "MÉTODOS",
            "MANUAL VS SCRIPT",
            "Entenda a diferença entre os dois métodos.",
            [
                "Manual: execução humana e cuidadosa na conta, com prazo maior conforme a demanda.",
                "Script: execução automatizada, mais rápida, sujeita às condições do serviço.",
            ],
        )))
    )
    embed_diferenca.set_image(url=IMAGEM_BANNER_PADRAO)
    await interaction.response.send_message(embed=embed_diferenca)


@bot.tree.command(
    name="renomear",
    description="Renomeia o canal de ticket atual e opcionalmente move de categoria",
)
@app_commands.describe(
    novo_nome="Novo nome para o canal do ticket (ex: genshin-em-andamento ou prioridade)",
    categoria="Categoria opcional para mover o ticket",
)
async def cmd_renomear(
    interaction: discord.Interaction,
    novo_nome: str,
    categoria: discord.CategoryChannel | None = None,
):
    canal = interaction.channel
    if not isinstance(canal, discord.TextChannel) or not CANTINHO.eh_ticket(canal):
        await interaction.response.send_message(
            TX("cmd_renomear:resposta:66f004f9", "❌ Este comando só pode ser usado dentro de um canal de ticket!"),
            ephemeral=True,
        )
        return

    nome_formatado = re.sub(r"\s+", "-", novo_nome.strip().lower())
    nome_formatado = re.sub(r"-{2,}", "-", nome_formatado).strip("-")

    if not nome_formatado:
        await interaction.response.send_message(
            TX("cmd_renomear:resposta:071de3da", "❌ Informe um nome válido para o canal."), ephemeral=True
        )
        return

    nome_final = nome_formatado[:100]
    kwargs_edit: dict = {
        "name": nome_final,
        "reason": f"Ticket renomeado por {interaction.user}",
    }
    if categoria is not None:
        kwargs_edit["category"] = categoria

    try:
        await canal.edit(**kwargs_edit)
    except discord.Forbidden:
        await interaction.response.send_message(
            TX("cmd_renomear:resposta:7a17e9b6", "❌ Não tenho permissão de **Gerenciar Canais** para renomear ou mover este ticket."),
            ephemeral=True,
        )
        return
    except discord.HTTPException as e:
        await interaction.response.send_message(
            TX("cmd_renomear:resposta:eff0c9d4", f"❌ Não foi possível atualizar o canal agora: `{e}`", erro=e),
            ephemeral=True,
        )
        return

    extra_cat = (
        f" e movido para **`{categoria.name}`**"
        if categoria is not None
        else ""
    )
    await interaction.response.send_message(
        TX("cmd_renomear:resposta:908aa285", f"✅ Ticket renomeado para **`#{nome_final}`**{extra_cat} por {interaction.user.mention}!", nome_final=nome_final, extra=extra_cat, user=interaction.user.mention)
    )


@bot.tree.command(
    name="giros",
    description="Calcula o valor total de um pedido de giros (Manual ou Script)",
)
@app_commands.describe(
    quantidade="Quantidade de giros solicitados",
    metodo="Escolha entre Manual ou Script",
    exploracao="Nível de exploração (Abaixo de 50% ou Acima de 70%)",
    desconto_pct="Desconto opcional em % (ex: 10 para 10%)",
)
@app_commands.choices(
    metodo=[
        app_commands.Choice(name="Manual", value="manual"),
        app_commands.Choice(name="Script", value="script"),
    ],
    exploracao=[
        app_commands.Choice(name="Abaixo de 50%", value="abaixo"),
        app_commands.Choice(name="Acima de 70%", value="acima"),
    ],
)
async def cmd_giros(
    interaction: discord.Interaction,
    quantidade: int,
    metodo: app_commands.Choice[str],
    exploracao: app_commands.Choice[str],
    desconto_pct: float = 0.0,
):
    if quantidade <= 0:
        await interaction.response.send_message(
            TX("cmd_giros:resposta:0db0bc8d", "❌ A quantidade de giros precisa ser maior que zero."),
            ephemeral=True,
        )
        return

    if desconto_pct < 0 or desconto_pct >= 100:
        await interaction.response.send_message(
            TX("cmd_giros:resposta:e38766cb", "❌ O desconto deve ficar entre 0% e 99%."),
            ephemeral=True,
        )
        return

    subtotal = calcular_valor_giros(quantidade, metodo.value, exploracao.value)
    valor_desconto = subtotal * (desconto_pct / 100)
    total_final = round(subtotal - valor_desconto, 2)

    # Sem desconto/promoção: loja tira 20% -> farm recebe 80% do valor original
    valor_farm_normal = round(subtotal * 0.80, 2)
    # Com desconto ou promoção: loja tira 10% sobre o valor final -> farm recebe 90%
    valor_farm_desconto = round(total_final * 0.90, 2)

    def _fmt_brl_giros(val: float) -> str:
        return (
            f"R$ {val:,.2f}".replace(",", "X")
            .replace(".", ",")
            .replace("X", ".")
        )

    subtotal_fmt = _fmt_brl_giros(subtotal)
    total_fmt = _fmt_brl_giros(total_final)
    desconto_fmt = _fmt_brl_giros(valor_desconto)
    farm_normal_fmt = _fmt_brl_giros(valor_farm_normal)
    farm_desconto_fmt = _fmt_brl_giros(valor_farm_desconto) if desconto_pct > 0 else "-"

    titulo_modo = "MA__NUAL__" if metodo.value == "manual" else "SC__RIPT__"
    exp_label = "EXP. BAIXA" if exploracao.value == "abaixo" else "EXP. ALTA"
    exp_desc = "(Abaixo de 50%)" if exploracao.value == "abaixo" else "(Acima de 70%)"
    label_giros = "1 giro" if quantidade == 1 else f"{quantidade} giros"

    linha_desconto = (
        f"\n⪩⠀﹒⠀<:Primogem:1576781841392861246> ⠀﹕Subtotal: {subtotal_fmt} | Desconto ({desconto_pct:g}%): -{desconto_fmt}"
        if desconto_pct > 0
        else ""
    )

    embed_giros = discord.Embed(
        description=(
            TX("cmd_giros:descricao:a8c90c19", (f"**꣑𓍢⠀﹒⠀<:2_midias:1577712864720855121> ⠀﹒⠀CALCU__LADORA __⠀﹒⠀❜`𖹭`\n"
            f"⸺⠀﹒⠀`⪩⪨`⠀﹒⠀{titulo_modo}⠀﹒⠀<:Lunnotar:1571007172035346533> \n"
            f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            f"爱⠀﹒⠀<:__:1574458354225516666> ⠀﹒⠀`G` `I` `R` `O` `S`⠀﹒⠀＞\n"
            f"❜❜⠀﹒⠀<:__:1529714692522639440> ⠀﹒⠀⪩⠀﹒⠀ {exp_label} \n"
            f"<:BinaHeadpiece:1574885006260838520>  ⠀﹒⠀`↷`⠀﹒⠀{exp_desc}\n"
            f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            f"⪩⠀﹒⠀<:Primogem:1576781841392861246> ⠀﹕{label_giros}: {total_fmt}{linha_desconto}\n"
            f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            f"*`01`꣑⠀﹒⠀⏒⏒⠀﹒⠀valor para o farm: {farm_normal_fmt} .*\n"
            f"*`02`꣑⠀﹒⠀⏒⏒⠀﹒⠀valor para o farm se tiver desconto: {farm_desconto_fmt} .*\n"
            f"ㅤ*𖹭ㅤㅤ︶͏⏝︶͏⏝︶͏⏝︶⏝︶ ⠀  𖹭*\n"
            f"                      ⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**"), titulo_modo=titulo_modo, exploracao=exp_label, nivel=exp_desc, giros=label_giros, total=total_fmt, linha_desconto=linha_desconto, farm_normal=farm_normal_fmt, farm_com_desconto=farm_desconto_fmt)
        ),
        color=TXC("cmd_giros:cor:1", COR_VERMELHO),
    )
    await interaction.response.send_message(embed=embed_giros)


@bot.tree.command(
    name="postarregras",
    description="Envia as regras básicas do servidor com a decoração da loja",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(canal="Canal onde enviar (padrão: canal de regras)")
async def cmd_postar_regras(
    interaction: discord.Interaction,
    canal: discord.TextChannel | None = None,
):
    destino = canal or (
        interaction.guild.get_channel(ID_CANAL_REGRAS_SERVIDOR)
        if interaction.guild
        else None
    )
    if not isinstance(destino, discord.TextChannel):
        await interaction.response.send_message(
            TX("cmd_postar_regras:resposta:787c6355", "❌ Canal de regras não encontrado."), ephemeral=True
        )
        return

    await destino.send(embeds=montar_embeds_regras_servidor())
    await interaction.response.send_message(
        TX("cmd_postar_regras:resposta:c8cd3934", f"✅ Regras do servidor enviadas em {destino.mention}!", destino=destino.mention), ephemeral=True
    )


@bot.tree.command(
    name="mensagem",
    description="Envia qualquer mensagem, emoji ou figurinha (sticker) pelo bot",
)
@app_commands.default_permissions(manage_messages=True)
@app_commands.describe(
    texto="Texto, emoji ou link para o bot enviar (opcional se enviar figurinha/anexo)",
    figurinha_id="ID da figurinha (sticker) do servidor para enviar",
    arquivo="Arquivo/imagem opcional para anexar",
    canal="Canal onde enviar (padrão: canal atual)",
)
async def cmd_mensagem(
    interaction: discord.Interaction,
    texto: str | None = None,
    figurinha_id: str | None = None,
    arquivo: discord.Attachment | None = None,
    canal: discord.TextChannel | None = None,
):
    destino = canal or interaction.channel
    if not isinstance(destino, discord.TextChannel):
        await interaction.response.send_message(
            TX("cmd_mensagem:resposta:623440fd", "❌ Canal inválido para enviar mensagem."), ephemeral=True
        )
        return

    stickers_para_enviar: list[discord.GuildSticker] = []
    if figurinha_id:
        try:
            sid = int(figurinha_id.strip())
        except ValueError:
            await interaction.response.send_message(
                TX("cmd_mensagem:resposta:aa7cedc3", "❌ ID de figurinha inválido. Use apenas números (ex: `1234567890123456789`)."),
                ephemeral=True,
            )
            return

        sticker_obj = bot.get_sticker(sid)
        if sticker_obj is None and interaction.guild:
            sticker_obj = discord.utils.get(interaction.guild.stickers, id=sid)
        if sticker_obj is None:
            try:
                sticker_obj = await bot.fetch_sticker(sid)
            except Exception:
                sticker_obj = None

        if isinstance(sticker_obj, discord.GuildSticker):
            stickers_para_enviar.append(sticker_obj)
        else:
            await interaction.response.send_message(
                TX("cmd_mensagem:resposta:77cf691a", "❌ Não encontrei essa figurinha (sticker) para o bot enviar."),
                ephemeral=True,
            )
            return

    arquivo_discord = await arquivo.to_file() if arquivo else None

    if not texto and not stickers_para_enviar and not arquivo_discord:
        await interaction.response.send_message(
            TX("cmd_mensagem:resposta:6d56cbd5", "❌ Informe um **texto/emoji**, um **ID de figurinha** ou um **arquivo**."),
            ephemeral=True,
        )
        return

    await destino.send(
        content=texto,
        file=arquivo_discord,
        stickers=stickers_para_enviar or None,
        allowed_mentions=discord.AllowedMentions(
            everyone=False, users=True, roles=True
        ),
    )
    await interaction.response.send_message(
        TX("cmd_mensagem:resposta:7884edb1", f"✅ Enviado em {destino.mention}!", destino=destino.mention), ephemeral=True
    )

# ==============================================================================
# MENSAGEM POR ULTIMO (FEEDBACK)
async def reenviar_sticky_feedback(canal: discord.TextChannel) -> None:
    await atualizar_sticky_feedback(canal)


@bot.tree.command(
    name="imagemfeedback",
    description="Envia o embed apenas com a imagem no canal de feedback",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(canal="Canal de feedback (padrão: canal de feedback)")
async def cmd_imagem_feedback(
    interaction: discord.Interaction,
    canal: discord.TextChannel | None = None,
):
    destino = canal or (
        interaction.guild.get_channel(ID_CANAL_FEEDBACK)
        if interaction.guild
        else None
    )
    if not isinstance(destino, discord.TextChannel):
        await interaction.response.send_message(
            TX("cmd_imagem_feedback:resposta:8db9d360", "❌ Canal de feedback não encontrado."), ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)
    await reenviar_sticky_feedback(destino)
    await interaction.followup.send(
        TX("cmd_imagem_feedback:resposta:8ff74fd5", f"✅ Imagem de feedback enviada/atualizada em {destino.mention}!", destino=destino.mention),
        ephemeral=True,
    )
    

# ==============================================================================
# 🎫 PAINEL & FORMULÁRIO DE SUPORTE (IGUAL À IMAGEM + EMBED PERSONALIZADO)
# ==============================================================================
def montar_embed_painel_suporte(usar_anexo: bool = False) -> discord.Embed:
    embed = discord.Embed(
        description=TX("montar_embed_painel_suporte:descricao:09eb76ef", (modelo_texto_2(
            "SUPORTE",
            "ATENDIMENTO",
            "Precisa de ajuda? Abra um atendimento abaixo.",
            [
                "Resgatar Recompensas ﹒ prêmios de boost ou eventos.",
                "Parcerias ﹒ propostas de aliança e divulgação entre servidores.",
                "Denúncias ﹒ quebra de regras ou comportamento inadequado.",
                "Sugestões & Suporte Geral ﹒ dúvidas, ideias ou problemas.",
                "Não abra tickets sem motivo; atendimentos ociosos podem ser fechados.",
            ],
        )))
    )
    if usar_anexo:
        embed.set_image(url="attachment://banner_suporte.png")
    else:
        embed.set_image(url=IMAGEM_BANNER_SUPORTE)
    return embed


async def _baixar_banner_suporte() -> discord.File | None:
    if not IMAGEM_BANNER_SUPORTE:
        return None
    if os.path.isfile(IMAGEM_BANNER_SUPORTE):
        return discord.File(IMAGEM_BANNER_SUPORTE, filename="banner_suporte.png")
    try:
        async with aiohttp.ClientSession() as session:
            async with session.get(
                IMAGEM_BANNER_SUPORTE, timeout=aiohttp.ClientTimeout(total=10)
            ) as resp:
                if resp.status == 200:
                    data = await resp.read()
                    return discord.File(io.BytesIO(data), filename="banner_suporte.png")
    except Exception:
        pass
    return None


async def _criar_canal_ticket_suporte(
    interaction: discord.Interaction, motivo_escolhido: str
):
    guild = interaction.guild
    if not guild:
        await interaction.response.send_message(
            TX("_criar_canal_ticket_suporte:resposta:e7652ba0", "❌ Este formulário só funciona em um servidor."), ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)

    categoria = guild.get_channel(ID_CATEGORIA_TICKETS)
    cargo_owner = guild.get_role(ID_CARGO_OWNER)
    cargo_adm = guild.get_role(ID_CARGO_ADM)

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(read_messages=False),
        interaction.user: discord.PermissionOverwrite(
            read_messages=True, send_messages=True, attach_files=True
        ),
        guild.me: discord.PermissionOverwrite(
            read_messages=True, send_messages=True, manage_channels=True
        ),
    }
    if cargo_owner:
        overwrites[cargo_owner] = discord.PermissionOverwrite(
            read_messages=True, send_messages=True, attach_files=True
        )
    if cargo_adm:
        overwrites[cargo_adm] = discord.PermissionOverwrite(
            read_messages=True, send_messages=True, attach_files=True
        )

    nome_canal = CANTINHO.nome_ticket("canal_suporte", interaction.user, motivo=motivo_escolhido)

    canal_ticket = await guild.create_text_channel(
        name=nome_canal,
        category=categoria if isinstance(categoria, discord.CategoryChannel) else None,
        overwrites=overwrites,
        topic=f"Ticket de {interaction.user.id} | Suporte: {motivo_escolhido}",
    )

    if isinstance(interaction.user, discord.Member):
        await registrar_abertura_ticket_mensal(interaction.user, canal_ticket)

    embed_suporte = discord.Embed(
        description=TX("_criar_canal_ticket_suporte:descricao:dc1fffa9", (modelo_texto_2(
            "SUPORTE",
            "ATENDIMENTO",
            f"Olá {interaction.user.mention}, seja bem-vindo(a) ao seu atendimento! Nossa equipe já foi notificada.",
            [f"Motivo da abertura: {motivo_escolhido}"],
        )), user=interaction.user.mention, motivo=motivo_escolhido)
    )
    embed_suporte.set_footer(text=TX("_criar_canal_ticket_suporte:rodape:f12f694b", "Boo Tao Services • Suporte"))

    mencoes = " ".join(c.mention for c in (cargo_owner, cargo_adm) if c)
    msg_suporte = await canal_ticket.send(
        content=f"{interaction.user.mention} {mencoes}",
        embed=embed_suporte,
        view=ControlesTicketView(),
        allowed_mentions=discord.AllowedMentions(users=True, roles=True),
    )
    try:
        await msg_suporte.pin()
    except (discord.Forbidden, discord.HTTPException):
        pass

    await interaction.followup.send(
        TX("_criar_canal_ticket_suporte:resposta:ba0910c0", f"✅ Ticket de suporte criado em {canal_ticket.mention}!", ticket=canal_ticket.mention), ephemeral=True
    )


class SelectMotivoSuporte(discord.ui.Select):
    def __init__(self):
        options = CANTINHO.opcoes("motivos")
        super().__init__(
            placeholder=TX("SelectMotivoSuporte.__init__:placeholder:2da51eec", "» . ’▯ . Motivo da abertura *"),
            min_values=1,
            max_values=1,
            options=options,
            custom_id="select_motivo_suporte_damsalette",
        )

    async def callback(self, interaction: discord.Interaction):
        view: FormularioSuporteSelectView = self.view  # type: ignore
        view.motivo_selecionado = self.values[0]
        await interaction.response.edit_message(
            content=TX("SelectMotivoSuporte.callback:resposta:165e481a", f"✨ Motivo selecionado: **{view.motivo_selecionado}**. Agora clique em **Enviar** abaixo!", motivo=view.motivo_selecionado),
            view=view,
        )


class BotaoEnviarSuporte(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label=TX("BotaoEnviarSuporte.__init__:botao:bd2918eb", "Enviar"),
            emoji="✅",
            style=discord.ButtonStyle.success,
            custom_id="btn_enviar_suporte_damsalette",
        )

    async def callback(self, interaction: discord.Interaction):
        view: FormularioSuporteSelectView = self.view  # type: ignore
        if not view.motivo_selecionado:
            await interaction.response.send_message(
                TX("BotaoEnviarSuporte.callback:resposta:423d1074", "❌ Selecione uma opção no menu acima antes de clicar em **Enviar**!"),
                ephemeral=True,
            )
            return
        await _criar_canal_ticket_suporte(interaction, view.motivo_selecionado)


class FormularioSuporteSelectView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=180)
        self.motivo_selecionado: str | None = None
        self.add_item(SelectMotivoSuporte())
        self.add_item(BotaoEnviarSuporte())


class PainelSuporteView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="१⠀﹒⠀Abrir Ticket⠀﹒⠀⨳ᰍ",
        emoji="<:Lunnotar:1571007172035346533>",
        style=discord.ButtonStyle.secondary,
        custom_id="damselette_btn_abrir_suporte",
    )
    async def btn_abrir_suporte(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if await CANTINHO.usar_novo(interaction, "suporte"):
            return
        embed_escolha = discord.Embed(
            description=(
                TX("PainelSuporteView.btn_abrir_suporte:descricao:4479c5c5", ("**» . ’▯ . Motivo da abertura `*`\n\n"
                "🔘 **Suporte geral**\n"
                "-# Opções não citadas abaixo\n\n"
                "🔘 **Denúncias**\n"
                "-# venha com provas.\n\n"
                "🔘 **Parcerias**\n"
                "-# Veja os requisitos.\n\n"
                "🔘 **intermediário/mid**\n"
                "-# não negociei sozinho.\n\n"
                "🔘 **Recompensas**\n"
                "-# Resgatar Sorteio e eventos.**"))
            ),
            color=TXC("PainelSuporteView.btn_abrir_suporte:cor:1", COR_VERMELHO),
        )
        await interaction.response.send_message(
            embed=embed_escolha,
            view=FormularioSuporteSelectView(),
            ephemeral=True,
        )


@bot.tree.command(
    name="suporte",
    description="Envia o painel de suporte com botão para abrir o formulário",
)
@app_commands.describe(canal="Canal opcional para enviar o painel (padrão: canal atual)")
async def cmd_suporte(
    interaction: discord.Interaction,
    canal: discord.TextChannel | None = None,
):
    if not usuario_eh_equipe(interaction):
        await interaction.response.send_message(
            TX("cmd_suporte:resposta:6fb6b9a8", "❌ Apenas a **dona** e a **equipe** podem enviar o painel de `/suporte`."),
            ephemeral=True,
        )
        return

    destino = canal or interaction.channel
    if not isinstance(destino, discord.abc.Messageable):
        await interaction.response.send_message(
            TX("cmd_suporte:resposta:628e8fe0", "❌ Canal inválido para enviar o painel."), ephemeral=True
        )
        return

    if await CANTINHO.mandar_novo(interaction, "suporte", destino):
        return
    await interaction.response.defer(ephemeral=True)
    arquivo_banner = await _baixar_banner_suporte()

    if arquivo_banner:
        await destino.send(
            embed=montar_embed_painel_suporte(usar_anexo=True),
            file=arquivo_banner,
            view=PainelSuporteView(),
        )
    else:
        await destino.send(
            embed=montar_embed_painel_suporte(usar_anexo=False),
            view=PainelSuporteView(),
        )

    mencao = destino.mention if hasattr(destino, "mention") else "o canal atual"
    await interaction.followup.send(
        TX("cmd_suporte:resposta:df2b2564", f"✅ Painel de suporte enviado em {mencao}!", mencao=mencao), ephemeral=True
    )


# ==============================================================================
# 🧮 CALCULADORA (/calculadora)
# ==============================================================================
_CALC_OPS_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.Mod: operator.mod,
    ast.FloorDiv: operator.floordiv,
}
_CALC_OPS_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}


def _calc_parse_numero(texto: str) -> float:
    """Aceita 1500 | 1.500 | 1.500,50 | 32,5 | 2k | 1,5m | R$ 10"""
    t = texto.strip().lower().replace("r$", "").replace("%", "").replace(" ", "")
    mult = 1.0
    if t.endswith("k"):
        mult, t = 1_000.0, t[:-1]
    elif t.endswith("m"):
        mult, t = 1_000_000.0, t[:-1]
    if not t:
        raise ValueError("número vazio")
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif t.count(".") > 1:
        t = t.replace(".", "")
    elif t.count(".") == 1:
        inteiro, frac = t.split(".")
        # "1.500" no Brasil é mil e quinhentos; "32.5" é trinta e dois e meio
        if len(frac) == 3 and inteiro not in ("", "0") and len(inteiro) <= 3:
            t = inteiro + frac
    n = float(t) * mult
    if not math.isfinite(n):
        raise ValueError("número inválido")
    return n


def _calc_fmt(n: float) -> str:
    n = round(n, 4)
    if n == 0:
        n = 0.0
    s = f"{n:,.4f}".rstrip("0").rstrip(".")
    return s.replace(",", "_").replace(".", ",").replace("_", ".")


def _calc_eval_node(node) -> float:
    if isinstance(node, ast.Expression):
        return _calc_eval_node(node.body)
    if (
        isinstance(node, ast.Constant)
        and isinstance(node.value, (int, float))
        and not isinstance(node.value, bool)
    ):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _CALC_OPS_BIN:
        esq = _calc_eval_node(node.left)
        dir_ = _calc_eval_node(node.right)
        if isinstance(node.op, ast.Pow) and abs(dir_) > 64:
            raise ValueError("expoente grande demais")
        res = _CALC_OPS_BIN[type(node.op)](esq, dir_)
        if isinstance(res, complex):
            raise ValueError("resultado inválido")
        return float(res)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _CALC_OPS_UN:
        return float(_CALC_OPS_UN[type(node.op)](_calc_eval_node(node.operand)))
    raise ValueError("expressão inválida")


def _calc_avaliar(expr: str) -> float:
    """Conta livre: (10000*65%)/2+500 | 10k x 3 | 2^10"""
    expr = expr.strip()
    if not expr or len(expr) > 200:
        raise ValueError("expressão vazia ou grande demais")
    expr = expr.replace("×", "*").replace("÷", "/").replace("^", "**")
    expr = re.sub(r"(?<=[\d\)kKmM])\s*[xX]\s*(?=[\d\(])", "*", expr)
    expr = re.sub(r"(\d[\d.,]*)\s*%", r"(\1/100)", expr)
    expr = re.sub(
        r"\d[\d.,]*[kKmM]?", lambda m: repr(_calc_parse_numero(m.group(0))), expr
    )
    resultado = _calc_eval_node(ast.parse(expr, mode="eval"))
    if not math.isfinite(resultado):
        raise ValueError("resultado inválido")
    return resultado


@bot.tree.command(
    name="calculadora",
    description="Calculadora: valor com %, vezes, dividir, soma e subtração (ou uma conta livre)",
)
@app_commands.describe(
    valor="Valor base (ex: 10000, 1.500,50, 2k)",
    porcentagem="Porcentagem do valor (ex: 65 = 65%)",
    vezes="Multiplica por... (ex: 3)",
    dividir="Divide por... (ex: 2)",
    soma="Soma ao resultado (ex: 500)",
    subtrair="Subtrai do resultado (ex: 200)",
    expressao="Conta livre, ignora os outros campos (ex: (10000*65%)/2+500)",
)
async def cmd_calculadora(
    interaction: discord.Interaction,
    valor: str | None = None,
    porcentagem: str | None = None,
    vezes: str | None = None,
    dividir: str | None = None,
    soma: str | None = None,
    subtrair: str | None = None,
    expressao: str | None = None,
):
    try:
        passos: list[str] = []
        equivale: float | None = None
        restante: float | None = None

        if expressao:
            atual = _calc_avaliar(expressao)
            passos.append(f"Conta: `{expressao.strip()[:150]}`")
        else:
            if not valor:
                await interaction.response.send_message(
                    TX("cmd_calculadora:resposta:899fdc46", "❌ Informe o `valor` (ou use o campo `expressao`)."), ephemeral=True
                )
                return
            base = _calc_parse_numero(valor)
            atual = base
            passos.append(f"Valor: `{_calc_fmt(base)}`")
            pct_ef: float | None = None

            if porcentagem:
                pct = _calc_parse_numero(porcentagem)
                atual = atual * pct / 100
                pct_ef = pct
                passos.append(f"{_calc_fmt(pct)}% do valor = `{_calc_fmt(atual)}`")
            if vezes:
                v = _calc_parse_numero(vezes)
                atual *= v
                if pct_ef is not None:
                    pct_ef *= v
                passos.append(f"× {_calc_fmt(v)} = `{_calc_fmt(atual)}`")
            if dividir:
                d = _calc_parse_numero(dividir)
                if d == 0:
                    await interaction.response.send_message(
                        TX("cmd_calculadora:resposta:cdf98632", "❌ Não dá pra dividir por zero."), ephemeral=True
                    )
                    return
                atual /= d
                if pct_ef is not None:
                    pct_ef /= d
                passos.append(f"÷ {_calc_fmt(d)} = `{_calc_fmt(atual)}`")
            if soma:
                s = _calc_parse_numero(soma)
                atual += s
                pct_ef = None
                passos.append(f"+ {_calc_fmt(s)} = `{_calc_fmt(atual)}`")
            if subtrair:
                sub = _calc_parse_numero(subtrair)
                atual -= sub
                pct_ef = None
                passos.append(f"− {_calc_fmt(sub)} = `{_calc_fmt(atual)}`")

            if pct_ef is not None and (vezes or dividir):
                equivale = pct_ef
            if porcentagem and pct_ef is not None:
                restante = base - atual
    except ZeroDivisionError:
        await interaction.response.send_message(
            TX("cmd_calculadora:resposta:cdf98632", "❌ Não dá pra dividir por zero."), ephemeral=True
        )
        return
    except (ValueError, SyntaxError, OverflowError, TypeError):
        await interaction.response.send_message(
            TX("cmd_calculadora:resposta:6c4c07a7", "❌ Não entendi algum número ou a conta. Exemplos: `10000`, `1.500,50`, `32,5`, `2k`."),
            ephemeral=True,
        )
        return

    linhas = [
        TX("cmd_calculadora:descricao:393aec67", "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀CAL__CULA__DORA⠀﹒<:__:1529714692522639440>"),
        *[f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{p}" for p in passos],
        "",
        TX("cmd_calculadora:descricao:4ea47dc7", "`01`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Resultado:"),
        TX("cmd_calculadora:descricao:3e209fc6", f"-# ꣑९⠀﹒⠀↷⠀﹒⠀`{_calc_fmt(atual)}`", atual=_calc_fmt(atual)),
    ]
    if equivale is not None:
        linhas += [
            TX("cmd_calculadora:descricao:a2903585", "`02`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Equivale a:"),
            TX("cmd_calculadora:descricao:eaedbc46", f"-# ꣑९⠀﹒⠀↷⠀﹒⠀`{_calc_fmt(equivale)}%` do valor", equivale=_calc_fmt(equivale)),
        ]
    if restante is not None:
        linhas += [
            TX("cmd_calculadora:descricao:86323218", "`03`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Restante (valor − resultado):"),
            TX("cmd_calculadora:descricao:1d31372e", f"-# ꣑९⠀﹒⠀↷⠀﹒⠀`{_calc_fmt(restante)}`", restante=_calc_fmt(restante)),
        ]
    linhas += [
        TX("cmd_calculadora:descricao:70dd66df", "︶͏⏝︶͏⏝︶͏⏝︶⏝︶"),
        TX("cmd_calculadora:descricao:71d8f5d9", "   ⠀⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**"),
    ]
    embed = discord.Embed(description="\n".join(linhas), color=TXC("cmd_calculadora:cor:1", COR_VERMELHO))
    embed.set_footer(text=TX("cmd_calculadora:rodape:5eedf285", "Boo Tao Services • Calculadora"))
    await interaction.response.send_message(embed=embed)


# ==============================================================================
# 📨 SISTEMA DE CONVITES (posta nos logs quem entrou e por qual convite)
# ==============================================================================
_CONVITES_CACHE: dict[int, dict[str, dict]] = {}


async def _atualizar_cache_convites(guild: discord.Guild) -> dict[str, dict] | None:
    try:
        convites = await guild.invites()
    except (discord.Forbidden, discord.HTTPException) as e:
        print(
            f"[Convites] Não consegui listar os convites de {guild.id} "
            f"(o bot precisa de 'Gerenciar Servidor'): {e}"
        )
        return None
    novo = {
        c.code: {
            "usos": c.uses or 0,
            "autor_id": c.inviter.id if c.inviter else None,
            "deletado_em": None,
        }
        for c in convites
    }
    _CONVITES_CACHE[guild.id] = novo
    return novo


def _identificar_convite(
    antigos: dict[str, dict], novos: dict[str, dict]
) -> tuple[str | None, dict | None, list[str]]:
    usados = [
        code
        for code, info in novos.items()
        if info["usos"] > antigos.get(code, {}).get("usos", 0)
    ]
    if len(usados) == 1:
        return usados[0], novos[usados[0]], []
    if len(usados) > 1:
        return None, None, usados

    # Convite de uso limitado some da lista assim que é consumido
    agora = time.monotonic()
    sumidos = [
        code
        for code, info in antigos.items()
        if code not in novos
        and (info.get("deletado_em") is None or agora - info["deletado_em"] < 15)
    ]
    if len(sumidos) == 1:
        info = dict(antigos[sumidos[0]])
        info["usos"] = info["usos"] + 1
        return sumidos[0], info, []
    return None, None, sumidos


async def _postar_log_convite(guild: discord.Guild, embed: discord.Embed):
    if not ID_CANAL_LOGS:
        return
    canal_logs = guild.get_channel(ID_CANAL_LOGS)
    if canal_logs is None:
        try:
            canal_logs = await guild.fetch_channel(ID_CANAL_LOGS)
        except Exception:
            canal_logs = None
    if not isinstance(canal_logs, discord.TextChannel):
        return
    try:
        await canal_logs.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, discord.HTTPException) as e:
        print(f"[Convites] Erro ao postar no canal de logs: {e}")


def _embed_log_convite(titulo: str, linhas: list[tuple[str, str]]) -> discord.Embed:
    corpo = [TX("_embed_log_convite:descricao:6d384b2e", f"**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀{titulo}⠀﹒<:__:1529714692522639440>", titulo=titulo)]
    for i, (rotulo, valor) in enumerate(linhas, start=1):
        corpo.append(TX("_embed_log_convite:descricao:5e18d010", f"`0{i}`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀{rotulo}:", numero=i, rotulo=rotulo))
        corpo.append(TX("_embed_log_convite:descricao:bdf13ec8", f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{valor}", valor=valor))
    corpo.append(TX("_embed_log_convite:descricao:70dd66df", "︶͏⏝︶͏⏝︶͏⏝︶⏝︶"))
    corpo.append(TX("_embed_log_convite:descricao:71d8f5d9", "   ⠀⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**"))
    emb = discord.Embed(description="\n".join(corpo), color=TXC("_embed_log_convite:cor:1", COR_VERMELHO))
    emb.set_footer(text=TX("_embed_log_convite:rodape:2f543520", "Boo Tao Services • Convites"))
    return emb


@bot.listen("on_invite_create")
async def _convite_criado(invite: discord.Invite):
    if not invite.guild:
        return
    _CONVITES_CACHE.setdefault(invite.guild.id, {})[invite.code] = {
        "usos": invite.uses or 0,
        "autor_id": invite.inviter.id if invite.inviter else None,
        "deletado_em": None,
    }
    guild = bot.get_guild(invite.guild.id)
    if not guild:
        return
    autor = f"<@{invite.inviter.id}> (`{invite.inviter.id}`)" if invite.inviter else "Desconhecido"
    canal = f"<#{invite.channel.id}>" if invite.channel else "—"
    limite = f"`{invite.max_uses}` uso(s)" if invite.max_uses else "ilimitado"
    expira = (
        discord.utils.format_dt(invite.expires_at, "R") if invite.expires_at else "nunca"
    )
    await _postar_log_convite(
        guild,
        _embed_log_convite(
            "CONVITE CRIADO",
            [
                ("Criado por", autor),
                ("Convite", f"`{invite.code}` • canal {canal}"),
                ("Limite de usos", limite),
                ("Expira", expira),
            ],
        ),
    )


@bot.listen("on_invite_delete")
async def _convite_deletado(invite: discord.Invite):
    if not invite.guild:
        return
    info = _CONVITES_CACHE.get(invite.guild.id, {}).get(invite.code)
    autor_txt = "Desconhecido"
    usos_txt = "—"
    if info is not None:
        info["deletado_em"] = time.monotonic()
        if info.get("autor_id"):
            autor_txt = f"<@{info['autor_id']}> (`{info['autor_id']}`)"
        usos_txt = f"`{info['usos']}` uso(s)"
    guild = bot.get_guild(invite.guild.id)
    if not guild:
        return
    await _postar_log_convite(
        guild,
        _embed_log_convite(
            "CONVITE REMOVIDO",
            [
                ("Convite", f"`{invite.code}`"),
                ("Criado por", autor_txt),
                ("Usos registrados", usos_txt),
            ],
        ),
    )


@bot.listen("on_member_join")
async def _log_convite_membro(member: discord.Member):
    guild = member.guild
    antigos = _CONVITES_CACHE.get(guild.id)
    novos = await _atualizar_cache_convites(guild)

    code = info = None
    candidatos: list[str] = []
    if antigos is not None and novos is not None:
        code, info, candidatos = _identificar_convite(antigos, novos)

    if not ID_CANAL_LOGS:
        return
    canal_logs = guild.get_channel(ID_CANAL_LOGS)
    if canal_logs is None:
        try:
            canal_logs = await guild.fetch_channel(ID_CANAL_LOGS)
        except Exception:
            canal_logs = None
    if not isinstance(canal_logs, discord.TextChannel):
        return

    if member.bot:
        convidado_por = "🤖 Bot adicionado ao servidor"
        convite_txt = "—"
    elif code and info:
        autor = f"<@{info['autor_id']}> (`{info['autor_id']}`)" if info["autor_id"] else "Desconhecido"
        convidado_por = autor
        convite_txt = f"`{code}` • `{info['usos']}` uso(s)"
    elif candidatos:
        convidado_por = "Não consegui identificar com certeza"
        convite_txt = "Possíveis: " + ", ".join(f"`{c}`" for c in candidatos[:5])
    else:
        convidado_por = "Não consegui identificar"
        convite_txt = "Pode ser link personalizado, convite expirado ou falta de permissão"

    embed = discord.Embed(
        description=(
            TX("_log_convite_membro:descricao:283a91f7", (f"**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀LOG DE CONVITE⠀﹒<:__:1529714692522639440>\n"
            f"`01`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Membro:\n"
            f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{member.mention} (`{member.id}`)\n"
            f"`02`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Convidado por:\n"
            f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{convidado_por}\n"
            f"`03`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Convite:\n"
            f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{convite_txt}\n"
            f"`04`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Conta criada:\n"
            f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{discord.utils.format_dt(member.created_at, 'R')}\n"
            f"︶͏⏝︶͏⏝︶͏⏝︶⏝︶\n"
            f"   ⠀⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**"), membro=member.mention, member_id=member.id, convidado_por=convidado_por, convite=convite_txt, tempo=discord.utils.format_dt(member.created_at, 'R'))
        ),
        color=TXC("_log_convite_membro:cor:1", COR_VERMELHO),
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text=TX("_log_convite_membro:rodape:45680aa5", f"Boo Tao Services • Membros: {guild.member_count}", membros=guild.member_count))
    try:
        await canal_logs.send(embed=embed, allowed_mentions=discord.AllowedMentions.none())
    except (discord.Forbidden, discord.HTTPException) as e:
        print(f"[Convites] Erro ao postar no canal de logs: {e}")


# ==============================================================================
# 🧩 /json — CRIA MENSAGEM (EMBEDS + BOTÕES DE LINK) A PARTIR DE UM JSON
# ==============================================================================
def _json_emoji(valor) -> discord.PartialEmoji | None:
    if not valor:
        return None
    if isinstance(valor, str):
        return discord.PartialEmoji.from_str(valor)
    if isinstance(valor, dict):
        nome = valor.get("name")
        eid = valor.get("id")
        if eid:
            return discord.PartialEmoji(
                name=nome or "emoji", id=int(eid), animated=bool(valor.get("animated"))
            )
        if nome:
            return discord.PartialEmoji(name=nome)
    return None


def _json_montar(dados) -> tuple[str | None, list[discord.Embed], discord.ui.View | None, list[str]]:
    avisos: list[str] = []
    if isinstance(dados, list):
        dados = {"embeds": dados}
    if not isinstance(dados, dict):
        raise ValueError("O JSON precisa ser um objeto { ... }.")

    conteudo = dados.get("content") or None

    embeds: list[discord.Embed] = []
    lista_embeds = dados.get("embeds") or []
    if len(lista_embeds) > 10:
        avisos.append("Só os 10 primeiros embeds foram enviados (limite do Discord).")
    for i, e in enumerate(lista_embeds[:10], start=1):
        if not isinstance(e, dict):
            raise ValueError(f"O embed {i} está inválido.")
        embeds.append(discord.Embed.from_dict(e))

    view: discord.ui.View | None = None
    for idx, linha in enumerate((dados.get("components") or [])[:5]):
        if not isinstance(linha, dict):
            continue
        for comp in (linha.get("components") or [])[:5]:
            if not isinstance(comp, dict) or comp.get("type") != 2:
                continue
            url = comp.get("url")
            label = comp.get("label")
            emoji = _json_emoji(comp.get("emoji"))
            if comp.get("style") == 5 and url and (label or emoji):
                if view is None:
                    view = discord.ui.View(timeout=None)
                view.add_item(
                    discord.ui.Button(
                        style=discord.ButtonStyle.link,
                        label=label,
                        url=url,
                        emoji=emoji,
                        row=idx,
                    )
                )
            else:
                nome = label or comp.get("custom_id") or "?"
                avisos.append(
                    f"Botão `{str(nome)[:40]}` ignorado (só botões de link funcionam)."
                )
    return conteudo, embeds, view, avisos


async def _json_enviar(
    interaction: discord.Interaction, texto: str, destino: discord.abc.Messageable
):
    await interaction.response.defer(ephemeral=True)
    try:
        dados = json.loads(texto)
    except json.JSONDecodeError as e:
        await interaction.followup.send(
            TX("_json_enviar:resposta:38f0bcfa", f"❌ JSON inválido: {e.msg} (linha {e.lineno}, coluna {e.colno}).", erro=e.msg, linha=e.lineno, coluna=e.colno),
            ephemeral=True,
        )
        return

    try:
        conteudo, embeds, view, avisos = _json_montar(dados)
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        await interaction.followup.send(TX("_json_enviar:resposta:5396c97c", f"❌ Não consegui montar a mensagem: {e}", erro=e), ephemeral=True)
        return

    if not conteudo and not embeds:
        await interaction.followup.send(
            TX("_json_enviar:resposta:75ad3ed6", "❌ O JSON não tem `content` nem `embeds` para enviar."), ephemeral=True
        )
        return

    try:
        await destino.send(content=conteudo, embeds=embeds, view=view)
    except discord.Forbidden:
        await interaction.followup.send(
            TX("_json_enviar:resposta:148d1161", "❌ Não tenho permissão para enviar nesse canal."), ephemeral=True
        )
        return
    except discord.HTTPException as e:
        await interaction.followup.send(
            TX("_json_enviar:resposta:c08a23f0", f"❌ O Discord recusou a mensagem: {str(e.text)[:400]}", trecho=str(e.text)[:400]), ephemeral=True
        )
        return

    mencao = destino.mention if hasattr(destino, "mention") else "o canal"
    resposta = TX("_json_enviar:resposta:419cb604", f"✅ Mensagem enviada em {mencao}!", mencao=mencao)
    if avisos:
        resposta += "\n" + "\n".join(TX("_json_enviar:resposta:656bb953", f"⚠️ {a}", aviso=a) for a in avisos[:5])
    await interaction.followup.send(resposta, ephemeral=True)


class JsonEmbedModal(discord.ui.Modal):
    def __init__(self, destino: discord.abc.Messageable):
        super().__init__(title=TX("JsonEmbedModal.__init__:janela:fdb98142", "Criar mensagem via JSON"))
        self.destino = destino
        self.json_texto = discord.ui.TextInput(
            label=TX("JsonEmbedModal.__init__:campo:0ba0a599", "JSON (embeds / components)"),
            style=discord.TextStyle.paragraph,
            placeholder=TX("JsonEmbedModal.__init__:dica:aef12b20", '{"embeds":[{"description":"oi","color":14173432}]}'),
            required=True,
            max_length=4000,
        )
        self.add_item(self.json_texto)

    async def on_submit(self, interaction: discord.Interaction):
        await _json_enviar(interaction, self.json_texto.value, self.destino)


@bot.tree.command(
    name="json",
    description="Cria uma mensagem com embeds e botões de link a partir de um JSON",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(
    canal="Canal onde enviar (padrão: canal atual)",
    arquivo="Arquivo .json (use se o JSON passar de 4000 caracteres)",
)
async def cmd_json(
    interaction: discord.Interaction,
    canal: discord.TextChannel | None = None,
    arquivo: discord.Attachment | None = None,
):
    destino = canal or interaction.channel
    if not isinstance(destino, discord.abc.Messageable):
        await interaction.response.send_message(TX("cmd_json:resposta:2df4be00", "❌ Canal inválido."), ephemeral=True)
        return

    if arquivo is not None:
        if arquivo.size > 300_000:
            await interaction.response.send_message(
                TX("cmd_json:resposta:5fd1e988", "❌ Arquivo grande demais (máx. 300 KB)."), ephemeral=True
            )
            return
        texto = (await arquivo.read()).decode("utf-8-sig", errors="replace")
        await _json_enviar(interaction, texto, destino)
        return

    await interaction.response.send_modal(JsonEmbedModal(destino))


# ==============================================================================
# 🎨 CORES (painel com menu para escolher o cargo de cor)
#    /cores            -> envia o painel
#    /criar_cor        -> cria o cargo de cor e já coloca no painel
#    /editarpainel_cor -> adiciona / atualiza / remove cores e atualiza o painel
# ==============================================================================
# Cores iniciais (usadas só na 1ª vez, para popular o banco). Depois disso,
# a lista oficial fica salva no banco (tabela cores_cargos).
CARGOS_CORES_PADRAO: list[tuple[int, str]] = []  # começa sem cores: use /criar_cor

EMOJIS_CORES_PADRAO: dict[str, str] = {}

# Listas "vivas": são recarregadas do banco por init_db_cores()
CARGOS_CORES: list[tuple[int, str]] = list(CARGOS_CORES_PADRAO)
EMOJIS_CORES: dict[str, str] = dict(EMOJIS_CORES_PADRAO)

MAX_CORES_MENU = 25  # limite do Discord para opções de um menu
GRUPOS_CORES = (1, 2, 3)  # cada grupo é um embed com o próprio menu
MAX_CORES = MAX_CORES_MENU * len(GRUPOS_CORES)
GRUPO_DA_COR: dict[int, int] = {}  # cargo -> grupo


def cores_do_grupo(grupo: int) -> list[tuple[int, str]]:
    return [(i, nome) for i, nome in CARGOS_CORES if GRUPO_DA_COR.get(i, 1) == grupo][:MAX_CORES_MENU]


def grupo_com_vaga(pedido: int = 0) -> int:
    """Grupo pedido, ou o primeiro com espaço."""
    if pedido in GRUPOS_CORES:
        if len(cores_do_grupo(pedido)) >= MAX_CORES_MENU:
            raise ValueError(f"O embed Cores {pedido} já tem {MAX_CORES_MENU} cores. Escolha outro.")
        return pedido
    livre = next((g for g in GRUPOS_CORES if len(cores_do_grupo(g)) < MAX_CORES_MENU), 0)
    if not livre:
        raise ValueError(f"O painel já tem {MAX_CORES} cores, que é o máximo. Tire alguma antes.")
    return livre


DESCRICAO_CORES_1 = modelo_texto_1(
    "CORES",
    "NOME",
    "Dê vida ao seu nome: escolha sua cor.",
    "AVISO: para trocar, desmarque a caixinha selecionada anteriormente.",
)

# ------------------------------------------------------------------------------
# Banco de dados das cores / painéis
# ------------------------------------------------------------------------------
async def init_db_cores():
    """Cria as tabelas, popula com as cores iniciais (1ª vez) e recarrega as listas."""
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS cores_cargos (
                cargo_id INTEGER PRIMARY KEY,
                nome TEXT NOT NULL,
                emoji TEXT NOT NULL,
                ordem INTEGER NOT NULL
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS cores_paineis (
                message_id INTEGER PRIMARY KEY,
                channel_id INTEGER NOT NULL
            )
            """
        )
        cur = await db.execute("PRAGMA table_info(cores_cargos)")
        if "grupo" not in {c[1] for c in await cur.fetchall()}:
            await db.execute("ALTER TABLE cores_cargos ADD COLUMN grupo INTEGER NOT NULL DEFAULT 1")
        cur = await db.execute("SELECT COUNT(*) FROM cores_cargos")
        (total,) = await cur.fetchone()
        if total == 0:
            for ordem, (cargo_id, nome) in enumerate(CARGOS_CORES_PADRAO):
                await db.execute(
                    "INSERT OR IGNORE INTO cores_cargos (cargo_id, nome, emoji, ordem) "
                    "VALUES (?, ?, ?, ?)",
                    (cargo_id, nome, EMOJIS_CORES_PADRAO.get(nome, "✿"), ordem),
                )
        await db.commit()
        cur = await db.execute(
            "SELECT cargo_id, nome, emoji, grupo FROM cores_cargos ORDER BY ordem, cargo_id"
        )
        rows = await cur.fetchall()

    CARGOS_CORES[:] = [(r[0], r[1]) for r in rows]
    EMOJIS_CORES.clear()
    EMOJIS_CORES.update({r[1]: r[2] for r in rows})
    GRUPO_DA_COR.clear()
    GRUPO_DA_COR.update({r[0]: r[3] for r in rows})


async def salvar_cor_db(cargo_id: int, nome: str, emoji: str, grupo: int = 1):
    async with aiosqlite.connect(DB_LOJA) as db:
        cur = await db.execute(
            "SELECT 1 FROM cores_cargos WHERE cargo_id = ?", (cargo_id,)
        )
        if await cur.fetchone():
            await db.execute(
                "UPDATE cores_cargos SET nome = ?, emoji = ? WHERE cargo_id = ?",
                (nome, emoji, cargo_id),
            )
        else:
            cur = await db.execute(
                "SELECT COALESCE(MAX(ordem), -1) + 1 FROM cores_cargos"
            )
            (ordem,) = await cur.fetchone()
            await db.execute(
                "INSERT INTO cores_cargos (cargo_id, nome, emoji, ordem, grupo) "
                "VALUES (?, ?, ?, ?, ?)",
                (cargo_id, nome, emoji, ordem, grupo),
            )
        await db.commit()
    await init_db_cores()


async def remover_cor_db(cargo_id: int):
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute("DELETE FROM cores_cargos WHERE cargo_id = ?", (cargo_id,))
        await db.commit()
    await init_db_cores()


async def salvar_painel_cores(message_id: int, channel_id: int):
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            "INSERT OR REPLACE INTO cores_paineis (message_id, channel_id) VALUES (?, ?)",
            (message_id, channel_id),
        )
        await db.commit()


async def remover_painel_cores(message_id: int):
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            "DELETE FROM cores_paineis WHERE message_id = ?", (message_id,)
        )
        await db.commit()


async def listar_paineis_cores() -> list[tuple[int, int]]:
    async with aiosqlite.connect(DB_LOJA) as db:
        cur = await db.execute("SELECT message_id, channel_id FROM cores_paineis")
        return [(r[0], r[1]) for r in await cur.fetchall()]


def _cargo_existe_em_algum_servidor(cargo_id: int) -> bool:
    return any(g.get_role(cargo_id) is not None for g in bot.guilds)


async def limpar_cores_orfas() -> int:
    """Remove do painel as cores cujo cargo não existe mais (apagado manualmente)."""
    if not bot.guilds:
        return 0  # cache ainda não carregou: não arrisca apagar nada
    # Pergunta direto ao Discord (não depende do cache)
    ids_existentes: set[int] = set()
    for g in bot.guilds:
        try:
            ids_existentes.update(r.id for r in await g.fetch_roles())
        except discord.HTTPException:
            return 0  # não conseguiu confirmar: não apaga nada
    removidas = 0
    for cargo_id, _ in list(CARGOS_CORES):
        if cargo_id not in ids_existentes:
            await remover_cor_db(cargo_id)
            removidas += 1
    return removidas


@bot.tree.command(
    name="limpar_cores",
    description="Remove do painel /cores as cores cujo cargo foi apagado",
)
@app_commands.default_permissions(administrator=True)
async def cmd_limpar_cores(interaction: discord.Interaction):
    await interaction.response.defer(ephemeral=True)
    removidas = await limpar_cores_orfas()
    ok, falhas = await atualizar_paineis_cores()
    texto = TX("cmd_limpar_cores:resposta:7f912d9e", f"🧹 {removidas} cor(es) com cargo apagado removida(s).\n", removidas=removidas)
    texto += TX("cmd_limpar_cores:resposta:ddb32d36", f"✅ {ok} painel(is) atualizado(s).", feitos=ok)
    if falhas:
        texto += TX("cmd_limpar_cores:resposta:afd4a8e9", f"\n⚠️ {falhas} painel(is) não consegui atualizar.", falhas=falhas)
    texto += TX("cmd_limpar_cores:resposta:26053c82", f"\n📊 Cores no menu: {len(CARGOS_CORES)}/{MAX_CORES}", cargos_cores=len(CARGOS_CORES))
    await interaction.followup.send(texto, ephemeral=True)


@bot.listen("on_guild_role_delete")
async def _cor_cargo_apagado(role: discord.Role):
    if any(cid == role.id for cid, _ in CARGOS_CORES):
        await remover_cor_db(role.id)
        await atualizar_paineis_cores()


_cores_limpas_no_inicio = False


@bot.listen("on_ready")
async def _limpar_cores_ao_ligar():
    global _cores_limpas_no_inicio
    if _cores_limpas_no_inicio:
        return
    _cores_limpas_no_inicio = True
    try:
        if await limpar_cores_orfas():
            await atualizar_paineis_cores()
    except Exception as e:
        print(f"[Cores] Erro ao limpar cores órfãs: {e}")


async def atualizar_paineis_cores() -> tuple[int, int]:
    """Re-edita todos os painéis de cores salvos. Retorna (atualizados, falhas)."""
    ok = 0
    falhas = 0
    await limpar_cores_orfas()  # tira do painel cargos que foram apagados à mão
    for message_id, channel_id in await listar_paineis_cores():
        try:
            canal = bot.get_channel(channel_id) or await bot.fetch_channel(channel_id)
            msg = await canal.fetch_message(message_id)
            await msg.edit(embeds=montar_embeds_cores(), view=CoresView())
            ok += 1
        except (discord.NotFound, discord.Forbidden):
            # painel apagado / sem acesso: para de acompanhar
            await remover_painel_cores(message_id)
            falhas += 1
        except discord.HTTPException:
            falhas += 1
    return ok, falhas


# ------------------------------------------------------------------------------
# Helpers de formatação
# ------------------------------------------------------------------------------
def nome_padrao_cor(nome: str) -> str:
    emoji = EMOJIS_CORES.get(nome, "✿")
    return f"❜{emoji}⠀﹒{nome}﹒⠀꣑𓍢"


def nome_cargo_cor(emoji: str, nome: str) -> str:
    """Nome do cargo criado pelo /criar_cor: ✿१⠀﹒(emoji)⠀﹒(nome)⠀﹒⩇⩇"""
    return f"✿१⠀﹒{emoji}⠀﹒{nome}⠀﹒⩇⩇"


def nome_de_cargo_cor(nome_cargo: str) -> str | None:
    """Extrai o (nome) de um cargo no formato do /criar_cor, se bater."""
    m = re.fullmatch(r"✿१⠀﹒.+?⠀﹒(.+?)⠀﹒⩇⩇", nome_cargo)
    return m.group(1).strip() if m else None


def parse_cor_hex(texto: str) -> discord.Colour | None:
    t = texto.strip().lstrip("#")
    if re.fullmatch(r"[0-9a-fA-F]{3}", t):
        t = "".join(c * 2 for c in t)
    if re.fullmatch(r"[0-9a-fA-F]{6}", t):
        return discord.Colour(int(t, 16))
    return None


def emoji_valido(emoji: str) -> bool:
    emoji = emoji.strip()
    if not emoji or len(emoji) > 8:
        return False
    # emoji customizado (<:nome:id>) não funciona em nome de cargo nem no menu
    if re.search(r"<a?:\w+:\d+>", emoji) or emoji.startswith(":"):
        return False
    return True


# ------------------------------------------------------------------------------
# Menu / view do painel
# ------------------------------------------------------------------------------
# O painel: um texto em cima e três embeds de cores. Dá para mudar no site, em Cantinho Boo > Cores.
LINHA_COR_PADRAO = "*❜*<:v_lacinho:1580280717093503148> ⠀﹒⠀{cor}"
MENUS_PADRAO = ["✿ ﹒ escolha a cor do seu nome", "✿ ﹒ mais cores", "✿ ﹒ mais cores ainda"]
CORES_PADRAO = [
    {"cor": "#e62e2e", "descricao": DESCRICAO_CORES_1},
    {"cor": "#e62e2e", "descricao": "{cores}"},
    {"cor": "#e62e2e", "descricao": "{cores}"},
    {"cor": "#e62e2e", "descricao": "{cores}"},
]


def texto_do_menu(grupo: int) -> str:
    textos = CANTINHO.secao("cores").get("menus") or []
    texto = textos[grupo - 1].strip() if len(textos) >= grupo else ""
    return (texto or MENUS_PADRAO[grupo - 1])[:150]


def _textos_cores(cfg: dict) -> list[dict]:
    salvos = cfg.get("embeds") or []
    if len(salvos) == 4:
        return salvos
    textos = list(CORES_PADRAO)
    if salvos:  # salvo antes de existirem os três grupos
        textos[0] = salvos[0]
        if len(salvos) > 1 and "{cores}" in (salvos[1].get("descricao") or ""):
            textos[1] = salvos[1]
    return textos


def montar_embeds_cores() -> list[discord.Embed]:
    cfg = CANTINHO.secao("cores")
    textos = _textos_cores(cfg)
    guild = CANTINHO.guild()
    servidor = guild.name if guild else NOME_LOJA

    def montar_tudo(linha: str) -> list[discord.Embed]:
        embeds = CANTINHO.embeds(textos[:1], {"servidor": servidor})
        for grupo in GRUPOS_CORES:
            lista = "\n".join(linha.replace("{cor}", f"<@&{i}>") for i, _ in cores_do_grupo(grupo))
            if lista:
                embeds += CANTINHO.embeds([textos[grupo]], {"cores": lista, "servidor": servidor})
        return embeds

    embeds = montar_tudo(cfg.get("linha") or LINHA_COR_PADRAO)
    if sum(len(e) for e in embeds) > 6000:
        embeds = montar_tudo("{cor}")  # muitas cores: sem enfeite, para caber no limite do Discord
    # o Discord recusa mensagem sem nenhum embed
    return embeds or CANTINHO.embeds(CORES_PADRAO[:1], {"servidor": servidor})


async def criar_cargo_cor(
    guild: discord.Guild, nome: str, emoji: str, cor: str, no_painel: bool, quem: str, grupo: int = 0
) -> discord.Role:
    """Cria o cargo e já coloca no menu. ValueError traz o aviso para mostrar."""
    nome, emoji, cor_obj = nome.strip().lower(), emoji.strip(), parse_cor_hex(cor)
    if not nome or len(nome) > 40:
        raise ValueError("O nome precisa ter entre 1 e 40 caracteres.")
    if not emoji_valido(emoji):
        raise ValueError("Use um emoji normal (ex: 🍑). Emoji de servidor não funciona em nome de cargo nem no menu.")
    if cor_obj is None:
        raise ValueError("Cor inválida. Use um hex como `#FFB38A`.")
    if any(n.lower() == nome for _, n in CARGOS_CORES):
        raise ValueError(f"Já existe uma cor chamada {nome} no painel.")
    if no_painel:
        grupo = grupo_com_vaga(grupo)
    cargo = await guild.create_role(
        name=nome_cargo_cor(emoji, nome), colour=cor_obj, permissions=discord.Permissions.none(),
        reason=f"Cor criada por {quem}",
    )
    # tenta deixar o cargo novo na mesma altura dos outros cargos de cor
    ref = next((r for r in (guild.get_role(i) for i, _ in reversed(CARGOS_CORES)) if r), None)
    if ref:
        try:
            await cargo.edit(position=ref.position, reason="Cores: posição")
        except discord.HTTPException:
            pass
    if no_painel:
        await salvar_cor_db(cargo.id, nome, emoji, grupo)
    return cargo


def _lista_cores_site(guild: discord.Guild) -> list[dict]:
    return [
        {"id": str(i), "nome": nome, "emoji": EMOJIS_CORES.get(nome, "✿"), "grupo": GRUPO_DA_COR.get(i, 1), "hex": str(r.color) if (r := guild.get_role(i)) else ""}
        for i, nome in CARGOS_CORES
    ]


async def _acao_cores_site(guild: discord.Guild, a: dict) -> str:
    """Botões da página Cores do site."""
    if a["fazer"] == "publicar":
        canal = guild.get_channel(int(a.get("canal") or 0))
        if not isinstance(canal, discord.TextChannel):
            raise ValueError("Canal não encontrado.")
        if not CARGOS_CORES:
            raise ValueError("Crie pelo menos uma cor antes de mandar o painel.")
        msg = await canal.send(embeds=montar_embeds_cores(), view=CoresView())
        await salvar_painel_cores(msg.id, msg.channel.id)
        return msg.jump_url
    if a["fazer"] == "criar":
        await criar_cargo_cor(guild, a["nome"], a["emoji"], a["cor"], True, "site", int(a.get("grupo") or 0))
    elif a["fazer"] == "remover":
        await remover_cor_db(int(a.get("cargo") or 0))
    await atualizar_paineis_cores()
    return ""


class CoresSelect(discord.ui.Select):
    def __init__(self, grupo: int = 1):
        options = [
            discord.SelectOption(
                label=nome_padrao_cor(nome),
                value=str(cargo_id),
            )
            for cargo_id, nome in cores_do_grupo(grupo)
        ]
        if not options:  # o Discord não aceita menu vazio
            options = [discord.SelectOption(label=TX("CoresSelect.__init__:opcao:1cc9be92", "Nenhuma cor criada ainda"), value="0")]
        super().__init__(
            placeholder=texto_do_menu(grupo),
            min_values=1,
            max_values=1,
            options=options,
            # o primeiro mantém o nome antigo para os painéis já enviados continuarem funcionando
            custom_id="select_cores_damselette" if grupo == 1 else f"select_cores_boo_{grupo}",
        )

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        membro = interaction.user
        if not guild or not isinstance(membro, discord.Member):
            await interaction.response.send_message(
                TX("CoresSelect.callback:resposta:7ebca420", "❌ Só funciona dentro do servidor."), ephemeral=True
            )
            return

        cargo = guild.get_role(int(self.values[0]))
        if cargo is None or self.values[0] == "0":
            await interaction.response.send_message(
                TX("CoresSelect.callback:resposta:c5e49d93", "❌ Esse cargo de cor não existe mais."), ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        ids_cores = {cargo_id for cargo_id, _ in CARGOS_CORES}
        outras = [r for r in membro.roles if r.id in ids_cores and r.id != cargo.id]
        try:
            if cargo in membro.roles:
                await membro.remove_roles(cargo, reason="Cores: removeu a cor")
                aviso = TX("CoresSelect.callback:resposta:23af4980", f"🗑️ Cor {cargo.mention} removida.", cargo=cargo.mention)
            else:
                if outras:
                    await membro.remove_roles(*outras, reason="Cores: trocou de cor")
                await membro.add_roles(cargo, reason="Cores: escolheu a cor")
                aviso = TX("CoresSelect.callback:resposta:1ddad640", f"✨ Cor {cargo.mention} aplicada!", cargo=cargo.mention)
        except discord.Forbidden:
            aviso = (
                TX("CoresSelect.callback:resposta:fb50a7f9", ("❌ Não tenho permissão para mexer nesse cargo. "
                "Coloque o cargo do bot acima dos cargos de cor."))
            )
        except discord.HTTPException:
            aviso = TX("CoresSelect.callback:resposta:bff6ae75", "❌ Deu erro ao trocar a cor, tente de novo.")
        await interaction.followup.send(
            aviso, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
        )


class CoresView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        for grupo in [g for g in GRUPOS_CORES if cores_do_grupo(g)] or [1]:
            self.add_item(CoresSelect(grupo))


# ------------------------------------------------------------------------------
# /cores
# ------------------------------------------------------------------------------
@bot.tree.command(
    name="cores",
    description="Envia o painel de cores para os membros escolherem a cor do nome",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(canal="Canal onde enviar (padrão: canal atual)")
async def cmd_cores(
    interaction: discord.Interaction,
    canal: discord.TextChannel | None = None,
):
    if canal is None and ID_CANAL_CORES and interaction.guild:
        canal_cfg = interaction.guild.get_channel(ID_CANAL_CORES)
        if isinstance(canal_cfg, discord.TextChannel):
            canal = canal_cfg
    destino = canal or interaction.channel
    if not isinstance(destino, discord.abc.Messageable):
        await interaction.response.send_message(
            TX("cmd_cores:resposta:628e8fe0", "❌ Canal inválido para enviar o painel."), ephemeral=True
        )
        return

    if not CARGOS_CORES:
        await interaction.response.send_message(
            TX("cmd_cores:resposta:36777d02", "❌ Ainda não há cores. Crie a primeira com `/criar_cor` e depois use `/cores`."),
            ephemeral=True,
        )
        return
    await interaction.response.defer(ephemeral=True)
    msg = await destino.send(embeds=montar_embeds_cores(), view=CoresView())
    # guarda o painel para o /editarpainel_cor e o /criar_cor conseguirem atualizá-lo
    await salvar_painel_cores(msg.id, msg.channel.id)
    mencao = destino.mention if hasattr(destino, "mention") else "o canal"
    await interaction.followup.send(
        TX("cmd_cores:resposta:a147987b", f"✅ Painel de cores enviado em {mencao}!", mencao=mencao), ephemeral=True
    )


# ------------------------------------------------------------------------------
# /criar_cor
# ------------------------------------------------------------------------------
@bot.tree.command(
    name="criar_cor",
    description="Cria um cargo de cor (✿१⠀﹒emoji⠀﹒nome⠀﹒⩇⩇) e adiciona no painel /cores",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(
    nome="Nome da cor (ex: pêssego)",
    emoji="Emoji da cor (emoji normal, ex: 🍑)",
    cor="Código hex da cor (ex: #FFB38A)",
    embed="Em qual embed de cores entra (se vazio, o primeiro com vaga)",
    adicionar_ao_painel="Adicionar já no painel /cores e atualizar os painéis enviados (padrão: sim)",
)
@app_commands.choices(embed=[app_commands.Choice(name=f"Cores {g}", value=g) for g in GRUPOS_CORES])
async def cmd_criar_cor(
    interaction: discord.Interaction,
    nome: str,
    emoji: str,
    cor: str,
    embed: int = 0,
    adicionar_ao_painel: bool = True,
):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            TX("cmd_criar_cor:resposta:55090f38", "❌ Use este comando dentro do servidor."), ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)
    try:
        cargo = await criar_cargo_cor(guild, nome, emoji, cor, adicionar_ao_painel, str(interaction.user), embed)
    except ValueError as e:
        await interaction.followup.send(TX("cmd_criar_cor:resposta:343be5d6", f"❌ {e}", erro=e), ephemeral=True)
        return
    except discord.Forbidden:
        await interaction.followup.send(TX("cmd_criar_cor:resposta:37f826db", "❌ Não tenho permissão de **Gerenciar Cargos**."), ephemeral=True)
        return
    except discord.HTTPException as e:
        await interaction.followup.send(TX("cmd_criar_cor:resposta:2d24b0bc", f"❌ Erro ao criar o cargo: {e}", erro=e), ephemeral=True)
        return

    texto = TX("cmd_criar_cor:resposta:3393ea25", f"✅ Cargo {cargo.mention} criado (`{cargo.name}`, cor `{cargo.color}`).", cargo=cargo.mention, nome_do_cargo=cargo.name, cargo_color=cargo.color)
    if adicionar_ao_painel:
        ok, falhas = await atualizar_paineis_cores()
        texto += TX("cmd_criar_cor:resposta:63ea3a61", f"\n🎨 Adicionada ao painel de cores ({ok} painel(is) atualizado(s)).", feitos=ok)
        if ok == 0:
            texto += (
                TX("cmd_criar_cor:resposta:edf56ea1", ("\n⚠️ Nenhum painel salvo ainda. Envie um novo com `/cores` ou aponte "
                "o antigo com `/editarpainel_cor` (opção `mensagem`)."))
            )
        if falhas:
            texto += TX("cmd_criar_cor:resposta:afd4a8e9", f"\n⚠️ {falhas} painel(is) não consegui atualizar.", falhas=falhas)
    await interaction.followup.send(
        texto, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
    )


# ------------------------------------------------------------------------------
# /remover_cor
# ------------------------------------------------------------------------------
@bot.tree.command(
    name="remover_cor",
    description="Remove uma cor do painel /cores (e apaga o cargo, se quiser)",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(
    cargo="Cargo da cor que será removida",
    apagar_cargo="Também apagar o cargo do servidor (padrão: sim)",
)
async def cmd_remover_cor(
    interaction: discord.Interaction,
    cargo: discord.Role,
    apagar_cargo: bool = True,
):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            TX("cmd_remover_cor:resposta:55090f38", "❌ Use este comando dentro do servidor."), ephemeral=True
        )
        return
    if not any(cid == cargo.id for cid, _ in CARGOS_CORES):
        await interaction.response.send_message(
            TX("cmd_remover_cor:resposta:f4b9b7cc", "❌ Esse cargo não está no painel de cores. Escolha um cargo que apareça no menu do `/cores`."),
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)
    nome_cargo = cargo.name
    await remover_cor_db(cargo.id)  # tira do menu e do embed
    ok, falhas = await atualizar_paineis_cores()
    texto = TX("cmd_remover_cor:resposta:ca5ff3cc", f"🗑️ Cor **{nome_cargo}** removida do painel ({ok} painel(is) atualizado(s)).", nome_cargo=nome_cargo, feitos=ok)
    if falhas:
        texto += TX("cmd_remover_cor:resposta:afd4a8e9", f"\n⚠️ {falhas} painel(is) não consegui atualizar.", falhas=falhas)

    if apagar_cargo:
        try:
            await cargo.delete(reason=f"/remover_cor por {interaction.user}")
            texto += TX("cmd_remover_cor:resposta:d90b1fa3", "\n🧹 Cargo apagado do servidor.")
        except discord.Forbidden:
            texto += (
                TX("cmd_remover_cor:resposta:1c3fe9dd", ("\n⚠️ Não consegui apagar o cargo. Coloque o cargo do bot acima dele "
                "e dê a permissão **Gerenciar Cargos**."))
            )
        except discord.HTTPException as e:
            texto += TX("cmd_remover_cor:resposta:124e3483", f"\n⚠️ Erro ao apagar o cargo: {e}", erro=e)
    else:
        texto += TX("cmd_remover_cor:resposta:cd867acc", "\nO cargo continua no servidor.")
    await interaction.followup.send(
        texto, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
    )


# ------------------------------------------------------------------------------
# /editarpainel_cor
# ------------------------------------------------------------------------------
def _resolver_ids_mensagem(texto: str, canal_padrao_id: int | None) -> tuple[int, int] | None:
    """Aceita link da mensagem ou só o ID. Retorna (channel_id, message_id)."""
    numeros = re.findall(r"\d{15,21}", texto)
    if len(numeros) >= 3:  # link: guild / canal / mensagem
        return int(numeros[-2]), int(numeros[-1])
    if len(numeros) == 1 and canal_padrao_id:
        return canal_padrao_id, int(numeros[0])
    return None


@bot.tree.command(
    name="editarpainel_cor",
    description="Edita o painel /cores: adiciona, atualiza ou remove cores",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(
    acao="O que fazer",
    cargo="Cargo de cor (para adicionar, atualizar ou remover)",
    nome="Nome da cor no menu (opcional)",
    emoji="Emoji da cor no menu (opcional, emoji normal)",
    mensagem="Link/ID de um painel antigo para passar a acompanhar e atualizar (opcional)",
)
@app_commands.choices(
    acao=[
        app_commands.Choice(name="Adicionar / editar cor", value="adicionar"),
        app_commands.Choice(name="Remover cor do painel", value="remover"),
        app_commands.Choice(name="Só atualizar o painel", value="atualizar"),
    ]
)
async def cmd_editar_painel_cor(
    interaction: discord.Interaction,
    acao: app_commands.Choice[str],
    cargo: discord.Role | None = None,
    nome: str | None = None,
    emoji: str | None = None,
    mensagem: str | None = None,
):
    await interaction.response.defer(ephemeral=True)
    linhas: list[str] = []

    # 1) painel antigo informado por link/ID
    if mensagem:
        ids = _resolver_ids_mensagem(
            mensagem, interaction.channel.id if interaction.channel else None
        )
        if ids is None:
            await interaction.followup.send(
                TX("cmd_editar_painel_cor:resposta:eccb2edf", ("❌ Não entendi a `mensagem`. Mande o link da mensagem (botão direito → "
                "Copiar link) ou o ID dela estando no mesmo canal.")),
                ephemeral=True,
            )
            return
        try:
            canal = bot.get_channel(ids[0]) or await bot.fetch_channel(ids[0])
            await canal.fetch_message(ids[1])
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            await interaction.followup.send(
                TX("cmd_editar_painel_cor:resposta:6949f4e9", "❌ Não achei essa mensagem (ou não tenho acesso)."), ephemeral=True
            )
            return
        await salvar_painel_cores(ids[1], ids[0])
        linhas.append(TX("cmd_editar_painel_cor:resposta:59351404", "📌 Painel passou a ser acompanhado."))

    # 2) ação
    if acao.value in ("adicionar", "remover") and cargo is None:
        await interaction.followup.send(
            TX("cmd_editar_painel_cor:resposta:65227b12", "❌ Escolha o `cargo` para essa ação."), ephemeral=True
        )
        return

    if acao.value == "adicionar":
        existente = next((n for cid, n in CARGOS_CORES if cid == cargo.id), None)
        try:
            grupo = GRUPO_DA_COR.get(cargo.id) or grupo_com_vaga()
        except ValueError as e:
            await interaction.followup.send(TX("cmd_editar_painel_cor:resposta:343be5d6", f"❌ {e}", erro=e), ephemeral=True)
            return

        nome_final = (
            (nome or "").strip().lower()
            or existente
            or nome_de_cargo_cor(cargo.name)
            or cargo.name.strip().lower()
        )[:40]
        emoji_atual = EMOJIS_CORES.get(existente, "✿") if existente else "✿"
        emoji_final = (emoji or "").strip() or emoji_atual
        if not emoji_valido(emoji_final):
            await interaction.followup.send(
                TX("cmd_editar_painel_cor:resposta:adfc66b0", "❌ Use um emoji normal (ex: 🍑). Emoji customizado não funciona no menu."),
                ephemeral=True,
            )
            return
        if any(
            n.lower() == nome_final and cid != cargo.id for cid, n in CARGOS_CORES
        ):
            await interaction.followup.send(
                TX("cmd_editar_painel_cor:resposta:ee7a131e", f"❌ Já existe outra cor chamada **{nome_final}** no painel.", nome_final=nome_final),
                ephemeral=True,
            )
            return

        await salvar_cor_db(cargo.id, nome_final, emoji_final, grupo)
        verbo = "atualizada" if existente else "adicionada"
        linhas.append(TX("cmd_editar_painel_cor:resposta:f21bb173", f"🎨 Cor {cargo.mention} {verbo}: {nome_padrao_cor(nome_final)}", cargo=cargo.mention, acao=verbo, nome_final=nome_padrao_cor(nome_final)))

    elif acao.value == "remover":
        if not any(cid == cargo.id for cid, _ in CARGOS_CORES):
            await interaction.followup.send(
                TX("cmd_editar_painel_cor:resposta:52776c7e", "❌ Esse cargo não está no painel de cores."), ephemeral=True
            )
            return
        if len(CARGOS_CORES) <= 1:
            await interaction.followup.send(
                TX("cmd_editar_painel_cor:resposta:6ba7a9b1", "❌ O painel precisa ter pelo menos 1 cor."), ephemeral=True
            )
            return
        await remover_cor_db(cargo.id)
        linhas.append(TX("cmd_editar_painel_cor:resposta:495704b7", f"🗑️ {cargo.mention} saiu do painel (o cargo continua no servidor).", cargo=cargo.mention))

    # 3) atualiza as mensagens
    ok, falhas = await atualizar_paineis_cores()
    linhas.append(TX("cmd_editar_painel_cor:resposta:ddb32d36", f"✅ {ok} painel(is) atualizado(s).", feitos=ok))
    if ok == 0:
        linhas.append(
            TX("cmd_editar_painel_cor:resposta:80ced90d", "⚠️ Nenhum painel salvo. Envie um novo com `/cores` ou use a opção `mensagem`.")
        )
    if falhas:
        linhas.append(TX("cmd_editar_painel_cor:resposta:89096d0a", f"⚠️ {falhas} painel(is) não consegui atualizar.", falhas=falhas))
    linhas.append(TX("cmd_editar_painel_cor:resposta:be4f701d", f"📊 Cores no menu: {len(CARGOS_CORES)}/{MAX_CORES}", cargos_cores=len(CARGOS_CORES)))

    await interaction.followup.send(
        "\n".join(linhas),
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


# ==============================================================================
# 📊 /statsfarm (pedidos pegos de cada farm)
# ==============================================================================
@bot.tree.command(
    name="statsfarm",
    description="Mostra quantos pedidos cada farm pegou",
)
@app_commands.describe(farm="Farm específico (se vazio, mostra o ranking de todos)")
async def cmd_stats_farm(
    interaction: discord.Interaction, farm: discord.Member | None = None
):
    await interaction.response.defer(ephemeral=True)
    stats = await buscar_stats_farms()

    if farm is not None:
        s = stats.get(farm.id, {"pedidos": 0})
        descricao = TX("cmd_stats_farm:descricao:5145200e", (modelo_texto_2(
            "STATS",
            "FARM",
            f"{farm.mention}",
            [
                f"Pedidos pegos: `{s['pedidos']}`",
            ],
        )), farm=farm.mention, plural=s['pedidos'])
    else:
        if not stats:
            await interaction.followup.send(
                TX("cmd_stats_farm:resposta:f7467f1d", "📭 Ainda não há pedidos registrados. A contagem começa a valer a partir de agora."),
                ephemeral=True,
            )
            return
        ordenados = sorted(
            stats.items(), key=lambda kv: kv[1]["pedidos"], reverse=True
        )[:25]
        linhas = []
        for pos, (farm_id, s) in enumerate(ordenados, start=1):
            linhas.append(
                f"`{pos:02d}`﹒<@{farm_id}>⠀﹕⠀**{s['pedidos']}** pedidos"
            )
        descricao = TX("cmd_stats_farm:descricao:06635811", (modelo_texto_2(
            "STATS",
            "FARMS",
            "Ranking de pedidos pegos.",
            linhas,
        )), linhas=linhas)

    embed = discord.Embed(description=descricao[:4096], color=TXC("cmd_stats_farm:cor:1", COR_VERMELHO))
    embed.set_footer(text=TX("cmd_stats_farm:rodape:7c03a187", "Boo Tao Services • Contagem desde o registro de pedidos"))
    await interaction.followup.send(
        embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
    )


# ==============================================================================
# ⚙️ CONFIGURAÇÃO SALVA
# ==============================================================================
# Agora tudo é escolhido no site (Cantinho Boo). Esta parte só lê o que já tinha
# sido salvo antes com os comandos antigos, para você não precisar refazer.
ID_CANAL_CORES = 0
ID_CANAL_BOOST = 0
ID_CANAL_SERVICOS = 0
ID_CANAL_BOASVINDAS = 0

# chave -> variáveis globais que recebem o ID
CONFIG_ITENS: dict[str, tuple[str, ...]] = {
    "canal_parceria": ("ID_CANAL_PARCERIAS",),
    "canal_pedidosgeral": ("ID_CANAL_PEDIDOS",),
    "canal_cores": ("ID_CANAL_CORES",),
    "canal_logs": ("ID_CANAL_LOGS",),
    "canal_contador": ("CANAL_CONTADOR_ID",),
    "canal_pedidos_finalizados": ("ID_CANAL_ENTREGAS",),
    "canal_boost": ("ID_CANAL_BOOST",),
    "canal_regras": ("ID_CANAL_REGRAS_SERVIDOR",),
    "canal_ticket": ("ID_CATEGORIA_TICKETS",),
    "canal_feedback": ("ID_CANAL_FEEDBACK",),
    "canal_demanda": ("ID_CANAL_VOZ_DEMANDA",),
    "canal_servicos": ("ID_CANAL_SERVICOS",),
    "canal_boasvindas": ("ID_CANAL_BOASVINDAS",),
    "cargo_manual": ("ID_CARGO_EQUIPE_MANUAL",),
    "cargo_script": ("ID_CARGO_EQUIPE_SCRIPT",),
    "categoria_finalizados": ("ID_CATEGORIA_FINALIZADOS",),
}

EMOJI_ASSUMIR_PADRAO = "<a:hutaolick1:1511450421263208460>"


async def init_db_config():
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS config_servidor ("
            "chave TEXT PRIMARY KEY, valor TEXT NOT NULL)"
        )
        await db.commit()


def _aplicar_emoji_assumir(texto: str):
    global EMOJI_REACAO_PEDIDO, ID_EMOJI_REACAO_PEDIDO, EMOJI_ASSUMIR, ID_EMOJI_ASSUMIR
    emoji = discord.PartialEmoji.from_str(texto)
    EMOJI_REACAO_PEDIDO = str(emoji) if emoji.id else texto
    ID_EMOJI_REACAO_PEDIDO = emoji.id or 0
    EMOJI_ASSUMIR = EMOJI_REACAO_PEDIDO
    ID_EMOJI_ASSUMIR = ID_EMOJI_REACAO_PEDIDO


def _aplicar_config(chave: str, valor: str):
    global CATEGORIAS_TICKET_DEMANDA
    if chave.startswith("img_"):
        alvo = IMAGENS_CONFIG.get(chave[4:])
        if alvo:
            globals()[alvo[0]] = valor
        return
    if chave == "categorias_demanda":
        try:
            CATEGORIAS_TICKET_DEMANDA = tuple(int(x) for x in json.loads(valor))
        except Exception:
            CATEGORIAS_TICKET_DEMANDA = ()
        return
    if chave == "emoji_assumir":
        _aplicar_emoji_assumir(valor)
        return
    nomes = CONFIG_ITENS.get(chave)
    if not nomes:
        return
    try:
        numero = int(valor)
    except ValueError:
        return
    for nome in nomes:
        globals()[nome] = numero


async def carregar_config():
    await init_db_config()
    async with aiosqlite.connect(DB_LOJA) as db:
        async with db.execute("SELECT chave, valor FROM config_servidor") as cur:
            for chave, valor in await cur.fetchall():
                _aplicar_config(chave, valor)


def mencao_canal(canal_id: int, fallback: str) -> str:
    return f"<#{canal_id}>" if canal_id else fallback


# ==============================================================================
# 🚀 BOOST (mensagem de agradecimento + painel de vantagens)
# ==============================================================================
def montar_embed_boost() -> discord.Embed:
    return discord.Embed(
        description=(
            TX("montar_embed_boost:descricao:0a55db94", ("**✿ᰍ⠀﹒⠀<a:v_bow:1580280726841204846> ⠀﹒⠀`B` `O` `O` `S` `T`⠀﹒⠀⩇⩇\n"
            "𓄲⠀﹒⠀`🍄`१⠀﹒⠀REC__EBIDO__⠀﹒⠀❜୧\n"
            f"{SEP_TEXTO}\n"
            "### ✿꣑⠀﹒*❜*<a:hutao_bye_bye:1581120156568920186> ﹒Muito __obrigada__ pelo Boost﹒*!*!\n"
            "𓏵\u200e⠀﹒⠀*✿ᰍ*⠀﹒⠀Seu apoio deixou a Boo Tao Services ainda mais especial⠀﹒⠀⏒⏒\n"
            " <:HuTao_Adorable:1581129233139368117> ⠀﹒⠀❜`🍓`⠀﹒⠀Esperamos continuar contando com você por aqui.\n"
            "Obrigada por fazer parte da nossa comunidade﹒⠀*!*!⠀﹒⠀<:stardew_telefone:1581090438943871067> \n"
            f"{SEP_TEXTO}\n"
            "-# *!*!⠀﹒⠀\u034f𝜚⠀﹒⠀nf2u: damselette.y⠀﹒⠀\u034f✿१\n"
            f"{DECOR_FECHO_B}"))
        )
    )


def montar_embed_seja_boost() -> discord.Embed:
    return discord.Embed(
        description=(
            TX("montar_embed_seja_boost:descricao:38adc293", ("**✿ᰍ⠀﹒⠀<a:v_bow:1580280726841204846> ⠀﹒⠀RECO__MPENSAS __⠀﹒⠀⩇⩇\n"
            "𓄲⠀﹒⠀`🍄`१⠀﹒⠀`B` `O` `O` `S` `T` `S` ⠀﹒⠀❜୧\n"
            f"{SEP_TEXTO}\n"
            "### ✿꣑⠀﹒*❜*<a:hutao_bye_bye:1581120156568920186> ﹒Confira as __vantagens__ de dar Boost﹒*!*!\n"
            "<a:e_red_noodle:1558939792224297080> ⠀﹒⠀⩇⩇⠀﹒1 Boost: cargo <@&1425885452488937594> \n"
            "<a:e_red_noodle:1558939792224297080> ⠀﹒⠀⩇⩇⠀﹒2 Boosts: cargo <@&1542309237642895421>\n"
            f"{SEP_TEXTO}\n"
            "### ✿१⠀﹒⠀<:Hutao_Excited:1581138551691550861> ⠀﹒⠀`RECOMPENSAS`:\n"
            "𓄲⠀﹒⠀`01`⠀﹒⠀<:v_lacinho:1580280717093503148> ⠀﹒⠀¹Boost: 5% OFF, cargo exclusivo, prioridade no atendimento e acesso duplo em sorteio﹒⠀*!*!⠀﹒⠀<:stardew_telefone:1581090438943871067> \n"
            "𓄲⠀﹒⠀`02`⠀﹒⠀<:v_lacinho:1580280717093503148> ⠀﹒⠀²Boosts: 10% OFF, cargo Booster II, prioridade especial, acesso triplo em sorteios e promoções exclusivas﹒*!*!\n"
            f"{SEP_TEXTO}\n"
            f"{DECOR_FECHO_B}"))
        )
    )


_boost_recente: dict[tuple[int, int], float] = {}


async def _enviar_agradecimento_boost(member: discord.Member):
    if not ID_CANAL_BOOST or CANTINHO.controla("boost"):
        return
    agora = time.time()
    chave = (member.guild.id, member.id)
    if agora - _boost_recente.get(chave, 0) < 60:
        return  # evita mensagem duplicada (system message + member_update)
    _boost_recente[chave] = agora

    canal = member.guild.get_channel(ID_CANAL_BOOST)
    if not isinstance(canal, discord.TextChannel):
        return
    try:
        await canal.send(
            content=member.mention,
            embed=montar_embed_boost(),
            allowed_mentions=discord.AllowedMentions(users=True),
        )
    except (discord.Forbidden, discord.HTTPException) as e:
        print(f"[Boost] Não consegui enviar a mensagem de boost: {e}")


_TIPOS_MENSAGEM_BOOST = {
    discord.MessageType.premium_guild_subscription,
    discord.MessageType.premium_guild_tier_1,
    discord.MessageType.premium_guild_tier_2,
    discord.MessageType.premium_guild_tier_3,
}


@bot.listen("on_message")
async def _boost_por_mensagem_do_sistema(message: discord.Message):
    if message.type in _TIPOS_MENSAGEM_BOOST and message.guild:
        membro = message.author
        if isinstance(membro, discord.Member):
            await _enviar_agradecimento_boost(membro)


@bot.listen("on_member_update")
async def _boost_por_atualizacao_de_membro(
    before: discord.Member, after: discord.Member
):
    if before.premium_since is None and after.premium_since is not None:
        await _enviar_agradecimento_boost(after)


# ==============================================================================
# 👋 BOAS-VINDAS AUTOMÁTICAS (sem comando /welcome)
# ==============================================================================
def _link_canal(guild_id: int, canal_id: int, rotulo: str) -> str:
    if not canal_id:
        return rotulo
    return f"[{rotulo}](https://discord.com/channels/{guild_id}/{canal_id})"


def montar_embed_welcome(guild: discord.Guild) -> discord.Embed:
    seta = "<a:v_bow:1580280726841204846>"
    links = " ".join(
        f"﹒{seta}﹒{_link_canal(guild.id, canal_id, rotulo)} "
        for rotulo, canal_id in (
            ("Cores", ID_CANAL_CORES),
            ("Regras", ID_CANAL_REGRAS_SERVIDOR),
            ("Serviços", ID_CANAL_SERVICOS),
        )
    )
    embed_welcome = discord.Embed(
        description=(
            " 𓏵\u200e⠀﹒⠀*❜*<:v_lacinho:1580280717093503148> ⠀﹒⠀`B` `E` `M` - `V` `I` `N` `D` `O`\n"
            f"{SEP_TEXTO}\n"
            "<:Hutao_Excited:1581138551691550861> ⠀﹒⠀⨳ᰍ⠀﹒⠀Ficamos felizes em ter você aqui no nosso servidor⠀﹒⠀<:zmkstred:1580280715159932988> ⠀ ﹒⠀*!*!\n"
            "⪩⪨⠀﹒⠀<:stardew_telefone:1581090438943871067> ⠀﹒⠀Antes de realizar seu pedido, confira os canais abaixo:\n"
            f"{SEP_TEXTO}\n"
            f"{links}\n"
            f"{SEP_TEXTO}\n"
            "<a:hutao_bye_bye:1581120156568920186> ⠀﹒⠀❜❜⠀﹒⠀Que você se sinta em casa durante sua estadia⠀﹒⠀*!*!\n"
            "-# *!*!⠀﹒⠀\u034f𝜚⠀﹒⠀nf2u: damselette.y⠀﹒⠀\u034f✿१\n"
            f"{DECOR_FECHO_B}"
        ).replace(" 𓏵", "** 𓏵", 1)
    )
    if IMAGEM_BANNER_BOASVINDAS:
        embed_welcome.set_image(url=IMAGEM_BANNER_BOASVINDAS)
    return embed_welcome


@bot.listen("on_member_join")
async def _boas_vindas_membro(member: discord.Member):
    if member.bot or CANTINHO.controla("entrada"):
        return
    canal = member.guild.get_channel(ID_CANAL_BOASVINDAS) if ID_CANAL_BOASVINDAS else None
    if canal is None:
        canal = member.guild.system_channel
    if not isinstance(canal, discord.TextChannel):
        return
    try:
        await canal.send(
            content=member.mention,
            embed=montar_embed_welcome(member.guild),
            allowed_mentions=discord.AllowedMentions(users=True),
        )
    except (discord.Forbidden, discord.HTTPException) as e:
        print(f"[Welcome] Não consegui enviar as boas-vindas: {e}")


# ==============================================================================
# 🧩 CONSTRUTOR DE PAINÉIS COM BOTÕES (/setuptabelas1 e /setuptabelas2)
# ==============================================================================
# Você monta o embed e adiciona quantos botões quiser (até 25). Cada botão tem
# nome, emoji e uma ação: mensagem só visível para quem clicou, ou dar cargo.
MAX_BOTOES_PAINEL = 25

ESTILOS_BOTAO = {
    "vermelho": discord.ButtonStyle.danger,
    "cinza": discord.ButtonStyle.secondary,
    "azul": discord.ButtonStyle.primary,
    "verde": discord.ButtonStyle.success,
}

ACOES_BOTAO = {
    "mensagem_texto": "💬 Mensagem só para quem clicar (texto)",
    "mensagem_embed": "🧾 Mensagem só para quem clicar (embed)",
    "cargo_dar": "🎭 Dar cargo",
    "cargo_alternar": "🔁 Dar/tirar cargo (liga e desliga)",
}


def _painel_padrao(slot: int) -> dict:
    return {
        "titulo": "",
        "descricao": texto_placeholder_1("TABELA", "VALORES"),
        "imagem": "",
        "thumbnail": "",
        "rodape": "",
        "canal_id": 0,
        "mensagem_id": 0,
        "botoes": [],
    }


async def init_db_paineis():
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS paineis_botoes ("
            "guild_id INTEGER NOT NULL, slot INTEGER NOT NULL, dados TEXT NOT NULL, "
            "PRIMARY KEY (guild_id, slot))"
        )
        await db.commit()


async def carregar_painel(guild_id: int, slot: int) -> dict:
    padrao = _painel_padrao(slot)
    async with aiosqlite.connect(DB_LOJA) as db:
        async with db.execute(
            "SELECT dados FROM paineis_botoes WHERE guild_id = ? AND slot = ?",
            (guild_id, slot),
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return padrao
    try:
        padrao.update(json.loads(row[0]))
    except Exception:
        pass
    return padrao


async def salvar_painel(guild_id: int, slot: int, dados: dict):
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            "INSERT INTO paineis_botoes (guild_id, slot, dados) VALUES (?, ?, ?) "
            "ON CONFLICT(guild_id, slot) DO UPDATE SET dados = excluded.dados",
            (guild_id, slot, json.dumps(dados, ensure_ascii=False)),
        )
        await db.commit()


def _tabelas_cantinho(guild) -> list[dict]:
    """Os painéis do /setuptabelas, para editar no site."""
    with sqlite3.connect(DB_LOJA) as con:
        try:
            linhas = dict(con.execute("SELECT slot, dados FROM paineis_botoes WHERE guild_id = ?", (guild.id,)).fetchall())
        except sqlite3.OperationalError:  # banco ainda sem a tabela
            linhas = {}
    saida = []
    for slot in (1, 2):
        dados = _painel_padrao(slot) | json.loads(linhas.get(slot) or "{}")
        itens = []
        for b in dados["botoes"]:
            item = {"id": b["id"], "rotulo": b.get("label") or "", "emoji": b.get("emoji") or "", "msg": None}
            if b.get("acao") in ("cargo_dar", "cargo_alternar"):
                item["cargo"] = str(b.get("cargo_id") or "")
            else:
                item["msg"] = b.get("msg") or (
                    {"modo": "texto", "conteudo": b.get("texto") or ""} if b.get("acao") == "mensagem_texto"
                    else {"modo": "embed", "conteudo": "", "embed": {"titulo": b.get("titulo") or "", "descricao": b.get("texto") or ""}})
            itens.append(item)
        saida.append({
            "id": f"slot{slot}", "nome": f"Setup Tabelas {slot}", "fixa": True, "direto": True, "itens": itens,
            "inicio": dados.get("msg") or embed_para_msg(montar_embed_painel(dados)),
        })
    return saida


async def _atualizar_painel_publicado(guild, slot: int, dados: dict):
    canal = guild.get_channel(int(dados.get("canal_id") or 0))
    if canal and dados.get("mensagem_id"):
        try:
            await canal.get_partial_message(int(dados["mensagem_id"])).edit(
                embed=montar_embed_painel(dados), view=montar_view_painel(slot, dados))
        except discord.NotFound:
            pass


async def _salvar_tabela_site(guild, tabela: dict):
    slot = int(tabela["id"][-1])
    dados = await carregar_painel(guild.id, slot)
    antigos = {b["id"]: b for b in dados["botoes"]}
    dados["msg"] = tabela["inicio"] or dados.get("msg")
    botoes = []
    for i in tabela["itens"][:MAX_BOTOES_PAINEL]:
        b = dict(antigos.get(i["id"]) or {"id": i["id"], "estilo": "cinza", "acao": "mensagem_embed", "texto": ""})
        b["label"], b["emoji"] = i["rotulo"], i["emoji"]
        if i.get("msg") and b["acao"] not in ("cargo_dar", "cargo_alternar"):
            b["msg"] = i["msg"]
        botoes.append(b)
    dados["botoes"] = botoes
    await salvar_painel(guild.id, slot, dados)
    await _atualizar_painel_publicado(guild, slot, dados)


async def _publicar_tabela_site(guild, tid: str, canal: discord.TextChannel) -> str:
    slot = int(tid[-1])
    dados = await carregar_painel(guild.id, slot)
    if not dados["botoes"]:
        raise ValueError("Adicione pelo menos um botão antes de mandar.")
    msg = await canal.send(embed=montar_embed_painel(dados), view=montar_view_painel(slot, dados))
    dados["canal_id"], dados["mensagem_id"] = canal.id, msg.id
    await salvar_painel(guild.id, slot, dados)
    return msg.jump_url


def _url_ok(texto: str) -> str:
    texto = (texto or "").strip()
    return texto if texto.startswith(("http://", "https://")) else ""


def montar_embed_painel(dados: dict) -> discord.Embed:
    if dados.get("msg"):  # editado no site, em Cantinho > Tabelas
        return montar(dados["msg"] | {"modo": "embed", "botoes": []}, contexto(CANTINHO.guild())).get("embed")
    embed = discord.Embed(
        title=(dados.get("titulo") or None),
        description=(dados.get("descricao") or "\u200b")[:4096],
    )
    if _url_ok(dados.get("imagem", "")):
        embed.set_image(url=dados["imagem"])
    if _url_ok(dados.get("thumbnail", "")):
        embed.set_thumbnail(url=dados["thumbnail"])
    if dados.get("rodape"):
        embed.set_footer(text=dados["rodape"][:2048])
    return embed


class PainelBotaoDinamico(
    discord.ui.DynamicItem[discord.ui.Button],
    template=r"painelbtn:(?P<slot>\d+):(?P<bid>[0-9a-f]{8})",
):
    """Botão publicado. Continua funcionando depois de reiniciar o bot."""

    def __init__(
        self,
        slot: int,
        bid: str,
        label: str | None = None,
        emoji: str | None = None,
        estilo: discord.ButtonStyle = discord.ButtonStyle.danger,
    ):
        super().__init__(
            discord.ui.Button(
                label=label or None,
                emoji=emoji or None,
                style=estilo,
                custom_id=f"painelbtn:{slot}:{bid}",
            )
        )
        self.slot = slot
        self.bid = bid

    @classmethod
    async def from_custom_id(
        cls, interaction: discord.Interaction, item: discord.ui.Button, match, /
    ):
        return cls(int(match["slot"]), match["bid"])

    async def callback(self, interaction: discord.Interaction):
        if not interaction.guild:
            return
        dados = await carregar_painel(interaction.guild.id, self.slot)
        botao = next((b for b in dados["botoes"] if b["id"] == self.bid), None)
        if not botao:
            await interaction.response.send_message(
                TX("PainelBotaoDinamico.callback:resposta:102de139", "❌ Este botão não existe mais."), ephemeral=True
            )
            return

        acao = botao.get("acao")
        texto = botao.get("texto") or ""

        if botao.get("msg") and acao in ("mensagem_texto", "mensagem_embed"):  # editado no site
            await interaction.response.send_message(
                **montar(botao["msg"], contexto(interaction.guild, interaction.user)),
                ephemeral=True, allowed_mentions=discord.AllowedMentions.none(),
            )
            return

        if acao == "mensagem_texto":
            await interaction.response.send_message(
                texto or TX("PainelBotaoDinamico.callback:resposta:c4d2c88b", "\u200b"), ephemeral=True
            )
            return

        if acao == "mensagem_embed":
            embed = discord.Embed(
                title=(botao.get("titulo") or None),
                description=(texto or TX("PainelBotaoDinamico.callback:descricao:c4d2c88b", "\u200b"))[:4096],
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        if acao in ("cargo_dar", "cargo_alternar"):
            await self._cargo(interaction, botao, acao)
            return

        await interaction.response.send_message(
            TX("PainelBotaoDinamico.callback:resposta:2f20e4db", "❌ Este botão não tem uma ação configurada."), ephemeral=True
        )

    async def _cargo(self, interaction: discord.Interaction, botao: dict, acao: str):
        membro = interaction.user
        cargo = interaction.guild.get_role(int(botao.get("cargo_id") or 0))
        if not isinstance(membro, discord.Member) or cargo is None:
            await interaction.response.send_message(
                TX("PainelBotaoDinamico._cargo:resposta:7d1a65f7", "❌ O cargo deste botão não foi encontrado."), ephemeral=True
            )
            return
        if cargo.permissions.administrator:
            await interaction.response.send_message(
                TX("PainelBotaoDinamico._cargo:resposta:c744fe80", "❌ Por segurança, botões não podem entregar cargos de administrador."),
                ephemeral=True,
            )
            return

        confirmacao = botao.get("texto") or ""
        tem = cargo in membro.roles
        try:
            if tem and acao == "cargo_dar":
                await interaction.response.send_message(
                    TX("PainelBotaoDinamico._cargo:resposta:cc9b12b4", f"✅ Você já tem o cargo {cargo.mention}.", cargo=cargo.mention),
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return
            if tem and acao == "cargo_alternar":
                await membro.remove_roles(cargo, reason="Botão de painel (alternar)")
                resposta = TX("PainelBotaoDinamico._cargo:resposta:5fe17bc0", f"➖ Cargo {cargo.mention} removido.", cargo=cargo.mention)
            else:
                await membro.add_roles(cargo, reason="Botão de painel")
                resposta = confirmacao or TX("PainelBotaoDinamico._cargo:resposta:bbebe4ab", f"✅ Você recebeu o cargo {cargo.mention}!", cargo=cargo.mention)
        except discord.Forbidden:
            await interaction.response.send_message(
                TX("PainelBotaoDinamico._cargo:resposta:70c88198", ("❌ Não consigo mexer nesse cargo. Coloque o cargo do bot **acima** dele "
                "e dê a permissão *Gerenciar Cargos*.")),
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            await interaction.response.send_message(
                TX("PainelBotaoDinamico._cargo:resposta:de0625c5", "❌ Não deu para atualizar seu cargo agora. Tente de novo."),
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            resposta,
            ephemeral=True,
            allowed_mentions=discord.AllowedMentions.none(),
        )


def montar_view_painel(slot: int, dados: dict) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    for b in dados["botoes"][:MAX_BOTOES_PAINEL]:
        estilo = ESTILOS_BOTAO.get(b.get("estilo", "vermelho"), discord.ButtonStyle.danger)
        view.add_item(
            PainelBotaoDinamico(
                slot, b["id"], b.get("label") or None, b.get("emoji") or None, estilo
            )
        )
    return view


def _descricao_acao(b: dict) -> str:
    acao = b.get("acao")
    if acao in ("cargo_dar", "cargo_alternar"):
        return f"{ACOES_BOTAO[acao]} <@&{b.get('cargo_id')}>"
    return ACOES_BOTAO.get(acao, "sem ação")


def embed_setup_painel(slot: int, dados: dict, aviso: str | None = None) -> discord.Embed:
    if dados["botoes"]:
        linhas = []
        for i, b in enumerate(dados["botoes"], start=1):
            emoji = f"{b['emoji']} " if b.get("emoji") else ""
            linhas.append(
                f"`{i:02d}` {emoji}**{b.get('label') or '(só emoji)'}** — {_descricao_acao(b)}"
            )
        lista = "\n".join(linhas)
    else:
        lista = "Nenhum botão ainda. Clique em **Adicionar botão**."

    if dados.get("mensagem_id") and dados.get("canal_id"):
        publicado = f"<#{dados['canal_id']}> (mensagem `{dados['mensagem_id']}`)"
    else:
        publicado = "ainda não publicado"

    descricao = (
        TX("embed_setup_painel:descricao:6bad18f2", (f"**Embed**\n"
        f"⪩⠀Título: {dados.get('titulo') or '—'}\n"
        f"⪩⠀Descrição: {len(dados.get('descricao') or '')} caracteres\n"
        f"⪩⠀Imagem: {'sim' if dados.get('imagem') else 'não'} • "
        f"Thumbnail: {'sim' if dados.get('thumbnail') else 'não'}\n\n"
        f"**Botões ({len(dados['botoes'])}/{MAX_BOTOES_PAINEL})**\n{lista}\n\n"
        f"**Publicado em:** {publicado}"), valor=dados.get('titulo') or '—', valor2=len(dados.get('descricao') or ''), valor3='sim' if dados.get('imagem') else 'não', valor4='sim' if dados.get('thumbnail') else 'não', pagamento=len(dados['botoes']), lista=lista, publicado=publicado)
    )
    if aviso:
        descricao = f"{aviso}\n\n{descricao}"
    return discord.Embed(title=TX("embed_setup_painel:titulo:8738d6cc", f"Setup Tabelas {slot}", slot=slot), description=descricao[:4096])


class _CtxPainel:
    def __init__(self, slot: int, guild_id: int, owner_id: int):
        self.slot = slot
        self.guild_id = guild_id
        self.owner_id = owner_id


async def _voltar_painel(interaction: discord.Interaction, ctx: _CtxPainel, aviso=None):
    dados = await carregar_painel(ctx.guild_id, ctx.slot)
    await interaction.response.edit_message(
        embed=embed_setup_painel(ctx.slot, dados, aviso), view=PainelSetupView(ctx)
    )


class _ViewDoDono(discord.ui.View):
    def __init__(self, ctx: _CtxPainel, timeout: float = 900):
        super().__init__(timeout=timeout)
        self.ctx = ctx

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.ctx.owner_id:
            await interaction.response.send_message(
                TX("_ViewDoDono.interaction_check:resposta:5fb51eb9", "❌ Este painel é de quem usou o comando."), ephemeral=True
            )
            return False
        return True


class ModalEmbedPainel(discord.ui.Modal, title="Editar embed"):
    def __init__(self, ctx: _CtxPainel, dados: dict):
        super().__init__()
        self.ctx = ctx
        self.titulo = discord.ui.TextInput(
            label=TX("ModalEmbedPainel.__init__:campo:1aa89257", "Título (opcional)"),
            default=(dados.get("titulo") or "")[:256],
            required=False,
            max_length=256,
        )
        self.descricao = discord.ui.TextInput(
            label=TX("ModalEmbedPainel.__init__:campo:4c7ef474", "Descrição (aceita a decoração/emojis)"),
            style=discord.TextStyle.paragraph,
            default=(dados.get("descricao") or "")[:4000],
            required=True,
            max_length=4000,
        )
        self.imagem = discord.ui.TextInput(
            label=TX("ModalEmbedPainel.__init__:campo:dd5968ae", "Imagem grande (link, opcional)"),
            default=(dados.get("imagem") or "")[:400],
            required=False,
            max_length=400,
        )
        self.thumbnail = discord.ui.TextInput(
            label=TX("ModalEmbedPainel.__init__:campo:ffaa8b74", "Thumbnail (link, opcional)"),
            default=(dados.get("thumbnail") or "")[:400],
            required=False,
            max_length=400,
        )
        self.rodape = discord.ui.TextInput(
            label=TX("ModalEmbedPainel.__init__:campo:6aff8cb9", "Rodapé (opcional)"),
            default=(dados.get("rodape") or "")[:200],
            required=False,
            max_length=200,
        )
        for item in (self.titulo, self.descricao, self.imagem, self.thumbnail, self.rodape):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        dados.pop("msg", None)
        dados["titulo"] = self.titulo.value.strip()
        dados["descricao"] = self.descricao.value
        dados["imagem"] = _url_ok(self.imagem.value)
        dados["thumbnail"] = _url_ok(self.thumbnail.value)
        dados["rodape"] = self.rodape.value.strip()
        await salvar_painel(self.ctx.guild_id, self.ctx.slot, dados)
        await _voltar_painel(interaction, self.ctx, "✅ Embed atualizado.")


class ModalBotaoPainel(discord.ui.Modal):
    def __init__(
        self,
        ctx: _CtxPainel,
        acao: str,
        cargo_id: int = 0,
        existente: dict | None = None,
    ):
        super().__init__(title=TX("ModalBotaoPainel.__init__:janela:f80b70d2", "Editar botão") if existente else TX("ModalBotaoPainel.__init__:janela:760508e3", "Novo botão"))
        self.ctx = ctx
        self.acao = acao
        self.cargo_id = cargo_id
        self.existente = existente
        ex = existente or {}

        self.label = discord.ui.TextInput(
            label=TX("ModalBotaoPainel.__init__:campo:d2f0f252", "Nome do botão"),
            default=(ex.get("label") or "")[:80],
            required=False,
            max_length=80,
        )
        self.emoji = discord.ui.TextInput(
            label=TX("ModalBotaoPainel.__init__:campo:e62b85c8", "Emoji do botão (opcional)"),
            placeholder=TX("ModalBotaoPainel.__init__:dica:79f8db19", "Ex.: 🔥 ou <:nome:123456789>"),
            default=(ex.get("emoji") or "")[:100],
            required=False,
            max_length=100,
        )
        self.estilo = discord.ui.TextInput(
            label=TX("ModalBotaoPainel.__init__:campo:16363519", "Cor: vermelho, cinza, azul ou verde"),
            default=ex.get("estilo", "vermelho"),
            required=False,
            max_length=10,
        )
        eh_cargo = acao in ("cargo_dar", "cargo_alternar")
        self.texto = discord.ui.TextInput(
            label=TX("ModalBotaoPainel.__init__:campo:eb192ddf", "Mensagem de confirmação (opcional)") if eh_cargo else TX("ModalBotaoPainel.__init__:campo:81d5e650", "Mensagem que a pessoa vai ver"),
            style=discord.TextStyle.paragraph,
            default=(ex.get("texto") or "")[:4000],
            required=not eh_cargo,
            max_length=4000 if acao == "mensagem_embed" else 2000,
        )
        itens = [self.label, self.emoji, self.estilo, self.texto]
        self.titulo_msg = None
        if acao == "mensagem_embed":
            self.titulo_msg = discord.ui.TextInput(
                label=TX("ModalBotaoPainel.__init__:campo:fca90807", "Título da mensagem (opcional)"),
                default=(ex.get("titulo") or "")[:256],
                required=False,
                max_length=256,
            )
            itens.append(self.titulo_msg)
        for item in itens:
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        label = self.label.value.strip()
        emoji = self.emoji.value.strip()
        if not label and not emoji:
            await interaction.response.send_message(
                TX("ModalBotaoPainel.on_submit:resposta:d63be228", "❌ O botão precisa de um nome ou de um emoji."), ephemeral=True
            )
            return
        if emoji:
            parcial = discord.PartialEmoji.from_str(emoji)
            if not parcial.id and len(emoji) > 8:
                await interaction.response.send_message(
                    TX("ModalBotaoPainel.on_submit:resposta:206d1c3d", ("❌ Emoji inválido. Use um emoji comum ou um do servidor "
                    "(ex.: `<:nome:123456789>`).")),
                    ephemeral=True,
                )
                return

        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        novo = {
            "id": (self.existente or {}).get("id") or uuid.uuid4().hex[:8],
            "label": label,
            "emoji": emoji,
            "estilo": self.estilo.value.strip().lower()
            if self.estilo.value.strip().lower() in ESTILOS_BOTAO
            else "vermelho",
            "acao": self.acao,
            "texto": self.texto.value,
            "cargo_id": self.cargo_id,
            "titulo": self.titulo_msg.value.strip() if self.titulo_msg else "",
        }
        if self.existente:
            dados["botoes"] = [
                novo if b["id"] == novo["id"] else b for b in dados["botoes"]
            ]
            aviso = "✅ Botão atualizado."
        else:
            if len(dados["botoes"]) >= MAX_BOTOES_PAINEL:
                await interaction.response.send_message(
                    TX("ModalBotaoPainel.on_submit:resposta:7fbeaf76", f"❌ Limite de {MAX_BOTOES_PAINEL} botões por painel."), ephemeral=True
                )
                return
            dados["botoes"].append(novo)
            aviso = "✅ Botão adicionado."
        await salvar_painel(self.ctx.guild_id, self.ctx.slot, dados)
        await _voltar_painel(interaction, self.ctx, aviso + " Use **Atualizar publicada** para refletir na mensagem do canal.")


class EscolherAcaoView(_ViewDoDono):
    def __init__(self, ctx: _CtxPainel, existente: dict | None = None):
        super().__init__(ctx)
        self.existente = existente
        select = discord.ui.Select(
            placeholder="O que esse botão vai fazer?",
            options=[
                discord.SelectOption(label=nome[2:].strip()[:100], value=chave, emoji=nome[0])
                for chave, nome in ACOES_BOTAO.items()
            ],
        )
        select.callback = self._escolheu
        self.add_item(select)

    async def _escolheu(self, interaction: discord.Interaction):
        acao = interaction.data["values"][0]
        if acao in ("cargo_dar", "cargo_alternar"):
            await interaction.response.edit_message(
                embed=discord.Embed(
                    title=TX("EscolherAcaoView._escolheu:titulo:85ed51b4", "Escolha o cargo"),
                    description=TX("EscolherAcaoView._escolheu:descricao:fb1c3356", "Selecione o cargo que o botão vai entregar."),
                ),
                view=EscolherCargoView(self.ctx, acao, self.existente),
            )
            return
        await interaction.response.send_modal(
            ModalBotaoPainel(self.ctx, acao, 0, self.existente)
        )

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1)
    async def voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _voltar_painel(interaction, self.ctx)


class EscolherCargoView(_ViewDoDono):
    def __init__(self, ctx: _CtxPainel, acao: str, existente: dict | None = None):
        super().__init__(ctx)
        self.acao = acao
        self.existente = existente

    @discord.ui.select(
        cls=discord.ui.RoleSelect, placeholder="Escolha o cargo", min_values=1, max_values=1
    )
    async def escolher(self, interaction: discord.Interaction, select: discord.ui.RoleSelect):
        cargo = select.values[0]
        if cargo.is_default() or cargo.managed:
            await interaction.response.send_message(
                TX("EscolherCargoView.escolher:resposta:7c52871f", "❌ Esse cargo não pode ser entregue por botão (@everyone ou cargo de bot/integração)."),
                ephemeral=True,
            )
            return
        if cargo.permissions.administrator:
            await interaction.response.send_message(
                TX("EscolherCargoView.escolher:resposta:4e7008eb", "❌ Por segurança, botões não entregam cargos de administrador."),
                ephemeral=True,
            )
            return
        await interaction.response.send_modal(
            ModalBotaoPainel(self.ctx, self.acao, cargo.id, self.existente)
        )

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1)
    async def voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _voltar_painel(interaction, self.ctx)


class SelecionarBotaoView(_ViewDoDono):
    def __init__(self, ctx: _CtxPainel, dados: dict, modo: str):
        super().__init__(ctx)
        self.modo = modo  # "editar" | "remover"
        self.dados = dados
        opcoes = []
        for i, b in enumerate(dados["botoes"][:25], start=1):
            opcoes.append(
                discord.SelectOption(
                    label=f"{i:02d} • {(b.get('label') or 'só emoji')}"[:100],
                    value=b["id"],
                    description=ACOES_BOTAO.get(b.get("acao"), "")[:100] or None,
                )
            )
        select = discord.ui.Select(
            placeholder=f"Qual botão {'editar' if modo == 'editar' else 'remover'}?",
            options=opcoes,
        )
        select.callback = self._escolheu
        self.add_item(select)

    async def _escolheu(self, interaction: discord.Interaction):
        bid = interaction.data["values"][0]
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        botao = next((b for b in dados["botoes"] if b["id"] == bid), None)
        if not botao:
            await _voltar_painel(interaction, self.ctx, "❌ Botão não encontrado.")
            return
        if self.modo == "remover":
            dados["botoes"] = [b for b in dados["botoes"] if b["id"] != bid]
            await salvar_painel(self.ctx.guild_id, self.ctx.slot, dados)
            await _voltar_painel(
                interaction,
                self.ctx,
                "🗑️ Botão removido. Use **Atualizar publicada** para refletir no canal.",
            )
            return
        await interaction.response.send_modal(
            ModalBotaoPainel(
                self.ctx, botao["acao"], int(botao.get("cargo_id") or 0), botao
            )
        )

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1)
    async def voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _voltar_painel(interaction, self.ctx)


class PublicarCanalView(_ViewDoDono):
    def __init__(self, ctx: _CtxPainel):
        super().__init__(ctx)

    @discord.ui.select(
        cls=discord.ui.ChannelSelect,
        channel_types=[discord.ChannelType.text, discord.ChannelType.news],
        placeholder="Escolha o canal para publicar",
        min_values=1,
        max_values=1,
    )
    async def escolher(self, interaction: discord.Interaction, select: discord.ui.ChannelSelect):
        canal = interaction.guild.get_channel(select.values[0].id) if interaction.guild else None
        if not isinstance(canal, (discord.TextChannel, discord.abc.Messageable)):
            await interaction.response.send_message(TX("PublicarCanalView.escolher:resposta:2df4be00", "❌ Canal inválido."), ephemeral=True)
            return
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        if not dados["botoes"]:
            await interaction.response.send_message(
                TX("PublicarCanalView.escolher:resposta:0adc0ca7", "❌ Adicione pelo menos um botão antes de publicar."), ephemeral=True
            )
            return
        try:
            msg = await canal.send(
                embed=montar_embed_painel(dados),
                view=montar_view_painel(self.ctx.slot, dados),
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                TX("PublicarCanalView.escolher:resposta:043d3fc0", "❌ Não tenho permissão para enviar mensagens nesse canal."), ephemeral=True
            )
            return
        dados["canal_id"] = canal.id
        dados["mensagem_id"] = msg.id
        await salvar_painel(self.ctx.guild_id, self.ctx.slot, dados)
        await _voltar_painel(interaction, self.ctx, f"✅ Publicado em {canal.mention}.")

    @discord.ui.button(label="Voltar", style=discord.ButtonStyle.secondary, row=1)
    async def voltar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await _voltar_painel(interaction, self.ctx)


class PainelSetupView(_ViewDoDono):
    def __init__(self, ctx: _CtxPainel):
        super().__init__(ctx)

    @discord.ui.button(label="Editar embed", emoji="✏️", style=discord.ButtonStyle.danger, row=0)
    async def editar_embed(self, interaction: discord.Interaction, button: discord.ui.Button):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        await interaction.response.send_modal(ModalEmbedPainel(self.ctx, dados))

    @discord.ui.button(label="Adicionar botão", emoji="➕", style=discord.ButtonStyle.success, row=0)
    async def adicionar(self, interaction: discord.Interaction, button: discord.ui.Button):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        if len(dados["botoes"]) >= MAX_BOTOES_PAINEL:
            await interaction.response.send_message(
                TX("PainelSetupView.adicionar:resposta:7fbeaf76", f"❌ Limite de {MAX_BOTOES_PAINEL} botões por painel."), ephemeral=True
            )
            return
        await interaction.response.edit_message(
            embed=discord.Embed(
                title=TX("PainelSetupView.adicionar:titulo:760508e3", "Novo botão"),
                description=TX("PainelSetupView.adicionar:descricao:f88b1479", "Escolha o que o botão vai fazer quando alguém clicar."),
            ),
            view=EscolherAcaoView(self.ctx),
        )

    @discord.ui.button(label="Editar botão", emoji="🛠️", style=discord.ButtonStyle.secondary, row=0)
    async def editar_botao(self, interaction: discord.Interaction, button: discord.ui.Button):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        if not dados["botoes"]:
            await interaction.response.send_message(TX("PainelSetupView.editar_botao:resposta:d77e5afb", "❌ Ainda não há botões."), ephemeral=True)
            return
        await interaction.response.edit_message(
            embed=discord.Embed(title=TX("PainelSetupView.editar_botao:titulo:f80b70d2", "Editar botão"), description=TX("PainelSetupView.editar_botao:descricao:f358522c", "Escolha qual botão editar.")),
            view=SelecionarBotaoView(self.ctx, dados, "editar"),
        )

    @discord.ui.button(label="Remover botão", emoji="🗑️", style=discord.ButtonStyle.secondary, row=0)
    async def remover(self, interaction: discord.Interaction, button: discord.ui.Button):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        if not dados["botoes"]:
            await interaction.response.send_message(TX("PainelSetupView.remover:resposta:d77e5afb", "❌ Ainda não há botões."), ephemeral=True)
            return
        await interaction.response.edit_message(
            embed=discord.Embed(title=TX("PainelSetupView.remover:titulo:1c9a2625", "Remover botão"), description=TX("PainelSetupView.remover:descricao:53ff28e7", "Escolha qual botão remover.")),
            view=SelecionarBotaoView(self.ctx, dados, "remover"),
        )

    @discord.ui.button(label="Prévia", emoji="👁️", style=discord.ButtonStyle.secondary, row=1)
    async def previa(self, interaction: discord.Interaction, button: discord.ui.Button):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        await interaction.response.send_message(
            embed=montar_embed_painel(dados),
            view=montar_view_painel(self.ctx.slot, dados) if dados["botoes"] else discord.utils.MISSING,
            ephemeral=True,
        )

    @discord.ui.button(label="Publicar", emoji="📢", style=discord.ButtonStyle.success, row=1)
    async def publicar(self, interaction: discord.Interaction, button: discord.ui.Button):
        await interaction.response.edit_message(
            embed=discord.Embed(
                title=TX("PainelSetupView.publicar:titulo:76d881ff", "Publicar painel"),
                description=TX("PainelSetupView.publicar:descricao:ec36f5b0", "Escolha o canal onde o painel vai ser enviado."),
            ),
            view=PublicarCanalView(self.ctx),
        )

    @discord.ui.button(label="Atualizar publicada", emoji="🔄", style=discord.ButtonStyle.primary, row=1)
    async def atualizar(self, interaction: discord.Interaction, button: discord.ui.Button):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        canal = interaction.guild.get_channel(dados.get("canal_id") or 0) if interaction.guild else None
        if not canal or not dados.get("mensagem_id"):
            await interaction.response.send_message(
                TX("PainelSetupView.atualizar:resposta:eadb2ab4", "❌ Este painel ainda não foi publicado. Use **Publicar**."), ephemeral=True
            )
            return
        try:
            msg = await canal.fetch_message(dados["mensagem_id"])
            await msg.edit(
                embed=montar_embed_painel(dados),
                view=montar_view_painel(self.ctx.slot, dados),
            )
        except discord.NotFound:
            await interaction.response.send_message(
                TX("PainelSetupView.atualizar:resposta:9c6221f5", "❌ A mensagem publicada foi apagada. Use **Publicar** de novo."),
                ephemeral=True,
            )
            return
        except discord.Forbidden:
            await interaction.response.send_message(
                TX("PainelSetupView.atualizar:resposta:906bcb82", "❌ Não tenho permissão para editar a mensagem."), ephemeral=True
            )
            return
        await _voltar_painel(interaction, self.ctx, "🔄 Mensagem do canal atualizada.")


async def _abrir_setup_painel(interaction: discord.Interaction, slot: int):
    if not interaction.guild:
        await interaction.response.send_message(
            TX("_abrir_setup_painel:resposta:55090f38", "❌ Use este comando dentro do servidor."), ephemeral=True
        )
        return
    ctx = _CtxPainel(slot, interaction.guild.id, interaction.user.id)
    dados = await carregar_painel(ctx.guild_id, slot)
    await interaction.response.send_message(
        embed=embed_setup_painel(slot, dados),
        view=PainelSetupView(ctx),
        ephemeral=True,
    )


@bot.tree.command(
    name="setuptabelas1",
    description="Monta o painel de tabelas 1: embed + botões (mensagem privada ou cargo)",
)
@app_commands.default_permissions(administrator=True)
async def cmd_setup_tabelas_1(interaction: discord.Interaction):
    await _abrir_setup_painel(interaction, 1)


@bot.tree.command(
    name="setuptabelas2",
    description="Monta o painel de tabelas 2: embed + botões (mensagem privada ou cargo)",
)
@app_commands.default_permissions(administrator=True)
async def cmd_setup_tabelas_2(interaction: discord.Interaction):
    await _abrir_setup_painel(interaction, 2)


def _emoji_eh_assumir(emoji) -> bool:
    if emoji.id:
        return emoji.id in (ID_EMOJI_REACAO_PEDIDO, ID_EMOJI_ASSUMIR)
    return str(emoji) in (EMOJI_REACAO_PEDIDO, EMOJI_ASSUMIR)




# ==============================================================================
# 🖼️ IMAGENS / BANNERS (trocadas no site)
# ==============================================================================
IMAGENS_CONFIG: dict[str, tuple[str, str]] = {
    "painel_ticket": ("IMAGEM_BANNER_PAINEL", "Painel de ticket"),
    "suporte": ("IMAGEM_BANNER_SUPORTE", "Painel de suporte"),
    "parceria": ("IMAGEM_BANNER_PARCERIA", "Parcerias"),
    "login": ("IMAGEM_BANNER_LOGIN", "Ficha de login"),
    "regras_farm": ("IMAGEM_BANNER_REGRAS", "/farm (regras do farm)"),
    "metodos": ("IMAGEM_BANNER_PADRAO", "/diferenca (manual x script)"),
    "pagamento": ("IMAGEM_BANNER_PAGAMENTO", "Pagamento confirmado (Pix)"),
    "exploracao": ("IMAGEM_BANNER_EXPLORACAO", "/exploracao"),
    "feedback": ("IMAGEM_BANNER_FEEDBACK", "Pedido finalizado / entrega"),
    "feedback_galeria": ("IMAGEM_BANNER_FEEDBACK_GALERIA", "Banner do canal de feedback"),
    "pedido_script": ("IMAGEM_BANNER_PEDIDO_SCRIPT", "Pedido script"),
    "pedido_manual": ("IMAGEM_BANNER_PEDIDO_MANUAL", "Pedido manual"),
    "regras_servidor": ("IMAGEM_BANNER_REGRAS_SERVIDOR", "Regras do servidor"),
    "boasvindas": ("IMAGEM_BANNER_BOASVINDAS", "Boas-vindas"),
}


# ==============================================================================
# 🌐 CANTINHO (configuração pelo site)
# ==============================================================================
CAMPOS_CANTINHO = [
    dict(chave='cat_tickets', rotulo='Categoria dos tickets', grupo='Tickets', tipo='categoria', vars=['ID_CATEGORIA_TICKETS']),
    dict(chave='cat_finalizados', rotulo='Categoria dos finalizados', grupo='Tickets', tipo='categoria', vars=['ID_CATEGORIA_FINALIZADOS'], ajuda='Para onde o ticket vai depois do /feedback'),
    dict(chave='cat_demanda', rotulo='Categorias contadas na demanda', grupo='Tickets', tipo='categorias', vars=['CATEGORIAS_TICKET_DEMANDA']),
    dict(chave='canal_demanda', rotulo='Canal de voz da demanda', grupo='Tickets', tipo='voz', vars=['ID_CANAL_VOZ_DEMANDA']),
    dict(chave='canal_pedidos', rotulo='Canal de pedidos dos farms', grupo='Pedidos e farms', tipo='canal', vars=['ID_CANAL_PEDIDOS']),
    dict(chave='cargo_script', rotulo='Cargo Script', grupo='Pedidos e farms', tipo='cargo', vars=['ID_CARGO_EQUIPE_SCRIPT']),
    dict(chave='cargo_manual', rotulo='Cargo Manual', grupo='Pedidos e farms', tipo='cargo', vars=['ID_CARGO_EQUIPE_MANUAL']),
    dict(chave='cargo_farm', rotulo='Cargo Farm', grupo='Pedidos e farms', tipo='cargo', vars=['ID_CARGO_FARM', 'IDS_CARGOS_FARMS']),
    dict(chave='emoji_assumir', rotulo='Emoji de assumir pedido', grupo='Pedidos e farms', tipo='emoji', vars=['EMOJI_REACAO_PEDIDO', 'ID_EMOJI_REACAO_PEDIDO']),
    dict(chave='canal_feedback', rotulo='Canal de feedback', grupo='Feedback e entregas', tipo='canal', vars=['ID_CANAL_FEEDBACK'], ajuda='O /feedback manda o cliente para cá'),
    dict(chave='canal_entregas', rotulo='Canal de entregas', grupo='Feedback e entregas', tipo='canal', vars=['ID_CANAL_ENTREGAS']),
    dict(chave='cargo_owner', rotulo='Cargo da dona', grupo='Equipe e clientes', tipo='cargo', vars=['ID_CARGO_OWNER']),
    dict(chave='cargo_adm', rotulo='Cargo de administração', grupo='Equipe e clientes', tipo='cargo', vars=['ID_CARGO_ADM'], ajuda='Entra nos tickets e é marcado quando um abre'),
    dict(chave='cargos_equipe', rotulo='Cargos que podem usar os comandos', grupo='Equipe e clientes', tipo='cargos', vars=['IDS_CARGOS_EQUIPE']),
    dict(chave='cargo_cliente', rotulo='Cargo Cliente', grupo='Equipe e clientes', tipo='cargo', vars=['ID_CARGO_CLIENTE'], ajuda='Dado quando o Pix é confirmado'),
    dict(chave='cargo_fidelidade', rotulo='Cargo de fidelidade', grupo='Equipe e clientes', tipo='cargo', vars=['ID_CARGO_FIDELIDADE']),
    dict(chave='cargo_login', rotulo='Cargo de quem preencheu o login', grupo='Equipe e clientes', tipo='cargo', vars=['ID_CARGO_LOGIN_PREENCHIDO']),
    dict(chave='canal_logs', rotulo='Canal de logs', grupo='Servidor', tipo='canal', vars=['ID_CANAL_LOGS'], ajuda='Transcripts, convites e troca de foto'),
    dict(chave='canal_contador', rotulo='Canal do contador de membros', grupo='Servidor', tipo='voz', vars=['CANAL_CONTADOR_ID']),
    dict(chave='canal_regras', rotulo='Canal de regras', grupo='Servidor', tipo='canal', vars=['ID_CANAL_REGRAS_SERVIDOR']),
    dict(chave='canal_parceria', rotulo='Canal de parcerias', grupo='Parcerias', tipo='canal', vars=['ID_CANAL_PARCERIAS']),
    dict(chave='cargo_promotor', rotulo='Cargo de promotor', grupo='Parcerias', tipo='cargo', vars=['ID_CARGO_PROMOTOR']),
    dict(chave='cargo_parceiro', rotulo='Cargo de parceiro', grupo='Parcerias', tipo='cargo', vars=['ID_CARGO_PARCEIRO']),
    dict(chave='cargo_ping_parceria', rotulo='Cargo marcado na parceria', grupo='Parcerias', tipo='cargo', vars=['ID_CARGO_PING_PARCERIA']),
    dict(chave='canal_cores', rotulo='Canal de cores', grupo='Servidor', tipo='canal', vars=['ID_CANAL_CORES']),
    dict(chave='canal_servicos', rotulo='Canal de serviços', grupo='Servidor', tipo='canal', vars=['ID_CANAL_SERVICOS']),
    dict(chave='img_painel', rotulo='Painel de ticket', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_PAINEL']),
    dict(chave='img_suporte', rotulo='Painel de suporte', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_SUPORTE']),
    dict(chave='img_pedido_script', rotulo='Pedido script', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_PEDIDO_SCRIPT']),
    dict(chave='img_pedido_manual', rotulo='Pedido manual', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_PEDIDO_MANUAL']),
    dict(chave='img_login', rotulo='Ficha de login', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_LOGIN']),
    dict(chave='img_exploracao', rotulo='/exploracao', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_EXPLORACAO']),
    dict(chave='img_regras', rotulo='/farm', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_REGRAS']),
    dict(chave='img_padrao', rotulo='/diferenca', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_PADRAO']),
    dict(chave='img_pagamento', rotulo='Pagamento confirmado', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_PAGAMENTO']),
    dict(chave='img_feedback', rotulo='Pedido finalizado', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_FEEDBACK']),
    dict(chave='img_feedback_galeria', rotulo='Banner do canal de feedback', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_FEEDBACK_GALERIA']),
    dict(chave='img_regras_servidor', rotulo='Regras do servidor', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_REGRAS_SERVIDOR']),
    dict(chave='img_parceria', rotulo='Parcerias', grupo='Imagens', tipo='imagem', vars=['IMAGEM_BANNER_PARCERIA']),
]


async def _cantinho_abrir_ticket(interaction: discord.Interaction):
    """Botão "abrir ticket" dos modelos do site."""
    if await CANTINHO.usar_novo(interaction, "pedido"):
        return
    v = discord.ui.View(timeout=600)
    v.add_item(SeletorJogoSelect())
    await interaction.response.send_message(TX("_cantinho_abrir_ticket:resposta:c56552ec", "✿ Escolha o jogo do seu pedido."), view=v, ephemeral=True)


async def _cantinho_abrir_suporte(interaction: discord.Interaction):
    if await CANTINHO.usar_novo(interaction, "suporte"):
        return
    await interaction.response.send_message(
        TX("_cantinho_abrir_suporte:resposta:fa4335d0", "✿ Escolha o motivo e aperte **Enviar**."), view=FormularioSuporteSelectView(), ephemeral=True
    )


def _padroes_cantinho(guild: discord.Guild) -> dict:
    """Mensagens que o bot já usa, para servirem de ponto de partida no site."""
    return {
        "entrada": embed_para_msg(montar_embed_welcome(guild), "{user}"),
        "boost": embed_para_msg(montar_embed_boost(), "{user}"),
        "canal_entrada": str(ID_CANAL_BOASVINDAS or ""), "canal_boost": str(ID_CANAL_BOOST or ""),
        "modelos": [
            {"nome": "Painel de suporte", "msg": embed_para_msg(montar_embed_painel_suporte(), "", [
                {"rotulo": "Abrir suporte", "emoji": "", "acao": "suporte", "estilo": "cinza"}])},
            {"nome": "Vantagens do boost", "msg": embed_para_msg(montar_embed_seja_boost())},
        ],
        "entrega": ENTREGA_PADRAO,
        "painel": {"msg": embed_para_msg(montar_embed_painel_suporte()), "abertura": embed_para_msg(discord.Embed(color=COR_VERMELHO, description=modelo_texto_2(
            "TICKET", "ATENDIMENTO", "Olá {user}, seja bem-vindo(a) ao seu atendimento! Nossa equipe já foi notificada.",
            ["Atendimento: {opcao}\n{respostas}"])))},
        "cores": {"embeds": CORES_PADRAO, "linha": LINHA_COR_PADRAO, "menus": MENUS_PADRAO, "lista": _lista_cores_site(guild)},
        "entrega_antiga": ENTREGA_ANTIGA,
    }


# Catálogo dos textos que aparecem no site, em Cantinho > Textos. É gerado: "x" é o texto original.
TEXTOS_CANTINHO = [
    {'k': 'checar_permissao_global:resposta:b6088804', 'g': 'Aviso de quem não tem permissão', 'p': 'resposta', 'e': 0, 'x': "'❌ Apenas **Farms** e a **equipe** podem usar `/feedback`.'", 'v': []},
    {'k': 'checar_permissao_global:resposta:2d81fa18', 'g': 'Aviso de quem não tem permissão', 'p': 'resposta', 'e': 0, 'x': "'❌ Apenas a **dona** e a **equipe** podem usar este comando.'", 'v': []},
    {'k': 'registrar_abertura_ticket_mensal:resposta:71cd7693', 'g': 'Cliente ganhou o cargo de fidelidade', 'p': 'resposta', 'e': 0, 'x': "f'🍵 Parabéns {{membro}}! Você abriu **{{total_mes}} tickets** em `{{mes}}` e recebeu o cargo **{{nome_do_cargo}}** para descontos nos cupons de fidelidade!'", 'v': ['membro', 'total_mes', 'mes', 'nome_do_cargo']},
    {'k': 'CargosFarmView._alternar_cargo:resposta:d9ff57a2', 'g': 'Painel dos cargos de farm', 'p': 'resposta', 'e': 0, 'x': "'❌ Este botão só funciona dentro do servidor.'", 'v': []},
    {'k': 'CargosFarmView._alternar_cargo:resposta:7a5fbff4', 'g': 'Painel dos cargos de farm', 'p': 'resposta', 'e': 0, 'x': "f'❌ Cargo de {{nome_modalidade}} não encontrado. Avise a administração!'", 'v': ['nome_modalidade']},
    {'k': 'CargosFarmView._alternar_cargo:resposta:2f7f1047', 'g': 'Painel dos cargos de farm', 'p': 'resposta', 'e': 0, 'x': "f'🗑️ Cargo {{cargo}} removido!'", 'v': ['cargo']},
    {'k': 'CargosFarmView._alternar_cargo:resposta:24bbb0f1', 'g': 'Painel dos cargos de farm', 'p': 'resposta', 'e': 0, 'x': "f'✅ Cargo {{cargo}} adicionado com sucesso!'", 'v': ['cargo']},
    {'k': 'CargosFarmView._alternar_cargo:resposta:ddd4c0af', 'g': 'Painel dos cargos de farm', 'p': 'resposta', 'e': 0, 'x': "'❌ Não tenho permissão para gerenciar esse cargo. Verifique a hierarquia de cargos do bot!'", 'v': []},
    {'k': 'CargosFarmView.btn_cargo_manual:botao:51cb5d17', 'g': 'Painel dos cargos de farm', 'p': 'botao', 'e': 0, 'x': "'Cargo Manual'", 'v': [], 'alvo': ['CargosFarmView', 'btn_cargo_manual', 'label']},
    {'k': 'CargosFarmView.btn_cargo_script:botao:e85469e1', 'g': 'Painel dos cargos de farm', 'p': 'botao', 'e': 0, 'x': "'Cargo Script'", 'v': [], 'alvo': ['CargosFarmView', 'btn_cargo_script', 'label']},
    {'k': 'montar_embeds_regras_servidor:rodape:0ea04fd9', 'g': 'Regras do servidor', 'p': 'rodape', 'e': 2, 'x': "f'{NOME_LOJA} • Regras do Servidor'", 'v': []},
    {'k': 'montar_embed_galeria_feedback:cor:1', 'g': 'Galeria de feedback', 'p': 'cor', 'e': 1, 'x': 'COR_VERMELHO', 'v': []},
    {'k': 'FormularioTicketModal.on_submit:resposta:e7652ba0', 'g': 'Abertura do ticket de pedido', 'p': 'resposta', 'e': 0, 'x': "'❌ Este formulário só funciona em um servidor.'", 'v': []},
    {'k': 'FormularioTicketModal.on_submit:descricao:8530e784', 'g': 'Abertura do ticket de pedido', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('TICKET', 'ATENDIMENTO', f'Olá {{user}}, seja bem-vindo(a) ao seu ticket! Nossa equipe já foi notificada.', [f'Categoria: {{jogo}}\\n{{respostas}}'])", 'v': ['user', 'jogo', 'respostas']},
    {'k': 'FormularioTicketModal.on_submit:rodape:a23cd3ae', 'g': 'Abertura do ticket de pedido', 'p': 'rodape', 'e': 1, 'x': "'Use os botões abaixo para gerenciar o ticket'", 'v': []},
    {'k': 'FormularioTicketModal.on_submit:resposta:ac1dbebd', 'g': 'Abertura do ticket de pedido', 'p': 'resposta', 'e': 0, 'x': "f'✅ Ticket criado em {{ticket}}!'", 'v': ['ticket']},
    {'k': 'SeletorJogoSelect.__init__:placeholder:87eda9ec', 'g': 'Painel de abrir ticket', 'p': 'placeholder', 'e': 0, 'x': "'❜⪩⪨⠀﹒⠀selecione⠀﹒⠀seu⠀﹒⠀jogo﹒⠀✿९'", 'v': []},
    {'k': 'NovoPedidoView.novo_pedido:botao:b9b7cb36', 'g': 'Pedido finalizado (/feedback)', 'p': 'botao', 'e': 0, 'x': "'⚘१﹒⠀Fazer novo pedido﹑ 𖹭'", 'v': [], 'alvo': ['NovoPedidoView', 'novo_pedido', 'label']},
    {'k': 'NovoPedidoView.novo_pedido:resposta:29b85ed1', 'g': 'Pedido finalizado (/feedback)', 'p': 'resposta', 'e': 0, 'x': "'✿ Escolha o jogo do seu novo pedido e preencha o formulário. Um ticket novo será aberto pra você.'", 'v': []},
    {'k': 'ControlesTicketView.assumir_ticket:botao:b9c8e606', 'g': 'Abertura do ticket de pedido', 'p': 'botao', 'e': 0, 'x': "'Assumir ticket'", 'v': [], 'alvo': ['ControlesTicketView', 'assumir_ticket', 'label']},
    {'k': 'ControlesTicketView.assumir_ticket:resposta:2a05bfb5', 'g': 'Abertura do ticket de pedido', 'p': 'resposta', 'e': 0, 'x': "f'📌 {{user}} assumiu este ticket!'", 'v': ['user']},
    {'k': 'ViewBotaoLogin.abrir_formulario:botao:c0504346', 'g': '/login', 'p': 'botao', 'e': 0, 'x': "'⚘१﹒⠀Clique aqui﹑ 𖹭'", 'v': [], 'alvo': ['ViewBotaoLogin', 'abrir_formulario', 'label']},
    {'k': 'CopiarCodigoPixView.__init__:botao:132ac07d', 'g': 'Cobrança Pix', 'p': 'botao', 'e': 0, 'x': "'१⠀﹒⠀copiar codigo⠀﹒⠀⨳ᰍ'", 'v': []},
    {'k': 'CopiarCodigoPixView.copiar_codigo_callback:resposta:1d18118e', 'g': 'Cobrança Pix', 'p': 'resposta', 'e': 0, 'x': "'Não encontrei o código Pix para esta cobrança.'", 'v': []},
    {'k': 'montar_embed_mp:descricao:0adf1cfe', 'g': 'Cobrança Pix', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('PAGAMENTO', 'CONFIRMADO', 'O pagamento via Mercado Pago foi confirmado! Seu pedido já pode seguir para atendimento.', ['{servico_valor}', f'ID Mercado Pago: {{pagamento}}', f'Obrigado por fazer parte da {NOME_LOJA}'])", 'v': ['servico_valor', 'pagamento']},
    {'k': 'montar_embed_mp:descricao:c784ce98', 'g': 'Cobrança Pix', 'p': 'descricao', 'e': 2, 'x': "modelo_texto_2('PIX', 'EXPIRADO', 'Esta cobrança Pix no Mercado Pago não foi concluída dentro do prazo. Gere uma nova com /pix.', ['{servico_valor}'])", 'v': ['servico_valor']},
    {'k': 'montar_embed_mp:descricao:e76cdfbf', 'g': 'Cobrança Pix', 'p': 'descricao', 'e': 3, 'x': "modelo_texto_2('PIX', 'MERCADO PAGO', 'Escaneie o QR Code ou aperte o botão abaixo para pegar o Pix Copia e Cola.', ['{servico_valor}', f'Expira {{expira}} | ID: {{pagamento}}'])", 'v': ['servico_valor', 'expira', 'pagamento']},
    {'k': '_aplicar_mudanca_status_mp:resposta:98a8b3ae', 'g': 'Pagamento Pix confirmado', 'p': 'resposta', 'e': 0, 'x': "f'✅ <@{{cliente_id}}> Pagamento confirmado! Valor: **{{pagamento}}**.'", 'v': ['cliente_id', 'pagamento']},
    {'k': '_processar_parceria_on_message:resposta:85d550bb', 'g': 'Parcerias', 'p': 'resposta', 'e': 0, 'x': "f'❌ {{autor}}, apenas membros com o cargo <@&{ID_CARGO_PROMOTOR}> podem postar parcerias aqui!'", 'v': ['autor']},
    {'k': '_processar_parceria_on_message:descricao:14268f2a', 'g': 'Parcerias', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_1('PARCERIA', 'OBRIGADA', f'Muito obrigada pela parceria{{valor}}!', 'Renove daqui 2 dias.')", 'v': ['valor']},
    {'k': '_processar_parceria_on_message:botao:d7cb6bb6', 'g': 'Parcerias', 'p': 'botao', 'e': 0, 'x': "'Ver esta mensagem'", 'v': []},
    {'k': '_processar_parceria_on_message:botao:1cb8101b', 'g': 'Parcerias', 'p': 'botao', 'e': 0, 'x': "'Entrar no servidor'", 'v': []},
    {'k': '_processar_parceria_on_message:resposta:5f27cc01', 'g': 'Parcerias', 'p': 'resposta', 'e': 0, 'x': "f'<@&{ID_CARGO_PING_PARCERIA}>'", 'v': []},
    {'k': 'cmd_listpromotor:resposta:55090f38', 'g': '/listpromotor', 'p': 'resposta', 'e': 0, 'x': "'❌ Use este comando dentro do servidor.'", 'v': []},
    {'k': 'cmd_afk:resposta:ba7667a8', 'g': '/afk', 'p': 'resposta', 'e': 0, 'x': "f'💤 {{user}} agora está **AFK**: {{texto}}\\n-# Quando você mandar uma mensagem, eu tiro seu AFK automaticamente.'", 'v': ['user', 'texto']},
    {'k': '_processar_afk_on_message:resposta:392ccca8', 'g': 'AFK', 'p': 'resposta', 'e': 0, 'x': "f'👋 Bem-vindo(a) de volta, {{autor}}! Você ficou AFK por **{{desde}}**.'", 'v': ['autor', 'desde']},
    {'k': '_processar_afk_on_message:resposta:06f4994d', 'g': 'AFK', 'p': 'resposta', 'e': 0, 'x': "f'💤 **{{texto}}** está AFK: {{texto2}} (desde {{tempo}})'", 'v': ['texto', 'texto2', 'tempo']},
    {'k': 'cmd_pix:resposta:c8f31118', 'g': '/pix', 'p': 'resposta', 'e': 0, 'x': "'❌ Use este comando dentro de um canal de ticket.'", 'v': []},
    {'k': 'cmd_pix:resposta:5ef03875', 'g': '/pix', 'p': 'resposta', 'e': 0, 'x': "'❌ Valor inválido. Exemplo: `25,00` ou `15.50`.'", 'v': []},
    {'k': 'cmd_pix:resposta:ec96de5a', 'g': '/pix', 'p': 'resposta', 'e': 0, 'x': "f'❌ Erro ao gerar Pix: `{{erro}}`'", 'v': ['erro']},
    {'k': 'cmd_aprovar_farm:resposta:aad73540', 'g': '/aprovarfarm', 'p': 'resposta', 'e': 0, 'x': "'❌ Você não pode enviar isso para um bot.'", 'v': []},
    {'k': 'cmd_aprovar_farm:resposta:55090f38', 'g': '/aprovarfarm', 'p': 'resposta', 'e': 0, 'x': "'❌ Use este comando dentro do servidor.'", 'v': []},
    {'k': 'cmd_aprovar_farm:resposta:8a57b454', 'g': '/aprovarfarm', 'p': 'resposta', 'e': 0, 'x': "'❌ Cargo de farm não encontrado no servidor. Verifique se o cargo existe e se o bot está no servidor.'", 'v': []},
    {'k': 'cmd_aprovar_farm:titulo:b4b77b5f', 'g': '/aprovarfarm', 'p': 'titulo', 'e': 1, 'x': "'🍒 Formulário de Farm — Aprovado!'", 'v': []},
    {'k': 'cmd_aprovar_farm:descricao:213b3e0c', 'g': '/aprovarfarm', 'p': 'descricao', 'e': 1, 'x': "f'Olá, {{membro}}! Você **passou no formulário** da **Boo Tao Services** no servidor **{{servidor}}**.\\n\\nPara confirmar e receber o cargo **{{nome_do_cargo}}**, basta responder **`sim`** aqui neste PV!'", 'v': ['membro', 'servidor', 'nome_do_cargo']},
    {'k': 'cmd_aprovar_farm:cor:1', 'g': '/aprovarfarm', 'p': 'cor', 'e': 1, 'x': 'COR_VERMELHO', 'v': []},
    {'k': 'cmd_aprovar_farm:rodape:0c1bbafd', 'g': '/aprovarfarm', 'p': 'rodape', 'e': 1, 'x': "'Boo Tao Services • Confirmação de Farm'", 'v': []},
    {'k': 'cmd_aprovar_farm:resposta:5d6d9581', 'g': '/aprovarfarm', 'p': 'resposta', 'e': 0, 'x': "f'❌ Não consegui enviar mensagem no PV de {{membro}} (DM bloqueada).'", 'v': ['membro']},
    {'k': 'cmd_aprovar_farm:resposta:c5f25f5b', 'g': '/aprovarfarm', 'p': 'resposta', 'e': 0, 'x': "f'✅ Mensagem de aprovação enviada no PV de {{membro}} (cargo previsto: {{cargo_alvo}}). Aguardando responder **`sim`**.'", 'v': ['membro', 'cargo_alvo']},
    {'k': 'cmd_painel_cargos_farm:resposta:628e8fe0', 'g': '/painelcargosfarm', 'p': 'resposta', 'e': 0, 'x': "'❌ Canal inválido para enviar o painel.'", 'v': []},
    {'k': 'cmd_painel_cargos_farm:descricao:9bddb37f', 'g': '/painelcargosfarm', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_1('CARGOS', 'FARM', 'Clique nos botões abaixo para pegar ou remover seus cargos de atendimento.', 'Você pode ativar Manual, Script ou ambos.')", 'v': []},
    {'k': 'cmd_painel_cargos_farm:resposta:d6209371', 'g': '/painelcargosfarm', 'p': 'resposta', 'e': 0, 'x': "f'✅ Painel de cargos de farm enviado em {{mencao}}!'", 'v': ['mencao']},
    {'k': 'cmd_entrega:resposta:55090f38', 'g': '/entrega', 'p': 'resposta', 'e': 0, 'x': "'❌ Use este comando dentro do servidor.'", 'v': []},
    {'k': 'cmd_entrega:resposta:360f14ad', 'g': '/entrega', 'p': 'resposta', 'e': 0, 'x': "'❌ Anexe uma imagem (PNG, JPG, WEBP ou GIF).'", 'v': []},
    {'k': 'cmd_entrega:resposta:a1e11a98', 'g': '/entrega', 'p': 'resposta', 'e': 0, 'x': "f'❌ Não tenho permissão para postar em {{destino}}.'", 'v': ['destino']},
    {'k': 'cmd_entrega:resposta:6e52b27c', 'g': '/entrega', 'p': 'resposta', 'e': 0, 'x': "f'❌ Não consegui postar a entrega: {{erro}}'", 'v': ['erro']},
    {'k': 'cmd_entrega:resposta:c2208194', 'g': '/entrega', 'p': 'resposta', 'e': 0, 'x': "f'✅ Entrega postada: {{link}}'", 'v': ['link']},
    {'k': 'enviar_painel:resposta:da4b354c', 'g': '/painel', 'p': 'resposta', 'e': 0, 'x': "'✅ Enviando o painel...'", 'v': []},
    {'k': 'enviar_painel:descricao:eb1f7d62', 'g': '/painel', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('TICKET', 'SERVIÇOS', 'Abra seu ticket e veja seu orçamento. Antes, confira os canais abaixo.', [f'{{id_canal_servicos}} ﹒ Veja nossos preços.', 'Evite muitas menções no ticket, o bot já marca por você.'])", 'v': ['id_canal_servicos']},
    {'k': 'montar_embed_pedido:descricao:06713f2e', 'g': 'Pedido para os farms', 'p': 'descricao', 'e': 1, 'x': "f'** *❜❜*⠀﹒⠀<:hutao:1467229432615010316>꣑⠀﹒⠀`P` `E` `D` `I` `D` `O`⠀﹒⠀⏒⏒\\n＞＜⠀﹒⠀꒱꒱⠀﹒⠀SOLI__CITADO__⠀﹒⠀<a:v_bow:1580280726841204846> ᰍ\\n<:hutao1:1461473699529097268> १⠀﹒⠀⪩⠀﹒⠀Um novo pedido acaba de chegar! Reaja com {EMOJI_REACAO_PEDIDO}  para assumir o atendimento.\\n{SEP_TEXTO}\\n`01`ᰍ⠀﹒⠀❜`🍒`⠀﹒⠀`Serviço`:\\n⪩⠀﹒⠀{{servico}} ﹒ {{jogo}}\\n`02`ᰍ⠀﹒⠀❜`🍒`⠀﹒`Valor`:\\n⪩⠀﹒⠀{{valor}}\\n`03`ᰍ⠀﹒⠀❜`🍒`⠀﹒`Prazo`:\\n⪩⠀﹒⠀{{prazo}}\\n`04`ᰍ⠀﹒⠀❜`🍒`⠀﹒`Exploração`:\\n⪩⠀﹒⠀{{exploracao}}\\n`05`ᰍ⠀﹒⠀❜`🍒`⠀﹒`Restrições`:\\n⪩⠀﹒⠀{{restricoes}}\\n{SEP_TEXTO}\\n{MARCA_RODAPE_PEDIDO}⠀﹒⠀nf2u﹒ deco: damselette.y\\n{DECOR_FECHO_A}'", 'v': ['servico', 'jogo', 'valor', 'prazo', 'exploracao', 'restricoes']},
    {'k': 'montar_embed_pedido:rodape:ef6b7d02', 'g': 'Pedido para os farms', 'p': 'rodape', 'e': 1, 'x': "f'{NOME_LOJA} • Reaja para assumir'", 'v': []},
    {'k': 'criar_pedido_script:resposta:dfbfea78', 'g': '/pedidoscript', 'p': 'resposta', 'e': 0, 'x': "'❌ Canal inválido para postar o pedido.'", 'v': []},
    {'k': 'criar_pedido_script:resposta:f568faa6', 'g': '/pedidoscript', 'p': 'resposta', 'e': 0, 'x': "'❌ O cargo **Script** ainda não foi definido. Escolha no site, no Cantinho Boo.'", 'v': []},
    {'k': 'criar_pedido_script:resposta:0b3f8546', 'g': '/pedidoscript', 'p': 'resposta', 'e': 0, 'x': "f'❛❜⠀﹒⠀<:v_lacinho:1580280717093503148> ﹕<@&{ID_CARGO_EQUIPE_SCRIPT}>'", 'v': []},
    {'k': 'criar_pedido_script:resposta:086dec16', 'g': '/pedidoscript', 'p': 'resposta', 'e': 0, 'x': "f'✅ Pedido (**{{jogo}}** • **{{metodo}}**) postado em {{destino}} vinculado ao ticket {{ticket}}!'", 'v': ['jogo', 'metodo', 'destino', 'ticket']},
    {'k': 'criar_pedido_manual:resposta:dfbfea78', 'g': '/pedidomanual', 'p': 'resposta', 'e': 0, 'x': "'❌ Canal inválido para postar o pedido.'", 'v': []},
    {'k': 'criar_pedido_manual:resposta:a0c501ab', 'g': '/pedidomanual', 'p': 'resposta', 'e': 0, 'x': "'❌ O cargo **Manual** ainda não foi definido. Escolha no site, no Cantinho Boo.'", 'v': []},
    {'k': 'criar_pedido_manual:resposta:7d2ff624', 'g': '/pedidomanual', 'p': 'resposta', 'e': 0, 'x': "f'❛❜⠀﹒⠀<:v_lacinho:1580280717093503148> ﹕<@&{ID_CARGO_EQUIPE_MANUAL}>'", 'v': []},
    {'k': 'criar_pedido_manual:resposta:086dec16', 'g': '/pedidomanual', 'p': 'resposta', 'e': 0, 'x': "f'✅ Pedido (**{{jogo}}** • **{{metodo}}**) postado em {{destino}} vinculado ao ticket {{ticket}}!'", 'v': ['jogo', 'metodo', 'destino', 'ticket']},
    {'k': 'add_membro:resposta:781604ff', 'g': '/add_membro', 'p': 'resposta', 'e': 0, 'x': "f'✅ {{membro}} foi adicionado(a) ao ticket por {{user}}!'", 'v': ['membro', 'user']},
    {'k': 'remove_membro:resposta:4bd4560d', 'g': '/remove_membro', 'p': 'resposta', 'e': 0, 'x': "f'🚫 {{membro}} foi removido(a) do ticket por {{user}}!'", 'v': ['membro', 'user']},
    {'k': 'fechar_ticket:resposta:66f004f9', 'g': '/fechar', 'p': 'resposta', 'e': 0, 'x': "'❌ Este comando só pode ser usado dentro de um canal de ticket!'", 'v': []},
    {'k': 'fechar_ticket:resposta:2b5c27ed', 'g': '/fechar', 'p': 'resposta', 'e': 0, 'x': "'✿ Este ticket já está sendo fechado.'", 'v': []},
    {'k': 'fechar_ticket:descricao:0cef98a8', 'g': '/fechar', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('TICKET', 'FECHANDO', '🔒 Preparando o transcript...', [f'Tempo estimado: `{{estimativa}} segundos`', f'Fechando {{quando}}', f'Fechado por: {{user}}'])", 'v': ['estimativa', 'quando', 'user']},
    {'k': 'fechar_ticket:cor:1', 'g': '/fechar', 'p': 'cor', 'e': 1, 'x': 'COR_VERMELHO', 'v': []},
    {'k': 'fechar_ticket._botao_transcript_site:botao:64f579dc', 'g': '/fechar', 'p': 'botao', 'e': 0, 'x': "'Ver transcript no site'", 'v': []},
    {'k': 'fechar_ticket._botao_transcript_site:botao:f4040680', 'g': '/fechar', 'p': 'botao', 'e': 0, 'x': "'Baixar'", 'v': []},
    {'k': 'fechar_ticket:resposta:931165d1', 'g': '/fechar', 'p': 'resposta', 'e': 0, 'x': "f'📄 Transcript de **#{{nome_do_canal}}** (fechado por {{user}})'", 'v': ['nome_do_canal', 'user']},
    {'k': 'fechar_ticket:descricao:bad4b36d', 'g': '/fechar', 'p': 'descricao', 'e': 2, 'x': 'DESCRICAO_TRANSCRIPT_PV', 'v': []},
    {'k': 'fechar_ticket:cor:2', 'g': '/fechar', 'p': 'cor', 'e': 2, 'x': 'COR_VERMELHO', 'v': []},
    {'k': 'fechar_ticket:descricao:80773c1d', 'g': '/fechar', 'p': 'descricao', 'e': 3, 'x': "modelo_texto_2('TICKET', 'FECHADO', '✅ Transcript pronto!', [f'Este canal fecha {{quando}}'])", 'v': ['quando']},
    {'k': 'fechar_ticket:cor:3', 'g': '/fechar', 'p': 'cor', 'e': 3, 'x': 'COR_VERMELHO', 'v': []},
    {'k': 'concluido:resposta:6e8e23b9', 'g': '/feedback', 'p': 'resposta', 'e': 0, 'x': "'❌ Não achei quem abriu este ticket. Use o comando dentro do canal do ticket.'", 'v': []},
    {'k': 'concluido:descricao:ba185a78', 'g': '/feedback', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('PEDIDO', 'FINALIZADO', 'Sua opinião faz a diferença! Deixe uma avaliação no ' + '{guild_id}' + '.', ['Além de nos ajudar a melhorar, sua avaliação transmite confiança para novos clientes.', f'Obrigado por fazer parte da {NOME_LOJA}', f'Na sua avaliação, marque quem te atendeu: {{atendente}}', 'Quer fazer outro pedido? Aperte Fazer novo pedido aqui embaixo.'])", 'v': ['guild_id', 'atendente']},
    {'k': 'concluido:rodape:5222707a', 'g': '/feedback', 'p': 'rodape', 'e': 1, 'x': "'Boo Tao Services'", 'v': []},
    {'k': 'concluido:botao:b0cb8265', 'g': '/feedback', 'p': 'botao', 'e': 0, 'x': "'⚘१﹒⠀Avaliar atendimento﹑ 𖹭'", 'v': []},
    {'k': 'concluido:resposta:54ea7fac', 'g': '/feedback', 'p': 'resposta', 'e': 0, 'x': "'✅ Pedido marcado como concluído!'", 'v': []},
    {'k': 'cmd_login:descricao:19d57d46', 'g': '/login', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_1('FICHA', 'LOGIN', 'Preencha com suas informações para facilitar na hora de entrar na conta.', 'Se sua conta usa login Google, Twitter ou Facebook, crie um usuário no site oficial: [account.hoyoverse](https://account.hoyoverse.com/#/login?cb_route=account-overview)')", 'v': []},
    {'k': 'cmd_exploracao:descricao:eac58e30', 'g': '/exploracao', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_1('EXPLORAÇÃO', 'CAPTURAS', 'Envie capturas de tela da sua exploração, missões, end game e eventos.', 'Capturas falsas resultam em banimento imediato.')", 'v': []},
    {'k': 'cmd_farm:descricao:28c8ffa5', 'g': '/farm', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('FARM', 'REGRAS', 'Encaminhamos o seu pedido para o andamento do farm.', ['Sem conversas no privado', 'Sem pressão, respeite os prazos', 'Proibido qualquer desrespeito com o funcionário'])", 'v': []},
    {'k': 'cmd_diferenca:descricao:ffd4d1bd', 'g': '/diferenca', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('MÉTODOS', 'MANUAL VS SCRIPT', 'Entenda a diferença entre os dois métodos.', ['Manual: execução humana e cuidadosa na conta, com prazo maior conforme a demanda.', 'Script: execução automatizada, mais rápida, sujeita às condições do serviço.'])", 'v': []},
    {'k': 'cmd_renomear:resposta:66f004f9', 'g': '/renomear', 'p': 'resposta', 'e': 0, 'x': "'❌ Este comando só pode ser usado dentro de um canal de ticket!'", 'v': []},
    {'k': 'cmd_renomear:resposta:071de3da', 'g': '/renomear', 'p': 'resposta', 'e': 0, 'x': "'❌ Informe um nome válido para o canal.'", 'v': []},
    {'k': 'cmd_renomear:resposta:7a17e9b6', 'g': '/renomear', 'p': 'resposta', 'e': 0, 'x': "'❌ Não tenho permissão de **Gerenciar Canais** para renomear ou mover este ticket.'", 'v': []},
    {'k': 'cmd_renomear:resposta:eff0c9d4', 'g': '/renomear', 'p': 'resposta', 'e': 0, 'x': "f'❌ Não foi possível atualizar o canal agora: `{{erro}}`'", 'v': ['erro']},
    {'k': 'cmd_renomear:resposta:908aa285', 'g': '/renomear', 'p': 'resposta', 'e': 0, 'x': "f'✅ Ticket renomeado para **`#{{nome_final}}`**{{extra}} por {{user}}!'", 'v': ['nome_final', 'extra', 'user']},
    {'k': 'cmd_giros:resposta:0db0bc8d', 'g': '/giros', 'p': 'resposta', 'e': 0, 'x': "'❌ A quantidade de giros precisa ser maior que zero.'", 'v': []},
    {'k': 'cmd_giros:resposta:e38766cb', 'g': '/giros', 'p': 'resposta', 'e': 0, 'x': "'❌ O desconto deve ficar entre 0% e 99%.'", 'v': []},
    {'k': 'cmd_giros:descricao:a8c90c19', 'g': '/giros', 'p': 'descricao', 'e': 1, 'x': "f'**꣑𓍢⠀﹒⠀<:2_midias:1577712864720855121> ⠀﹒⠀CALCU__LADORA __⠀﹒⠀❜`𖹭`\\n⸺⠀﹒⠀`⪩⪨`⠀﹒⠀{{titulo_modo}}⠀﹒⠀<:Lunnotar:1571007172035346533> \\n﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\\n爱⠀﹒⠀<:__:1574458354225516666> ⠀﹒⠀`G` `I` `R` `O` `S`⠀﹒⠀＞\\n❜❜⠀﹒⠀<:__:1529714692522639440> ⠀﹒⠀⪩⠀﹒⠀ {{exploracao}} \\n<:BinaHeadpiece:1574885006260838520>  ⠀﹒⠀`↷`⠀﹒⠀{{nivel}}\\n﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\\n⪩⠀﹒⠀<:Primogem:1576781841392861246> ⠀﹕{{giros}}: {{total}}{{linha_desconto}}\\n﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\\n*`01`꣑⠀﹒⠀⏒⏒⠀﹒⠀valor para o farm: {{farm_normal}} .*\\n*`02`꣑⠀﹒⠀⏒⏒⠀﹒⠀valor para o farm se tiver desconto: {{farm_com_desconto}} .*\\nㅤ*𖹭ㅤㅤ︶͏⏝︶͏⏝︶͏⏝︶⏝︶ ⠀  𖹭*\\n                      ⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**'", 'v': ['titulo_modo', 'exploracao', 'nivel', 'giros', 'total', 'linha_desconto', 'farm_normal', 'farm_com_desconto']},
    {'k': 'cmd_giros:cor:1', 'g': '/giros', 'p': 'cor', 'e': 1, 'x': 'COR_VERMELHO', 'v': []},
    {'k': 'cmd_postar_regras:resposta:787c6355', 'g': '/postarregras', 'p': 'resposta', 'e': 0, 'x': "'❌ Canal de regras não encontrado.'", 'v': []},
    {'k': 'cmd_postar_regras:resposta:c8cd3934', 'g': '/postarregras', 'p': 'resposta', 'e': 0, 'x': "f'✅ Regras do servidor enviadas em {{destino}}!'", 'v': ['destino']},
    {'k': 'cmd_mensagem:resposta:623440fd', 'g': '/mensagem', 'p': 'resposta', 'e': 0, 'x': "'❌ Canal inválido para enviar mensagem.'", 'v': []},
    {'k': 'cmd_mensagem:resposta:aa7cedc3', 'g': '/mensagem', 'p': 'resposta', 'e': 0, 'x': "'❌ ID de figurinha inválido. Use apenas números (ex: `1234567890123456789`).'", 'v': []},
    {'k': 'cmd_mensagem:resposta:77cf691a', 'g': '/mensagem', 'p': 'resposta', 'e': 0, 'x': "'❌ Não encontrei essa figurinha (sticker) para o bot enviar.'", 'v': []},
    {'k': 'cmd_mensagem:resposta:6d56cbd5', 'g': '/mensagem', 'p': 'resposta', 'e': 0, 'x': "'❌ Informe um **texto/emoji**, um **ID de figurinha** ou um **arquivo**.'", 'v': []},
    {'k': 'cmd_mensagem:resposta:7884edb1', 'g': '/mensagem', 'p': 'resposta', 'e': 0, 'x': "f'✅ Enviado em {{destino}}!'", 'v': ['destino']},
    {'k': 'cmd_imagem_feedback:resposta:8db9d360', 'g': '/imagemfeedback', 'p': 'resposta', 'e': 0, 'x': "'❌ Canal de feedback não encontrado.'", 'v': []},
    {'k': 'cmd_imagem_feedback:resposta:8ff74fd5', 'g': '/imagemfeedback', 'p': 'resposta', 'e': 0, 'x': "f'✅ Imagem de feedback enviada/atualizada em {{destino}}!'", 'v': ['destino']},
    {'k': 'montar_embed_painel_suporte:descricao:09eb76ef', 'g': 'Painel de suporte', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('SUPORTE', 'ATENDIMENTO', 'Precisa de ajuda? Abra um atendimento abaixo.', ['Resgatar Recompensas ﹒ prêmios de boost ou eventos.', 'Parcerias ﹒ propostas de aliança e divulgação entre servidores.', 'Denúncias ﹒ quebra de regras ou comportamento inadequado.', 'Sugestões & Suporte Geral ﹒ dúvidas, ideias ou problemas.', 'Não abra tickets sem motivo; atendimentos ociosos podem ser fechados.'])", 'v': []},
    {'k': '_criar_canal_ticket_suporte:resposta:e7652ba0', 'g': 'Abertura do ticket de suporte', 'p': 'resposta', 'e': 0, 'x': "'❌ Este formulário só funciona em um servidor.'", 'v': []},
    {'k': '_criar_canal_ticket_suporte:descricao:dc1fffa9', 'g': 'Abertura do ticket de suporte', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('SUPORTE', 'ATENDIMENTO', f'Olá {{user}}, seja bem-vindo(a) ao seu atendimento! Nossa equipe já foi notificada.', [f'Motivo da abertura: {{motivo}}'])", 'v': ['user', 'motivo']},
    {'k': '_criar_canal_ticket_suporte:rodape:f12f694b', 'g': 'Abertura do ticket de suporte', 'p': 'rodape', 'e': 1, 'x': "'Boo Tao Services • Suporte'", 'v': []},
    {'k': '_criar_canal_ticket_suporte:resposta:ba0910c0', 'g': 'Abertura do ticket de suporte', 'p': 'resposta', 'e': 0, 'x': "f'✅ Ticket de suporte criado em {{ticket}}!'", 'v': ['ticket']},
    {'k': 'SelectMotivoSuporte.__init__:placeholder:2da51eec', 'g': 'Painel de suporte', 'p': 'placeholder', 'e': 0, 'x': "'» . ’▯ . Motivo da abertura *'", 'v': []},
    {'k': 'SelectMotivoSuporte.callback:resposta:165e481a', 'g': 'Painel de suporte', 'p': 'resposta', 'e': 0, 'x': "f'✨ Motivo selecionado: **{{motivo}}**. Agora clique em **Enviar** abaixo!'", 'v': ['motivo']},
    {'k': 'BotaoEnviarSuporte.__init__:botao:bd2918eb', 'g': 'Painel de suporte', 'p': 'botao', 'e': 0, 'x': "'Enviar'", 'v': []},
    {'k': 'BotaoEnviarSuporte.callback:resposta:423d1074', 'g': 'Painel de suporte', 'p': 'resposta', 'e': 0, 'x': "'❌ Selecione uma opção no menu acima antes de clicar em **Enviar**!'", 'v': []},
    {'k': 'PainelSuporteView.btn_abrir_suporte:botao:c7c12caf', 'g': 'Painel de suporte', 'p': 'botao', 'e': 0, 'x': "'१⠀﹒⠀Abrir Ticket⠀﹒⠀⨳ᰍ'", 'v': [], 'alvo': ['PainelSuporteView', 'btn_abrir_suporte', 'label']},
    {'k': 'PainelSuporteView.btn_abrir_suporte:descricao:4479c5c5', 'g': 'Painel de suporte', 'p': 'descricao', 'e': 1, 'x': "'**» . ’▯ . Motivo da abertura `*`\\n\\n🔘 **Suporte geral**\\n-# Opções não citadas abaixo\\n\\n🔘 **Denúncias**\\n-# venha com provas.\\n\\n🔘 **Parcerias**\\n-# Veja os requisitos.\\n\\n🔘 **intermediário/mid**\\n-# não negociei sozinho.\\n\\n🔘 **Recompensas**\\n-# Resgatar Sorteio e eventos.**'", 'v': []},
    {'k': 'PainelSuporteView.btn_abrir_suporte:cor:1', 'g': 'Painel de suporte', 'p': 'cor', 'e': 1, 'x': 'COR_VERMELHO', 'v': []},
    {'k': 'cmd_suporte:resposta:6fb6b9a8', 'g': '/suporte', 'p': 'resposta', 'e': 0, 'x': "'❌ Apenas a **dona** e a **equipe** podem enviar o painel de `/suporte`.'", 'v': []},
    {'k': 'cmd_suporte:resposta:628e8fe0', 'g': '/suporte', 'p': 'resposta', 'e': 0, 'x': "'❌ Canal inválido para enviar o painel.'", 'v': []},
    {'k': 'cmd_suporte:resposta:df2b2564', 'g': '/suporte', 'p': 'resposta', 'e': 0, 'x': "f'✅ Painel de suporte enviado em {{mencao}}!'", 'v': ['mencao']},
    {'k': 'cmd_calculadora:resposta:899fdc46', 'g': '/calculadora', 'p': 'resposta', 'e': 0, 'x': "'❌ Informe o `valor` (ou use o campo `expressao`).'", 'v': []},
    {'k': 'cmd_calculadora:resposta:cdf98632', 'g': '/calculadora', 'p': 'resposta', 'e': 0, 'x': "'❌ Não dá pra dividir por zero.'", 'v': []},
    {'k': 'cmd_calculadora:resposta:6c4c07a7', 'g': '/calculadora', 'p': 'resposta', 'e': 0, 'x': "'❌ Não entendi algum número ou a conta. Exemplos: `10000`, `1.500,50`, `32,5`, `2k`.'", 'v': []},
    {'k': 'cmd_calculadora:descricao:393aec67', 'g': '/calculadora', 'p': 'descricao', 'e': 1, 'x': "'**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀CAL__CULA__DORA⠀﹒<:__:1529714692522639440>'", 'v': []},
    {'k': 'cmd_calculadora:descricao:4ea47dc7', 'g': '/calculadora', 'p': 'descricao', 'e': 1, 'x': "'`01`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Resultado:'", 'v': []},
    {'k': 'cmd_calculadora:descricao:3e209fc6', 'g': '/calculadora', 'p': 'descricao', 'e': 1, 'x': "f'-# ꣑९⠀﹒⠀↷⠀﹒⠀`{{atual}}`'", 'v': ['atual']},
    {'k': 'cmd_calculadora:descricao:a2903585', 'g': '/calculadora', 'p': 'descricao', 'e': 1, 'x': "'`02`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Equivale a:'", 'v': []},
    {'k': 'cmd_calculadora:descricao:eaedbc46', 'g': '/calculadora', 'p': 'descricao', 'e': 1, 'x': "f'-# ꣑९⠀﹒⠀↷⠀﹒⠀`{{equivale}}%` do valor'", 'v': ['equivale']},
    {'k': 'cmd_calculadora:descricao:86323218', 'g': '/calculadora', 'p': 'descricao', 'e': 1, 'x': "'`03`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Restante (valor − resultado):'", 'v': []},
    {'k': 'cmd_calculadora:descricao:1d31372e', 'g': '/calculadora', 'p': 'descricao', 'e': 1, 'x': "f'-# ꣑९⠀﹒⠀↷⠀﹒⠀`{{restante}}`'", 'v': ['restante']},
    {'k': 'cmd_calculadora:descricao:70dd66df', 'g': '/calculadora', 'p': 'descricao', 'e': 1, 'x': "'︶͏⏝︶͏⏝︶͏⏝︶⏝︶'", 'v': []},
    {'k': 'cmd_calculadora:descricao:71d8f5d9', 'g': '/calculadora', 'p': 'descricao', 'e': 1, 'x': "'   ⠀⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**'", 'v': []},
    {'k': 'cmd_calculadora:cor:1', 'g': '/calculadora', 'p': 'cor', 'e': 1, 'x': 'COR_VERMELHO', 'v': []},
    {'k': 'cmd_calculadora:rodape:5eedf285', 'g': '/calculadora', 'p': 'rodape', 'e': 1, 'x': "'Boo Tao Services • Calculadora'", 'v': []},
    {'k': '_embed_log_convite:descricao:6d384b2e', 'g': 'Log de convites', 'p': 'descricao', 'e': 1, 'x': "f'**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀{{titulo}}⠀﹒<:__:1529714692522639440>'", 'v': ['titulo']},
    {'k': '_embed_log_convite:descricao:5e18d010', 'g': 'Log de convites', 'p': 'descricao', 'e': 1, 'x': "f'`0{{numero}}`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀{{rotulo}}:'", 'v': ['numero', 'rotulo']},
    {'k': '_embed_log_convite:descricao:bdf13ec8', 'g': 'Log de convites', 'p': 'descricao', 'e': 1, 'x': "f'-# ꣑९⠀﹒⠀↷⠀﹒⠀{{valor}}'", 'v': ['valor']},
    {'k': '_embed_log_convite:descricao:70dd66df', 'g': 'Log de convites', 'p': 'descricao', 'e': 1, 'x': "'︶͏⏝︶͏⏝︶͏⏝︶⏝︶'", 'v': []},
    {'k': '_embed_log_convite:descricao:71d8f5d9', 'g': 'Log de convites', 'p': 'descricao', 'e': 1, 'x': "'   ⠀⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**'", 'v': []},
    {'k': '_embed_log_convite:cor:1', 'g': 'Log de convites', 'p': 'cor', 'e': 1, 'x': 'COR_VERMELHO', 'v': []},
    {'k': '_embed_log_convite:rodape:2f543520', 'g': 'Log de convites', 'p': 'rodape', 'e': 1, 'x': "'Boo Tao Services • Convites'", 'v': []},
    {'k': '_log_convite_membro:descricao:283a91f7', 'g': 'Log de convites', 'p': 'descricao', 'e': 1, 'x': "f'**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀LOG DE CONVITE⠀﹒<:__:1529714692522639440>\\n`01`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Membro:\\n-# ꣑९⠀﹒⠀↷⠀﹒⠀{{membro}} (`{{member_id}}`)\\n`02`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Convidado por:\\n-# ꣑९⠀﹒⠀↷⠀﹒⠀{{convidado_por}}\\n`03`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Convite:\\n-# ꣑९⠀﹒⠀↷⠀﹒⠀{{convite}}\\n`04`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Conta criada:\\n-# ꣑९⠀﹒⠀↷⠀﹒⠀{{tempo}}\\n︶͏⏝︶͏⏝︶͏⏝︶⏝︶\\n   ⠀⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**'", 'v': ['membro', 'member_id', 'convidado_por', 'convite', 'tempo']},
    {'k': '_log_convite_membro:cor:1', 'g': 'Log de convites', 'p': 'cor', 'e': 1, 'x': 'COR_VERMELHO', 'v': []},
    {'k': '_log_convite_membro:rodape:45680aa5', 'g': 'Log de convites', 'p': 'rodape', 'e': 1, 'x': "f'Boo Tao Services • Membros: {{membros}}'", 'v': ['membros']},
    {'k': '_json_enviar:resposta:38f0bcfa', 'g': '/json', 'p': 'resposta', 'e': 0, 'x': "f'❌ JSON inválido: {{erro}} (linha {{linha}}, coluna {{coluna}}).'", 'v': ['erro', 'linha', 'coluna']},
    {'k': '_json_enviar:resposta:5396c97c', 'g': '/json', 'p': 'resposta', 'e': 0, 'x': "f'❌ Não consegui montar a mensagem: {{erro}}'", 'v': ['erro']},
    {'k': '_json_enviar:resposta:75ad3ed6', 'g': '/json', 'p': 'resposta', 'e': 0, 'x': "'❌ O JSON não tem `content` nem `embeds` para enviar.'", 'v': []},
    {'k': '_json_enviar:resposta:148d1161', 'g': '/json', 'p': 'resposta', 'e': 0, 'x': "'❌ Não tenho permissão para enviar nesse canal.'", 'v': []},
    {'k': '_json_enviar:resposta:c08a23f0', 'g': '/json', 'p': 'resposta', 'e': 0, 'x': "f'❌ O Discord recusou a mensagem: {{trecho}}'", 'v': ['trecho']},
    {'k': '_json_enviar:resposta:419cb604', 'g': '/json', 'p': 'resposta', 'e': 0, 'x': "f'✅ Mensagem enviada em {{mencao}}!'", 'v': ['mencao']},
    {'k': '_json_enviar:resposta:656bb953', 'g': '/json', 'p': 'resposta', 'e': 0, 'x': "f'⚠️ {{aviso}}'", 'v': ['aviso']},
    {'k': 'JsonEmbedModal.__init__:janela:fdb98142', 'g': '/json', 'p': 'janela', 'e': 0, 'x': "'Criar mensagem via JSON'", 'v': []},
    {'k': 'JsonEmbedModal.__init__:campo:0ba0a599', 'g': '/json', 'p': 'campo', 'e': 0, 'x': "'JSON (embeds / components)'", 'v': []},
    {'k': 'JsonEmbedModal.__init__:dica:aef12b20', 'g': '/json', 'p': 'dica', 'e': 0, 'x': '\'{"embeds":[{"description":"oi","color":14173432}]}\'', 'v': []},
    {'k': 'cmd_json:resposta:2df4be00', 'g': '/json', 'p': 'resposta', 'e': 0, 'x': "'❌ Canal inválido.'", 'v': []},
    {'k': 'cmd_json:resposta:5fd1e988', 'g': '/json', 'p': 'resposta', 'e': 0, 'x': "'❌ Arquivo grande demais (máx. 300 KB).'", 'v': []},
    {'k': 'cmd_limpar_cores:resposta:7f912d9e', 'g': '/limpar_cores', 'p': 'resposta', 'e': 0, 'x': "f'🧹 {{removidas}} cor(es) com cargo apagado removida(s).\\n'", 'v': ['removidas']},
    {'k': 'cmd_limpar_cores:resposta:ddb32d36', 'g': '/limpar_cores', 'p': 'resposta', 'e': 0, 'x': "f'✅ {{feitos}} painel(is) atualizado(s).'", 'v': ['feitos']},
    {'k': 'cmd_limpar_cores:resposta:afd4a8e9', 'g': '/limpar_cores', 'p': 'resposta', 'e': 0, 'x': "f'\\n⚠️ {{falhas}} painel(is) não consegui atualizar.'", 'v': ['falhas']},
    {'k': 'cmd_limpar_cores:resposta:26053c82', 'g': '/limpar_cores', 'p': 'resposta', 'e': 0, 'x': "f'\\n📊 Cores no menu: {{cargos_cores}}/{MAX_CORES}'", 'v': ['cargos_cores']},
    {'k': 'CoresSelect.__init__:opcao:1cc9be92', 'g': 'Menu de cores', 'p': 'opcao', 'e': 0, 'x': "'Nenhuma cor criada ainda'", 'v': []},
    {'k': 'CoresSelect.callback:resposta:7ebca420', 'g': 'Menu de cores', 'p': 'resposta', 'e': 0, 'x': "'❌ Só funciona dentro do servidor.'", 'v': []},
    {'k': 'CoresSelect.callback:resposta:c5e49d93', 'g': 'Menu de cores', 'p': 'resposta', 'e': 0, 'x': "'❌ Esse cargo de cor não existe mais.'", 'v': []},
    {'k': 'CoresSelect.callback:resposta:23af4980', 'g': 'Menu de cores', 'p': 'resposta', 'e': 0, 'x': "f'🗑️ Cor {{cargo}} removida.'", 'v': ['cargo']},
    {'k': 'CoresSelect.callback:resposta:1ddad640', 'g': 'Menu de cores', 'p': 'resposta', 'e': 0, 'x': "f'✨ Cor {{cargo}} aplicada!'", 'v': ['cargo']},
    {'k': 'CoresSelect.callback:resposta:fb50a7f9', 'g': 'Menu de cores', 'p': 'resposta', 'e': 0, 'x': "'❌ Não tenho permissão para mexer nesse cargo. Coloque o cargo do bot acima dos cargos de cor.'", 'v': []},
    {'k': 'CoresSelect.callback:resposta:bff6ae75', 'g': 'Menu de cores', 'p': 'resposta', 'e': 0, 'x': "'❌ Deu erro ao trocar a cor, tente de novo.'", 'v': []},
    {'k': 'cmd_cores:resposta:628e8fe0', 'g': '/cores', 'p': 'resposta', 'e': 0, 'x': "'❌ Canal inválido para enviar o painel.'", 'v': []},
    {'k': 'cmd_cores:resposta:36777d02', 'g': '/cores', 'p': 'resposta', 'e': 0, 'x': "'❌ Ainda não há cores. Crie a primeira com `/criar_cor` e depois use `/cores`.'", 'v': []},
    {'k': 'cmd_cores:resposta:a147987b', 'g': '/cores', 'p': 'resposta', 'e': 0, 'x': "f'✅ Painel de cores enviado em {{mencao}}!'", 'v': ['mencao']},
    {'k': 'cmd_criar_cor:resposta:55090f38', 'g': '/criar_cor', 'p': 'resposta', 'e': 0, 'x': "'❌ Use este comando dentro do servidor.'", 'v': []},
    {'k': 'cmd_criar_cor:resposta:343be5d6', 'g': '/criar_cor', 'p': 'resposta', 'e': 0, 'x': "f'❌ {{erro}}'", 'v': ['erro']},
    {'k': 'cmd_criar_cor:resposta:37f826db', 'g': '/criar_cor', 'p': 'resposta', 'e': 0, 'x': "'❌ Não tenho permissão de **Gerenciar Cargos**.'", 'v': []},
    {'k': 'cmd_criar_cor:resposta:2d24b0bc', 'g': '/criar_cor', 'p': 'resposta', 'e': 0, 'x': "f'❌ Erro ao criar o cargo: {{erro}}'", 'v': ['erro']},
    {'k': 'cmd_criar_cor:resposta:3393ea25', 'g': '/criar_cor', 'p': 'resposta', 'e': 0, 'x': "f'✅ Cargo {{cargo}} criado (`{{nome_do_cargo}}`, cor `{{cargo_color}}`).'", 'v': ['cargo', 'nome_do_cargo', 'cargo_color']},
    {'k': 'cmd_criar_cor:resposta:63ea3a61', 'g': '/criar_cor', 'p': 'resposta', 'e': 0, 'x': "f'\\n🎨 Adicionada ao painel de cores ({{feitos}} painel(is) atualizado(s)).'", 'v': ['feitos']},
    {'k': 'cmd_criar_cor:resposta:edf56ea1', 'g': '/criar_cor', 'p': 'resposta', 'e': 0, 'x': "'\\n⚠️ Nenhum painel salvo ainda. Envie um novo com `/cores` ou aponte o antigo com `/editarpainel_cor` (opção `mensagem`).'", 'v': []},
    {'k': 'cmd_criar_cor:resposta:afd4a8e9', 'g': '/criar_cor', 'p': 'resposta', 'e': 0, 'x': "f'\\n⚠️ {{falhas}} painel(is) não consegui atualizar.'", 'v': ['falhas']},
    {'k': 'cmd_remover_cor:resposta:55090f38', 'g': '/remover_cor', 'p': 'resposta', 'e': 0, 'x': "'❌ Use este comando dentro do servidor.'", 'v': []},
    {'k': 'cmd_remover_cor:resposta:f4b9b7cc', 'g': '/remover_cor', 'p': 'resposta', 'e': 0, 'x': "'❌ Esse cargo não está no painel de cores. Escolha um cargo que apareça no menu do `/cores`.'", 'v': []},
    {'k': 'cmd_remover_cor:resposta:ca5ff3cc', 'g': '/remover_cor', 'p': 'resposta', 'e': 0, 'x': "f'🗑️ Cor **{{nome_cargo}}** removida do painel ({{feitos}} painel(is) atualizado(s)).'", 'v': ['nome_cargo', 'feitos']},
    {'k': 'cmd_remover_cor:resposta:afd4a8e9', 'g': '/remover_cor', 'p': 'resposta', 'e': 0, 'x': "f'\\n⚠️ {{falhas}} painel(is) não consegui atualizar.'", 'v': ['falhas']},
    {'k': 'cmd_remover_cor:resposta:d90b1fa3', 'g': '/remover_cor', 'p': 'resposta', 'e': 0, 'x': "'\\n🧹 Cargo apagado do servidor.'", 'v': []},
    {'k': 'cmd_remover_cor:resposta:1c3fe9dd', 'g': '/remover_cor', 'p': 'resposta', 'e': 0, 'x': "'\\n⚠️ Não consegui apagar o cargo. Coloque o cargo do bot acima dele e dê a permissão **Gerenciar Cargos**.'", 'v': []},
    {'k': 'cmd_remover_cor:resposta:124e3483', 'g': '/remover_cor', 'p': 'resposta', 'e': 0, 'x': "f'\\n⚠️ Erro ao apagar o cargo: {{erro}}'", 'v': ['erro']},
    {'k': 'cmd_remover_cor:resposta:cd867acc', 'g': '/remover_cor', 'p': 'resposta', 'e': 0, 'x': "'\\nO cargo continua no servidor.'", 'v': []},
    {'k': 'cmd_editar_painel_cor:resposta:eccb2edf', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "'❌ Não entendi a `mensagem`. Mande o link da mensagem (botão direito → Copiar link) ou o ID dela estando no mesmo canal.'", 'v': []},
    {'k': 'cmd_editar_painel_cor:resposta:6949f4e9', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "'❌ Não achei essa mensagem (ou não tenho acesso).'", 'v': []},
    {'k': 'cmd_editar_painel_cor:resposta:59351404', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "'📌 Painel passou a ser acompanhado.'", 'v': []},
    {'k': 'cmd_editar_painel_cor:resposta:65227b12', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "'❌ Escolha o `cargo` para essa ação.'", 'v': []},
    {'k': 'cmd_editar_painel_cor:resposta:343be5d6', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "f'❌ {{erro}}'", 'v': ['erro']},
    {'k': 'cmd_editar_painel_cor:resposta:adfc66b0', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "'❌ Use um emoji normal (ex: 🍑). Emoji customizado não funciona no menu.'", 'v': []},
    {'k': 'cmd_editar_painel_cor:resposta:ee7a131e', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "f'❌ Já existe outra cor chamada **{{nome_final}}** no painel.'", 'v': ['nome_final']},
    {'k': 'cmd_editar_painel_cor:resposta:f21bb173', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "f'🎨 Cor {{cargo}} {{acao}}: {{nome_final}}'", 'v': ['cargo', 'acao', 'nome_final']},
    {'k': 'cmd_editar_painel_cor:resposta:52776c7e', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "'❌ Esse cargo não está no painel de cores.'", 'v': []},
    {'k': 'cmd_editar_painel_cor:resposta:6ba7a9b1', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "'❌ O painel precisa ter pelo menos 1 cor.'", 'v': []},
    {'k': 'cmd_editar_painel_cor:resposta:495704b7', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "f'🗑️ {{cargo}} saiu do painel (o cargo continua no servidor).'", 'v': ['cargo']},
    {'k': 'cmd_editar_painel_cor:resposta:ddb32d36', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "f'✅ {{feitos}} painel(is) atualizado(s).'", 'v': ['feitos']},
    {'k': 'cmd_editar_painel_cor:resposta:80ced90d', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "'⚠️ Nenhum painel salvo. Envie um novo com `/cores` ou use a opção `mensagem`.'", 'v': []},
    {'k': 'cmd_editar_painel_cor:resposta:89096d0a', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "f'⚠️ {{falhas}} painel(is) não consegui atualizar.'", 'v': ['falhas']},
    {'k': 'cmd_editar_painel_cor:resposta:be4f701d', 'g': '/editarpainel_cor', 'p': 'resposta', 'e': 0, 'x': "f'📊 Cores no menu: {{cargos_cores}}/{MAX_CORES}'", 'v': ['cargos_cores']},
    {'k': 'cmd_stats_farm:descricao:5145200e', 'g': '/statsfarm', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('STATS', 'FARM', f'{{farm}}', [f'Pedidos pegos: `{{plural}}`'])", 'v': ['farm', 'plural']},
    {'k': 'cmd_stats_farm:resposta:f7467f1d', 'g': '/statsfarm', 'p': 'resposta', 'e': 0, 'x': "'📭 Ainda não há pedidos registrados. A contagem começa a valer a partir de agora.'", 'v': []},
    {'k': 'cmd_stats_farm:descricao:06635811', 'g': '/statsfarm', 'p': 'descricao', 'e': 1, 'x': "modelo_texto_2('STATS', 'FARMS', 'Ranking de pedidos pegos.', '{linhas}')", 'v': ['linhas']},
    {'k': 'cmd_stats_farm:cor:1', 'g': '/statsfarm', 'p': 'cor', 'e': 1, 'x': 'COR_VERMELHO', 'v': []},
    {'k': 'cmd_stats_farm:rodape:7c03a187', 'g': '/statsfarm', 'p': 'rodape', 'e': 1, 'x': "'Boo Tao Services • Contagem desde o registro de pedidos'", 'v': []},
    {'k': 'montar_embed_boost:descricao:0a55db94', 'g': 'Mensagem de boost', 'p': 'descricao', 'e': 1, 'x': "f'**✿ᰍ⠀﹒⠀<a:v_bow:1580280726841204846> ⠀﹒⠀`B` `O` `O` `S` `T`⠀﹒⠀⩇⩇\\n𓄲⠀﹒⠀`🍄`१⠀﹒⠀REC__EBIDO__⠀﹒⠀❜୧\\n{SEP_TEXTO}\\n### ✿꣑⠀﹒*❜*<a:hutao_bye_bye:1581120156568920186> ﹒Muito __obrigada__ pelo Boost﹒*!*!\\n𓏵\\u200e⠀﹒⠀*✿ᰍ*⠀﹒⠀Seu apoio deixou a Boo Tao Services ainda mais especial⠀﹒⠀⏒⏒\\n <:HuTao_Adorable:1581129233139368117> ⠀﹒⠀❜`🍓`⠀﹒⠀Esperamos continuar contando com você por aqui.\\nObrigada por fazer parte da nossa comunidade﹒⠀*!*!⠀﹒⠀<:stardew_telefone:1581090438943871067> \\n{SEP_TEXTO}\\n-# *!*!⠀﹒⠀͏𝜚⠀﹒⠀nf2u: damselette.y⠀﹒⠀͏✿१\\n{DECOR_FECHO_B}'", 'v': []},
    {'k': 'montar_embed_seja_boost:descricao:38adc293', 'g': 'Vantagens do boost', 'p': 'descricao', 'e': 1, 'x': "f'**✿ᰍ⠀﹒⠀<a:v_bow:1580280726841204846> ⠀﹒⠀RECO__MPENSAS __⠀﹒⠀⩇⩇\\n𓄲⠀﹒⠀`🍄`१⠀﹒⠀`B` `O` `O` `S` `T` `S` ⠀﹒⠀❜୧\\n{SEP_TEXTO}\\n### ✿꣑⠀﹒*❜*<a:hutao_bye_bye:1581120156568920186> ﹒Confira as __vantagens__ de dar Boost﹒*!*!\\n<a:e_red_noodle:1558939792224297080> ⠀﹒⠀⩇⩇⠀﹒1 Boost: cargo <@&1425885452488937594> \\n<a:e_red_noodle:1558939792224297080> ⠀﹒⠀⩇⩇⠀﹒2 Boosts: cargo <@&1542309237642895421>\\n{SEP_TEXTO}\\n### ✿१⠀﹒⠀<:Hutao_Excited:1581138551691550861> ⠀﹒⠀`RECOMPENSAS`:\\n𓄲⠀﹒⠀`01`⠀﹒⠀<:v_lacinho:1580280717093503148> ⠀﹒⠀¹Boost: 5% OFF, cargo exclusivo, prioridade no atendimento e acesso duplo em sorteio﹒⠀*!*!⠀﹒⠀<:stardew_telefone:1581090438943871067> \\n𓄲⠀﹒⠀`02`⠀﹒⠀<:v_lacinho:1580280717093503148> ⠀﹒⠀²Boosts: 10% OFF, cargo Booster II, prioridade especial, acesso triplo em sorteios e promoções exclusivas﹒*!*!\\n{SEP_TEXTO}\\n{DECOR_FECHO_B}'", 'v': []},
    {'k': 'PainelBotaoDinamico.callback:resposta:102de139', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Este botão não existe mais.'", 'v': []},
    {'k': 'PainelBotaoDinamico.callback:resposta:c4d2c88b', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'\\u200b'", 'v': []},
    {'k': 'PainelBotaoDinamico.callback:descricao:c4d2c88b', 'g': '/setuptabelas', 'p': 'descricao', 'e': 1, 'x': "'\\u200b'", 'v': []},
    {'k': 'PainelBotaoDinamico.callback:resposta:2f20e4db', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Este botão não tem uma ação configurada.'", 'v': []},
    {'k': 'PainelBotaoDinamico._cargo:resposta:7d1a65f7', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ O cargo deste botão não foi encontrado.'", 'v': []},
    {'k': 'PainelBotaoDinamico._cargo:resposta:c744fe80', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Por segurança, botões não podem entregar cargos de administrador.'", 'v': []},
    {'k': 'PainelBotaoDinamico._cargo:resposta:cc9b12b4', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "f'✅ Você já tem o cargo {{cargo}}.'", 'v': ['cargo']},
    {'k': 'PainelBotaoDinamico._cargo:resposta:5fe17bc0', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "f'➖ Cargo {{cargo}} removido.'", 'v': ['cargo']},
    {'k': 'PainelBotaoDinamico._cargo:resposta:bbebe4ab', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "f'✅ Você recebeu o cargo {{cargo}}!'", 'v': ['cargo']},
    {'k': 'PainelBotaoDinamico._cargo:resposta:70c88198', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Não consigo mexer nesse cargo. Coloque o cargo do bot **acima** dele e dê a permissão *Gerenciar Cargos*.'", 'v': []},
    {'k': 'PainelBotaoDinamico._cargo:resposta:de0625c5', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Não deu para atualizar seu cargo agora. Tente de novo.'", 'v': []},
    {'k': 'embed_setup_painel:descricao:6bad18f2', 'g': '/setuptabelas', 'p': 'descricao', 'e': 1, 'x': "f'**Embed**\\n⪩⠀Título: {{valor}}\\n⪩⠀Descrição: {{valor2}} caracteres\\n⪩⠀Imagem: {{valor3}} • Thumbnail: {{valor4}}\\n\\n**Botões ({{pagamento}}/{MAX_BOTOES_PAINEL})**\\n{{lista}}\\n\\n**Publicado em:** {{publicado}}'", 'v': ['valor', 'valor2', 'valor3', 'valor4', 'pagamento', 'lista', 'publicado']},
    {'k': 'embed_setup_painel:titulo:8738d6cc', 'g': '/setuptabelas', 'p': 'titulo', 'e': 1, 'x': "f'Setup Tabelas {{slot}}'", 'v': ['slot']},
    {'k': '_ViewDoDono.interaction_check:resposta:5fb51eb9', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Este painel é de quem usou o comando.'", 'v': []},
    {'k': 'ModalEmbedPainel:janela:4f5da8bf', 'g': '/setuptabelas', 'p': 'janela', 'e': 0, 'x': "'Editar embed'", 'v': [], 'alvo': ['ModalEmbedPainel', '', 'title']},
    {'k': 'ModalEmbedPainel.__init__:campo:1aa89257', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Título (opcional)'", 'v': []},
    {'k': 'ModalEmbedPainel.__init__:campo:4c7ef474', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Descrição (aceita a decoração/emojis)'", 'v': []},
    {'k': 'ModalEmbedPainel.__init__:campo:dd5968ae', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Imagem grande (link, opcional)'", 'v': []},
    {'k': 'ModalEmbedPainel.__init__:campo:ffaa8b74', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Thumbnail (link, opcional)'", 'v': []},
    {'k': 'ModalEmbedPainel.__init__:campo:6aff8cb9', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Rodapé (opcional)'", 'v': []},
    {'k': 'ModalBotaoPainel.__init__:janela:f80b70d2', 'g': '/setuptabelas', 'p': 'janela', 'e': 0, 'x': "'Editar botão'", 'v': []},
    {'k': 'ModalBotaoPainel.__init__:janela:760508e3', 'g': '/setuptabelas', 'p': 'janela', 'e': 0, 'x': "'Novo botão'", 'v': []},
    {'k': 'ModalBotaoPainel.__init__:campo:d2f0f252', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Nome do botão'", 'v': []},
    {'k': 'ModalBotaoPainel.__init__:campo:e62b85c8', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Emoji do botão (opcional)'", 'v': []},
    {'k': 'ModalBotaoPainel.__init__:dica:79f8db19', 'g': '/setuptabelas', 'p': 'dica', 'e': 0, 'x': "'Ex.: 🔥 ou <:nome:123456789>'", 'v': []},
    {'k': 'ModalBotaoPainel.__init__:campo:16363519', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Cor: vermelho, cinza, azul ou verde'", 'v': []},
    {'k': 'ModalBotaoPainel.__init__:campo:eb192ddf', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Mensagem de confirmação (opcional)'", 'v': []},
    {'k': 'ModalBotaoPainel.__init__:campo:81d5e650', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Mensagem que a pessoa vai ver'", 'v': []},
    {'k': 'ModalBotaoPainel.__init__:campo:fca90807', 'g': '/setuptabelas', 'p': 'campo', 'e': 0, 'x': "'Título da mensagem (opcional)'", 'v': []},
    {'k': 'ModalBotaoPainel.on_submit:resposta:d63be228', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ O botão precisa de um nome ou de um emoji.'", 'v': []},
    {'k': 'ModalBotaoPainel.on_submit:resposta:206d1c3d', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Emoji inválido. Use um emoji comum ou um do servidor (ex.: `<:nome:123456789>`).'", 'v': []},
    {'k': 'ModalBotaoPainel.on_submit:resposta:7fbeaf76', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "f'❌ Limite de {MAX_BOTOES_PAINEL} botões por painel.'", 'v': []},
    {'k': 'EscolherAcaoView._escolheu:titulo:85ed51b4', 'g': '/setuptabelas', 'p': 'titulo', 'e': 1, 'x': "'Escolha o cargo'", 'v': []},
    {'k': 'EscolherAcaoView._escolheu:descricao:fb1c3356', 'g': '/setuptabelas', 'p': 'descricao', 'e': 1, 'x': "'Selecione o cargo que o botão vai entregar.'", 'v': []},
    {'k': 'EscolherAcaoView.voltar:botao:bb2e6967', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Voltar'", 'v': [], 'alvo': ['EscolherAcaoView', 'voltar', 'label']},
    {'k': 'EscolherCargoView.escolher:placeholder:85ed51b4', 'g': '/setuptabelas', 'p': 'placeholder', 'e': 0, 'x': "'Escolha o cargo'", 'v': [], 'alvo': ['EscolherCargoView', 'escolher', 'placeholder']},
    {'k': 'EscolherCargoView.escolher:resposta:7c52871f', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Esse cargo não pode ser entregue por botão (@everyone ou cargo de bot/integração).'", 'v': []},
    {'k': 'EscolherCargoView.escolher:resposta:4e7008eb', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Por segurança, botões não entregam cargos de administrador.'", 'v': []},
    {'k': 'EscolherCargoView.voltar:botao:bb2e6967', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Voltar'", 'v': [], 'alvo': ['EscolherCargoView', 'voltar', 'label']},
    {'k': 'SelecionarBotaoView.voltar:botao:bb2e6967', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Voltar'", 'v': [], 'alvo': ['SelecionarBotaoView', 'voltar', 'label']},
    {'k': 'PublicarCanalView.escolher:placeholder:1b3f9f59', 'g': '/setuptabelas', 'p': 'placeholder', 'e': 0, 'x': "'Escolha o canal para publicar'", 'v': [], 'alvo': ['PublicarCanalView', 'escolher', 'placeholder']},
    {'k': 'PublicarCanalView.escolher:resposta:2df4be00', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Canal inválido.'", 'v': []},
    {'k': 'PublicarCanalView.escolher:resposta:0adc0ca7', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Adicione pelo menos um botão antes de publicar.'", 'v': []},
    {'k': 'PublicarCanalView.escolher:resposta:043d3fc0', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Não tenho permissão para enviar mensagens nesse canal.'", 'v': []},
    {'k': 'PublicarCanalView.voltar:botao:bb2e6967', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Voltar'", 'v': [], 'alvo': ['PublicarCanalView', 'voltar', 'label']},
    {'k': 'PainelSetupView.editar_embed:botao:4f5da8bf', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Editar embed'", 'v': [], 'alvo': ['PainelSetupView', 'editar_embed', 'label']},
    {'k': 'PainelSetupView.adicionar:botao:b7c46d82', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Adicionar botão'", 'v': [], 'alvo': ['PainelSetupView', 'adicionar', 'label']},
    {'k': 'PainelSetupView.adicionar:resposta:7fbeaf76', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "f'❌ Limite de {MAX_BOTOES_PAINEL} botões por painel.'", 'v': []},
    {'k': 'PainelSetupView.adicionar:titulo:760508e3', 'g': '/setuptabelas', 'p': 'titulo', 'e': 1, 'x': "'Novo botão'", 'v': []},
    {'k': 'PainelSetupView.adicionar:descricao:f88b1479', 'g': '/setuptabelas', 'p': 'descricao', 'e': 1, 'x': "'Escolha o que o botão vai fazer quando alguém clicar.'", 'v': []},
    {'k': 'PainelSetupView.editar_botao:botao:f80b70d2', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Editar botão'", 'v': [], 'alvo': ['PainelSetupView', 'editar_botao', 'label']},
    {'k': 'PainelSetupView.editar_botao:resposta:d77e5afb', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Ainda não há botões.'", 'v': []},
    {'k': 'PainelSetupView.editar_botao:titulo:f80b70d2', 'g': '/setuptabelas', 'p': 'titulo', 'e': 1, 'x': "'Editar botão'", 'v': []},
    {'k': 'PainelSetupView.editar_botao:descricao:f358522c', 'g': '/setuptabelas', 'p': 'descricao', 'e': 1, 'x': "'Escolha qual botão editar.'", 'v': []},
    {'k': 'PainelSetupView.remover:botao:1c9a2625', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Remover botão'", 'v': [], 'alvo': ['PainelSetupView', 'remover', 'label']},
    {'k': 'PainelSetupView.remover:resposta:d77e5afb', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Ainda não há botões.'", 'v': []},
    {'k': 'PainelSetupView.remover:titulo:1c9a2625', 'g': '/setuptabelas', 'p': 'titulo', 'e': 1, 'x': "'Remover botão'", 'v': []},
    {'k': 'PainelSetupView.remover:descricao:53ff28e7', 'g': '/setuptabelas', 'p': 'descricao', 'e': 1, 'x': "'Escolha qual botão remover.'", 'v': []},
    {'k': 'PainelSetupView.previa:botao:4ef748d5', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Prévia'", 'v': [], 'alvo': ['PainelSetupView', 'previa', 'label']},
    {'k': 'PainelSetupView.publicar:botao:dabd426c', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Publicar'", 'v': [], 'alvo': ['PainelSetupView', 'publicar', 'label']},
    {'k': 'PainelSetupView.publicar:titulo:76d881ff', 'g': '/setuptabelas', 'p': 'titulo', 'e': 1, 'x': "'Publicar painel'", 'v': []},
    {'k': 'PainelSetupView.publicar:descricao:ec36f5b0', 'g': '/setuptabelas', 'p': 'descricao', 'e': 1, 'x': "'Escolha o canal onde o painel vai ser enviado.'", 'v': []},
    {'k': 'PainelSetupView.atualizar:botao:c9e6afce', 'g': '/setuptabelas', 'p': 'botao', 'e': 0, 'x': "'Atualizar publicada'", 'v': [], 'alvo': ['PainelSetupView', 'atualizar', 'label']},
    {'k': 'PainelSetupView.atualizar:resposta:eadb2ab4', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Este painel ainda não foi publicado. Use **Publicar**.'", 'v': []},
    {'k': 'PainelSetupView.atualizar:resposta:9c6221f5', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ A mensagem publicada foi apagada. Use **Publicar** de novo.'", 'v': []},
    {'k': 'PainelSetupView.atualizar:resposta:906bcb82', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Não tenho permissão para editar a mensagem.'", 'v': []},
    {'k': '_abrir_setup_painel:resposta:55090f38', 'g': '/setuptabelas', 'p': 'resposta', 'e': 0, 'x': "'❌ Use este comando dentro do servidor.'", 'v': []},
    {'k': '_cantinho_abrir_ticket:resposta:c56552ec', 'g': 'Botão de abrir ticket dos modelos', 'p': 'resposta', 'e': 0, 'x': "'✿ Escolha o jogo do seu pedido.'", 'v': []},
    {'k': '_cantinho_abrir_suporte:resposta:fa4335d0', 'g': 'Botão de abrir suporte dos modelos', 'p': 'resposta', 'e': 0, 'x': "'✿ Escolha o motivo e aperte **Enviar**.'", 'v': []},
]

LISTAS_CANTINHO = [
    dict(chave="giros_script_abaixo", rotulo="Giros Script, exploração baixa", tipo="precos", alvo=PACOTES_GIROS["script"]["abaixo"]),
    dict(chave="giros_script_acima", rotulo="Giros Script, exploração alta", tipo="precos", alvo=PACOTES_GIROS["script"]["acima"]),
    dict(chave="giros_manual_abaixo", rotulo="Giros Manual, exploração baixa", tipo="precos", alvo=PACOTES_GIROS["manual"]["abaixo"]),
    dict(chave="giros_manual_acima", rotulo="Giros Manual, exploração alta", tipo="precos", alvo=PACOTES_GIROS["manual"]["acima"]),
    dict(chave="pix_minutos", rotulo="Minutos até o Pix expirar", tipo="numero", var="EXPIRACAO_PIX_MINUTOS"),
    dict(chave="meta_tickets", rotulo="Tickets no mês para ganhar o cargo de fidelidade", tipo="numero", var="META_TICKETS_MES"),
    dict(chave="nome_demanda", rotulo="Nome do canal de demanda (o número vai no fim)", tipo="texto", var="PREFIXO_DEMANDA"),
    dict(chave="nome_membros", rotulo="Nome do canal de membros (o número vai no fim)", tipo="texto", var="PREFIXO_NOME"),
]



CANTINHO = Cantinho(
    bot, globals(), CAMPOS_CANTINHO, padroes=_padroes_cantinho,
    textos=TEXTOS_CANTINHO, listas=LISTAS_CANTINHO, formulario=FORMULARIO_PADRAO, guild_padrao="",
    abrir_ticket=_cantinho_abrir_ticket, abrir_suporte=_cantinho_abrir_suporte, extra=_acao_cores_site,
)


# ==============================================================================
# 🚀 INICIALIZAÇÃO
# ==============================================================================
if __name__ == "__main__":
    token_final = TOKEN or os.getenv("DISCORD_TOKEN")
    if not token_final:
        raise RuntimeError(
            "Defina a variável de ambiente DISCORD_TOKEN antes de rodar o bot."
        )
    try:
        bot.run(token_final.strip())
    except discord.PrivilegedIntentsRequired:
        print(
            "\n❌ ERRO: intents privilegiados desligados.\n"
            "Abra discord.com/developers → seu app → Bot → Privileged Gateway Intents\n"
            "e LIGUE 'Server Members Intent' e 'Message Content Intent'. Salve e reinicie.\n",
            flush=True,
        )
        raise SystemExit(1)
    except discord.LoginFailure:
        print(
            "\n❌ ERRO: token inválido. Gere um novo em Developer Portal → Bot → Reset Token\n"
            "e cole na variável DISCORD_TOKEN (sem aspas e sem espaços).\n",
            flush=True,
        )
        raise SystemExit(1)
    except Exception as e:
        import traceback

        print(f"\n❌ ERRO ao iniciar o bot: {type(e).__name__}: {e}\n", flush=True)
        traceback.print_exc()
        raise SystemExit(1)
