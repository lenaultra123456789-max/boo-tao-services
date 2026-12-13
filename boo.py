import ast
import asyncio
import base64
import inspect
import io
import json
import math
import operator
import os
import random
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
    1460796011286106330,  # ID do cargo Staff / Equipe
}

# Usuários com permissão TOTAL em todos os comandos (por ID, sem depender de cargo)
IDS_USUARIOS_TOTAL = {
    1417364418618069084,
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
            aviso = "❌ Apenas **Farms** e a **equipe** podem usar `/feedback`."
        else:
            aviso = "❌ Apenas a **dona** e a **equipe** podem usar este comando."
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

ID_CANAL_TERMOS_FARM = 0
ID_CARGO_TERMOS_FARM = 1460736116364677331

CATEGORIAS_TICKET_DEMANDA: tuple[int, ...] = ()  # /definir_categorias
ID_CANAL_VOZ_DEMANDA = 0
PREFIXO_DEMANDA = "⩇⩇﹒demanda﹒⚘१﹕"

ID_CATEGORIA_TICKETS = 0
ID_CANAL_PEDIDOS = 0
ID_CANAL_LOGS = 0
ID_CANAL_TERMOS = 0
ID_CARGO_STAFF = 1572131517826605068
ID_CANAL_ENTREGAS = 0
ID_CANAL_FEEDBACK = 0
ID_CANAL_FEEDBACK_5_ESTRELAS = 0

# ==============================================================================
# 🤝 CONFIGURAÇÕES DE PARCERIA
# ==============================================================================
ID_CANAL_PARCERIAS = 0  # /definir_canal_parceria
ID_CARGO_PING_PARCERIA = 1473089409799946319
ID_CARGO_PARCEIRO = 1478016451616047185
ID_CARGO_PROMOTOR = 1568424915303141386
ID_CARGO_LOGIN_PREENCHIDO = 1466081617620504793  # cargo dado a quem preenche a Ficha de Login

IMAGEM_BANNER_PARCERIA = ""
ID_CATEGORIA_FINALIZADOS = 0
ID_CARGO_OWNER = 1460795857644421190
ID_CARGO_ADM = 1460796011286106330
ID_CARGO_CLIENTE = 1485359647392141392

ID_CARGO_EQUIPE_SCRIPT = 0
ID_CARGO_EQUIPE_MANUAL = 0

CANAL_CONTADOR_ID = 0
PREFIXO_NOME = "⩇⩇﹒membros﹒⚘१﹕"

ultimos_atendimentos: dict[int, dict] = {}
pedidos_ativos: dict[int, int] = {}
responsaveis_ticket: dict[int, list[int]] = {}
_lock_demanda = asyncio.Lock()

# ==============================================================================
# 🎨 EMOJIS E IMAGENS
# ==============================================================================
EMOJI_ASSUMIR = "<a:hutaolick1:1511450421263208460>"  # /definir_emoji_assumir_pedido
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
IMAGEM_BANNER_TERMOS_FARM = ""

COR_EMBED = COR_VERMELHO

OPCOES_JOGO_PEDIDO = [
    app_commands.Choice(name="Genshin", value="Genshin"),
    app_commands.Choice(name="Honkai", value="Honkai"),
    app_commands.Choice(name="Wuthering Waves", value="Wuthering Waves"),
    app_commands.Choice(name="Zenless", value="Zenless"),
]

PACOTES_GIROS = {
    "script": {
        "abaixo": {5: 8.00, 10: 14.00, 20: 24.00, 30: 34.00, 40: 44.00, 50: 54.00, 60: 64.00},
        "acima":  {5: 9.00, 10: 18.00, 20: 28.80, 30: 38.80, 40: 48.80, 50: 58.80, 60: 68.80},
    },
    "manual": {
        "abaixo": {5: 9.00, 10: 18.00, 20: 28.80, 30: 38.80, 40: 48.80, 50: 58.80, 60: 68.80},
        "acima":  {5: 9.00, 10: 23.00, 20: 33.00, 30: 46.00, 40: 56.00, 50: 66.00, 60: 76.00},
    },
}


def calcular_valor_giros(quantidade: int, metodo: str, exploracao: str) -> float:
    tabela = PACOTES_GIROS[metodo][exploracao]
    if quantidade in tabela:
        base = tabela[quantidade]
    elif quantidade < 5:
        base = quantidade * (tabela[5] / 5)
    elif quantidade < 60:
        faixas = sorted(tabela.keys())
        for i in range(len(faixas) - 1):
            q1, q2 = faixas[i], faixas[i + 1]
            if q1 < quantidade < q2:
                unit = (tabela[q2] - tabela[q1]) / (q2 - q1)
                base = tabela[q1] + (quantidade - q1) * unit
                break
    else:
        unit_60 = tabela[60] / 60
        base = quantidade * unit_60

    if quantidade > 70:
        base *= 1.20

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


async def salvar_dados_avaliacao_ticket(
    canal_id: int,
    guild_id: int,
    canal_nome: str,
    cliente_id: int | None,
    responsaveis_ids: list[int],
):
    await init_db_loja()
    ids_unicos = list(dict.fromkeys(responsaveis_ids))
    responsaveis_ticket[canal_id] = ids_unicos
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            """
            INSERT OR REPLACE INTO avaliacoes_ticket (
                canal_id, guild_id, canal_nome, cliente_id, responsaveis_json
            ) VALUES (?, ?, ?, ?, ?)
            """,
            (
                canal_id,
                guild_id,
                canal_nome,
                cliente_id,
                json.dumps(ids_unicos),
            ),
        )
        await db.commit()


async def buscar_dados_avaliacao_ticket(canal_id: int) -> dict | None:
    await init_db_loja()
    async with aiosqlite.connect(DB_LOJA) as db:
        async with db.execute(
            """
            SELECT canal_id, guild_id, canal_nome, cliente_id, responsaveis_json
            FROM avaliacoes_ticket
            WHERE canal_id = ?
            """,
            (canal_id,),
        ) as cur:
            row = await cur.fetchone()
    if not row:
        return None
    return {
        "canal_id": row[0],
        "guild_id": row[1],
        "canal_nome": row[2],
        "cliente_id": row[3],
        "responsaveis_ids": json.loads(row[4] or "[]"),
    }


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


async def resolver_canal_avaliacao(canal_id: int, avaliador_id: int) -> int:
    """Os botões de estrela voltam com canal_id=0 depois de reiniciar o bot.
    Nesse caso, usa o último ticket fechado desse cliente."""
    if canal_id:
        return canal_id
    await init_db_loja()
    async with aiosqlite.connect(DB_LOJA) as db:
        async with db.execute(
            "SELECT canal_id FROM avaliacoes_ticket WHERE cliente_id = ? "
            "ORDER BY rowid DESC LIMIT 1",
            (avaliador_id,),
        ) as cur:
            row = await cur.fetchone()
    return row[0] if row else 0


async def registrar_avaliacao_farm(canal_id: int, avaliador_id: int, estrelas: int):
    if not canal_id:
        return
    try:
        dados = await buscar_dados_avaliacao_ticket(canal_id)
        ids = list(dict.fromkeys(responsaveis_ticket.get(canal_id, [])))
        if dados:
            for uid in dados["responsaveis_ids"]:
                if uid not in ids:
                    ids.append(uid)
        if not ids:
            return
        async with aiosqlite.connect(DB_LOJA) as db:
            for farm_id in ids:
                await db.execute(
                    "INSERT OR REPLACE INTO farm_avaliacoes "
                    "(canal_id, farm_id, avaliador_id, estrelas, registrado_em) "
                    "VALUES (?, ?, ?, ?, ?)",
                    (
                        canal_id,
                        farm_id,
                        avaliador_id,
                        estrelas,
                        datetime.now(timezone.utc).isoformat(),
                    ),
                )
            await db.commit()
    except Exception as e:
        print(f"Erro ao registrar avaliação do ticket {canal_id}: {e}")


async def buscar_stats_farms() -> dict[int, dict]:
    await init_db_loja()
    stats: dict[int, dict] = {}
    async with aiosqlite.connect(DB_LOJA) as db:
        async with db.execute(
            "SELECT farm_id, COUNT(*) FROM farm_pedidos GROUP BY farm_id"
        ) as cur:
            for farm_id, qtd in await cur.fetchall():
                stats[farm_id] = {"pedidos": qtd, "avaliacoes": 0, "media": 0.0, "cinco": 0}
        async with db.execute(
            "SELECT farm_id, COUNT(*), AVG(estrelas), "
            "SUM(CASE WHEN estrelas = 5 THEN 1 ELSE 0 END) "
            "FROM farm_avaliacoes GROUP BY farm_id"
        ) as cur:
            for farm_id, qtd, media, cinco in await cur.fetchall():
                s = stats.setdefault(
                    farm_id, {"pedidos": 0, "avaliacoes": 0, "media": 0.0, "cinco": 0}
                )
                s["avaliacoes"] = qtd
                s["media"] = float(media or 0)
                s["cinco"] = int(cinco or 0)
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
                        f"🍵 Parabéns {membro.mention}! Você abriu **{total_mes} tickets** em `{mes}` e recebeu o cargo **{cargo.name}** para descontos nos cupons de fidelidade!"
                    )
            except discord.Forbidden:
                print("Sem permissão para adicionar o cargo de fidelidade.")

    return total_mes


# ==============================================================================
# 📜 TERMOS DOS FARMS (MÚLTIPLOS EMBEDS + BOTÃO PERSISTENTE)
# ==============================================================================
def montar_embeds_termos_farm() -> list[discord.Embed]:
    # Textos-modelo (troque o conteúdo). O botão "Aceito os termos"
    # (AceitarTermosFarmView) fica na mesma mensagem e entrega o cargo ID_CARGO_TERMOS_FARM.
    embed_guia = discord.Embed(description=texto_placeholder_2("GUIA", "FARM"))
    embed_termos_1 = discord.Embed(description=texto_placeholder_1("TERMOS", "FARM"))
    embed_termos_2 = discord.Embed(description=texto_placeholder_2("TERMOS", "FARM"))
    embed_termos_2.set_image(url=IMAGEM_BANNER_TERMOS_FARM)
    embed_termos_2.set_footer(text=f"{NOME_LOJA} • Termos dos Farms")
    return [embed_guia, embed_termos_1, embed_termos_2]


class CargosFarmView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    async def _alternar_cargo(
        self, interaction: discord.Interaction, cargo_id: int, nome_modalidade: str
    ):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "❌ Este botão só funciona dentro do servidor.", ephemeral=True
            )
            return

        cargo = interaction.guild.get_role(cargo_id)
        if not cargo:
            await interaction.response.send_message(
                f"❌ Cargo de {nome_modalidade} não encontrado. Avise a administração!",
                ephemeral=True,
            )
            return

        try:
            if cargo in interaction.user.roles:
                await interaction.user.remove_roles(
                    cargo, reason=f"Removeu cargo de Farm {nome_modalidade}"
                )
                await interaction.response.send_message(
                    f"🗑️ Cargo {cargo.mention} removido!", ephemeral=True
                )
            else:
                await interaction.user.add_roles(
                    cargo, reason=f"Assumiu cargo de Farm {nome_modalidade}"
                )
                await interaction.response.send_message(
                    f"✅ Cargo {cargo.mention} adicionado com sucesso!", ephemeral=True
                )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Não tenho permissão para gerenciar esse cargo. Verifique a hierarquia de cargos do bot!",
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


class AceitarTermosFarmView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="१⠀﹒⠀Aceito os termos",
        style=discord.ButtonStyle.secondary,
        emoji="<:bina:1571014572889083994>",
        custom_id="damselette_aceitar_termos_farm",
    )
    async def btn_aceitar_termos(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message(
                "❌ Este botão só funciona dentro do servidor.", ephemeral=True
            )
            return

        cargo = interaction.guild.get_role(ID_CARGO_TERMOS_FARM)
        if not cargo:
            await interaction.response.send_message(
                "❌ Não encontrei o cargo configurado. Avise a administração!",
                ephemeral=True,
            )
            return

        if cargo in interaction.user.roles:
            await interaction.response.send_message(
                f"🍒 Você já aceitou os termos e possui o cargo {cargo.mention}!",
                ephemeral=True,
            )
            return

        try:
            await interaction.user.add_roles(
                cargo, reason="Aceitou os Termos de Farm da Boo Tao Services"
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Não tenho permissão para entregar esse cargo. Verifique se o cargo do bot está acima dele!",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            f"✅ Termos aceitos com sucesso! Você recebeu o cargo {cargo.mention}. Bom trabalho!",
            ephemeral=True,
        )


# ==============================================================================
# 💎 TERMOS DO CLIENTE (MÚLTIPLOS EMBEDS)
# ==============================================================================
ID_CANAL_TERMOS_CLIENTE = 0
EMOJI_TERMOS_CLIENTE = "<:ColumbinaHeart:1559531697777807390>"

ID_CANAL_REGRAS_SERVIDOR = 0
ID_CANAL_CUPONS = 1558679093355085904
IMAGEM_BANNER_REGRAS_SERVIDOR = ""
IMAGEM_BANNER_FEEDBACK_GALERIA = ""
IMAGEM_BANNER_CUPONS = ""


# ==============================================================================
# 📋 REGRAS DO SERVIDOR, AVALIAÇÃO NO PV E CUPONS SEMANAIS
# ==============================================================================
def montar_embeds_regras_servidor() -> list[discord.Embed]:
    embed_topo = discord.Embed(description=texto_placeholder_1("REGRAS", "SERVIDOR"))
    embed_regras = discord.Embed(description=texto_placeholder_2("REGRAS", "GERAIS"))
    embed_regras.set_image(url=IMAGEM_BANNER_REGRAS_SERVIDOR)
    embed_regras.set_footer(text=f"{NOME_LOJA} • Regras do Servidor")
    return [embed_topo, embed_regras]


def montar_embed_galeria_feedback() -> discord.Embed:
    embed = discord.Embed(color=COR_VERMELHO)
    embed.set_image(url=IMAGEM_BANNER_FEEDBACK_GALERIA)
    return embed


def montar_embed_avalie_pv(nome_canal: str, nome_guild: str) -> discord.Embed:
    embed = discord.Embed(
        description=modelo_texto_1(
            "AVALIE",
            "ATENDIMENTO",
            f"Seu ticket #{nome_canal} no servidor {nome_guild} foi encerrado!",
            "Avalie nosso atendimento clicando nas estrelas abaixo (de 1 até 5 estrelas).",
        )
    )
    embed.set_image(url=IMAGEM_BANNER_FEEDBACK_GALERIA)
    embed.set_footer(text=f"{NOME_LOJA} • Avaliação de Atendimento")
    return embed


def montar_embed_cupons_fixos() -> discord.Embed:
    embed = discord.Embed(
        description=modelo_texto_2(
            "CUPONS",
            "OFICIAIS",
            "texto pequeno de informação.",
            ["CUPOM – 00% OFF", "CUPOM – 00% OFF", "CUPOM – 00% OFF"],
        )
    )
    embed.set_image(url=IMAGEM_BANNER_CUPONS)
    embed.set_footer(text=f"{NOME_LOJA} • Cupons Oficiais")
    return embed


DESCONTOS_CUPOM_TERCA = (5, 8, 9, 7, 10)


def escolher_desconto_cupom_terca(codigo_anterior: str | None = None) -> int:
    opcoes = list(DESCONTOS_CUPOM_TERCA)
    if codigo_anterior:
        m = re.match(r"TERCA(\d+)-", codigo_anterior)
        if m and int(m.group(1)) in opcoes:
            opcoes.remove(int(m.group(1)))  # não repete o desconto da semana passada
    return random.choice(opcoes)


def gerar_codigo_cupom_terca(desconto: int) -> str:
    sufixo = "".join(random.choices("ABCDEFGHJKLMNPQRSTUVWXYZ23456789", k=6))
    return f"TERCA{desconto}-{sufixo}"


def montar_embed_cupom_terca(codigo: str, desconto: int) -> discord.Embed:
    embed = discord.Embed(
        description=modelo_texto_1(
            "CUPOM",
            "TERÇA",
            f"Cupom exclusivo para clientes: {codigo} ({desconto}% OFF)!",
            "Assim que alguém abrir um ticket este cupom é excluído; se ninguém abrir até segunda-feira, ele também é excluído.",
        )
    )
    embed.set_image(url=IMAGEM_BANNER_CUPONS)
    embed.set_footer(text=f"{NOME_LOJA} • Cupom Semanal de Terça ({desconto}% OFF)")
    return embed


async def init_db_cupons_terca():
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS cupom_terca_ativo (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                codigo TEXT NOT NULL,
                canal_id INTEGER NOT NULL,
                mensagem_id INTEGER NOT NULL,
                semana_iso TEXT NOT NULL,
                ativo INTEGER NOT NULL DEFAULT 1
            )
            """
        )
        await db.commit()


# ==============================================================================
# 📝 FORMULÁRIO DE TICKET, LOGIN E VIEWS PERSISTENTES
# ==============================================================================
class FormularioTicketModal(discord.ui.Modal):
    def __init__(self, jogo_selecionado: str):
        super().__init__(title=f"Abrir Ticket: {jogo_selecionado}")
        self.jogo = jogo_selecionado

        self.cupom = discord.ui.TextInput(
            label="୨ . Possui cupom de desconto?",
            placeholder="Se sim digite aqui, caso contrário digite Não",
            required=True,
            max_length=50,
        )
        self.servico = discord.ui.TextInput(
            label="୨ . Qual o tipo de serviço desejado?",
            placeholder="Ex: giros, exploração, farm, build...",
            style=discord.TextStyle.paragraph,
            required=True,
            max_length=300,
        )
        self.metodo = discord.ui.TextInput(
            label="୨ . Método desejado (Script ou Manual)?",
            placeholder="Script (mais rápido) ou Manual (seguro)",
            required=True,
            max_length=30,
        )
        self.banner = discord.ui.TextInput(
            label="୨ . O pedido é para este banner?",
            placeholder="Sim (dias restantes) ou Não",
            required=True,
            max_length=100,
        )
        self.personagens = discord.ui.TextInput(
            label="୨ . Deseja taxa de prioridade?",
            placeholder="Reduz o prazo de entrega em 25%",
            required=True,
            max_length=100,
        )

        for item in (
            self.cupom,
            self.servico,
            self.metodo,
            self.banner,
            self.personagens,
        ):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        guild = interaction.guild
        if not guild:
            await interaction.response.send_message(
                "❌ Este formulário só funciona em um servidor.", ephemeral=True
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
        for nome_jogo in ("genshin", "star rail", "honkai", "zenless", "wuthering"):
            if nome_jogo in jogo_limpo:
                jogo_limpo = nome_jogo
                break
        else:
            jogo_limpo = re.sub(r"[^a-z0-9-]+", "-", jogo_limpo).strip("-")

        nome_canal = f"🍒・{jogo_limpo}"
        canal_ticket = await guild.create_text_channel(
            name=nome_canal[:100],
            category=categoria if isinstance(categoria, discord.CategoryChannel) else None,
            overwrites=overwrites,
            topic=f"Ticket de {interaction.user.id} | Jogo: {self.jogo}",
        )

        if isinstance(interaction.user, discord.Member):
            await registrar_abertura_ticket_mensal(interaction.user, canal_ticket)
        await excluir_cupom_terca_ativo("ticket aberto por cliente")

        embed_resumo = discord.Embed(
            description=modelo_texto_2(
                "TICKET",
                "ATENDIMENTO",
                f"Olá {interaction.user.mention}, seja bem-vindo(a) ao seu ticket! Nossa equipe já foi notificada.",
                [
                    f"Categoria: {self.jogo}",
                    f"Cupom de desconto: {self.cupom.value}",
                    f"Serviço desejado: {self.servico.value}",
                    f"Método: {self.metodo.value}",
                    f"Para este banner?: {self.banner.value}",
                    f"Taxa de prioridade: {self.personagens.value}",
                ],
            )
        )
        embed_resumo.set_footer(text="Use os botões abaixo para gerenciar o ticket")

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
            f"✅ Ticket criado em {canal_ticket.mention}!", ephemeral=True
        )


class SeletorJogoSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(
                label="꣑९⠀﹒⠀Genshin impact⠀﹒⠀⏒⏒",
                description="Exploração, missões, farm, abismo...",
            ),
            discord.SelectOption(
                label="꣑९⠀﹒⠀Honkai: Star Rail⠀﹒⠀⏒⏒",
                description="Missões, universo simulado, farm...",
            ),
            discord.SelectOption(
                label="꣑९⠀﹒⠀Zenless Zone Zero⠀﹒⠀⏒⏒",
                description="Comissões, defesa shiyu, farm...",
            ),
            discord.SelectOption(
                label="꣑९⠀﹒⠀Wuthering Waves⠀﹒⠀⏒⏒",
                description="Exploração, ecos, torre...",
            ),
        ]
        super().__init__(
            placeholder="❜⪩⪨⠀﹒⠀selecione⠀﹒⠀seu⠀﹒⠀jogo﹒⠀✿९",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="select_jogo_damsalette",
        )

    async def callback(self, interaction: discord.Interaction):
        jogo = self.values[0]
        await interaction.response.send_modal(FormularioTicketModal(jogo))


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
            f"📌 {interaction.user.mention} assumiu este ticket!"
        )


class ModalLoginCliente(discord.ui.Modal, title="Ficha de Login"):
    servidor_jogo = discord.ui.TextInput(
        label="01 • Servidor",
        placeholder="Ex.: América, Europa, Ásia...",
        required=True,
        max_length=100,
    )
    usuario_jogo = discord.ui.TextInput(
        label="02 • Email / User",
        placeholder="Digite o e-mail ou usuário da conta...",
        required=True,
        max_length=100,
    )
    senha_jogo = discord.ui.TextInput(
        label="03 • Senha",
        placeholder="Digite a senha da conta...",
        required=True,
        max_length=100,
    )
    observacoes_jogo = discord.ui.TextInput(
        label="04 • Observações",
        placeholder="Ex.: não mexa na build, não gaste resinas...",
        style=discord.TextStyle.paragraph,
        required=False,
        max_length=400,
    )

    async def on_submit(self, interaction: discord.Interaction):
        obs = self.observacoes_jogo.value or "Nenhuma observação informada."
        embed_login = discord.Embed(
            description=(
                f"**01⠀﹒⠀𖹭⠀﹒⠀﹕Servidor﹕﹕\n"
                f"𓄲⠀﹒⠀{self.servidor_jogo.value}\n\n"
                f"02⠀﹒⠀𖹭⠀﹒⠀﹕Email/user﹕﹕\n"
                f"𓄲⠀﹒⠀```{self.usuario_jogo.value}```\n\n"
                f"03⠀﹒⠀𖹭⠀﹒⠀﹕Senha﹕﹕\n"
                f"𓄲⠀﹒⠀```{self.senha_jogo.value}```\n\n"
                f"04⠀﹒⠀𖹭⠀﹒⠀﹕Observações﹕﹕\n"
                f"𓄲⠀﹒⠀```{obs}```**"
            ),
            color=COR_VERMELHO,
        )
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
            label="१⠀﹒⠀copiar codigo⠀﹒⠀⨳ᰍ",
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
                "Não encontrei o código Pix para esta cobrança.",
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
            description=modelo_texto_2(
                "PAGAMENTO",
                "CONFIRMADO",
                "O pagamento via Mercado Pago foi confirmado! Seu pedido já pode seguir para atendimento.",
                [
                    servico_valor,
                    f"ID Mercado Pago: {dados['payment_id']}",
                    f"Obrigado por fazer parte da {NOME_LOJA}",
                ],
            )
        )
        embed.set_image(url=IMAGEM_BANNER_PAGAMENTO)
        return embed

    if status in ("cancelled", "expired", "rejected"):
        return discord.Embed(
            description=modelo_texto_2(
                "PIX",
                "EXPIRADO",
                "Esta cobrança Pix no Mercado Pago não foi concluída dentro do prazo. Gere uma nova com /pix.",
                [servico_valor, f"Confira os termos em {mencao_termos()}"],
            )
        )

    embed = discord.Embed(
        description=modelo_texto_2(
            "PIX",
            "MERCADO PAGO",
            "Escaneie o QR Code ou aperte o botão abaixo para pegar o Pix Copia e Cola.",
            [
                servico_valor,
                f"Expira {ts_exp} | ID: {dados['payment_id']}",
                f"Confira os termos em {mencao_termos()}",
            ],
        )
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
            f"✅ <@{cliente_id}> Pagamento confirmado! Valor: **{formatar_brl_mp(dados['valor'])}**."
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
# 📊 DEMANDA DE TICKETS (CANAL DE VOZ + /demanda)
# ==============================================================================
# Canais dentro das categorias de ticket que NÃO são tickets (não entram na demanda)
NOMES_FORA_DEMANDA = ("entrega", "sorteio")


def canal_conta_na_demanda(canal: discord.abc.GuildChannel) -> bool:
    if ID_CANAL_ENTREGAS and canal.id == ID_CANAL_ENTREGAS:
        return False
    nome = canal.name.lower()
    return not any(trecho in nome for trecho in NOMES_FORA_DEMANDA)


async def obter_tickets_abertos_no_mes() -> int:
    mes = datetime.now(timezone.utc).strftime("%Y-%m")
    await init_db_loja()
    async with aiosqlite.connect(DB_LOJA) as db:
        async with db.execute(
            "SELECT COALESCE(SUM(quantidade), 0) FROM tickets_mensais WHERE ano_mes = ?",
            (mes,),
        ) as cur:
            row = await cur.fetchone()
    return int(row[0]) if row else 0


def calcular_demanda_tickets(total: int) -> tuple[str, str, str, int]:
    if total <= 20:
        return "🟢", "Baixa", "Atendimento tranquilo e fila sob controle.", COR_VERMELHO
    if total <= 30:
        return (
            "🟠",
            "Moderada",
            "Movimento subindo; vale ficar de olho na fila.",
            COR_VERMELHO,
        )
    return (
        "🔴",
        "Alta",
        "Demanda intensa; o tempo de resposta pode aumentar.",
        COR_VERMELHO,
    )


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
        super().__init__(command_prefix="!", intents=intents)

    async def setup_hook(self):
        await init_db_loja()
        await init_db_cores()
        await carregar_config()  # valores dos comandos /definir_*
        await init_db_paineis()
        self.add_dynamic_items(PainelBotaoDinamico)  # botões dos painéis /setuptabelas
        self.add_view(PainelTicketView())
        self.add_view(ControlesTicketView())
        self.add_view(ViewBotaoLogin())
        self.add_view(AceitarTermosFarmView())
        self.add_view(CargosFarmView())
        self.add_view(ViewBotaoCadastroFarm())
        self.add_view(ViewBotaoTopicoPedidos())
        self.add_view(CopiarCodigoPixView())
        self.add_view(TabelaValoresPrincipalView())
        self.add_view(PainelSuporteView())
        self.add_view(CoresView())

        self.usuario_eh_equipe = usuario_eh_equipe

        try:
            await retomar_pagamentos_pendentes_mp()
        except Exception as e:
            print(f"Erro ao retomar pagamentos Mercado Pago pendentes: {e}")

        await init_db_cupons_terca()
        self.add_view(AvaliacaoEstrelasView("ticket", canal_id=0))
        if not atualizar_contador.is_running():
            atualizar_contador.start()
        if not verificar_cupom_terca_semanal.is_running():
            verificar_cupom_terca_semanal.start()
        self.tree.interaction_check = checar_permissao_global
        await self.tree.sync()


bot = BooTaoBot()





async def enviar_feedback_5_estrelas_no_canal(
    avaliador: discord.abc.User, canal_id: int
):
    dados = await buscar_dados_avaliacao_ticket(canal_id)
    responsaveis_ids = list(dict.fromkeys(responsaveis_ticket.get(canal_id, [])))
    canal_nome = str(canal_id)

    if dados:
        canal_nome = dados["canal_nome"]
        for uid in dados["responsaveis_ids"]:
            if uid not in responsaveis_ids:
                responsaveis_ids.append(uid)

    if responsaveis_ids:
        mencoes_responsaveis = ", ".join(f"<@{uid}>" for uid in responsaveis_ids)
    else:
        mencoes_responsaveis = "a equipe da Boo Tao Services"

    id_canal_5 = ID_CANAL_FEEDBACK_5_ESTRELAS or ID_CANAL_FEEDBACK
    if not id_canal_5:
        return
    canal_destino = bot.get_channel(id_canal_5)
    if canal_destino is None:
        try:
            canal_destino = await bot.fetch_channel(id_canal_5)
        except Exception:
            canal_destino = None

    if not isinstance(canal_destino, discord.TextChannel):
        return

    linha_ticket = (
        f"\n-# ꣑९⠀﹒⠀↷⠀﹒⠀Ticket: `#{canal_nome}`"
        if canal_nome != str(canal_id)
        else ""
    )
    embed_5_estrelas = discord.Embed(
        description=modelo_texto_1(
            "FEEDBACK",
            "NOVO",
            f"{avaliador.mention} avaliou o serviço feito por {mencoes_responsaveis}!",
            "Nota: ⭐⭐⭐⭐⭐ (5/5)" + (f" ﹒ Ticket: `#{canal_nome}`" if canal_nome != str(canal_id) else ""),
        )
    )
    embed_5_estrelas.set_image(url=IMAGEM_BANNER_FEEDBACK_GALERIA)
    embed_5_estrelas.set_footer(text="Boo Tao Services • Avaliação 5 Estrelas")

    await canal_destino.send(
        embed=embed_5_estrelas,
        allowed_mentions=discord.AllowedMentions(users=True),
    )


class AvaliacaoEstrelasView(discord.ui.View):
    def __init__(self, canal_nome: str, canal_id: int = 0):
        super().__init__(timeout=None)
        self.canal_nome = canal_nome
        self.canal_id = canal_id

    async def _registrar_estrela(self, interaction: discord.Interaction, qtd: int):
        estrelas = "⭐" * qtd
        canal_real = await resolver_canal_avaliacao(self.canal_id, interaction.user.id)
        await registrar_avaliacao_farm(canal_real, interaction.user.id, qtd)
        if qtd == 5:
            await enviar_feedback_5_estrelas_no_canal(
                avaliador=interaction.user, canal_id=canal_real
            )
        await interaction.response.send_message(
            f"💜 Obrigado por avaliar com **{estrelas} ({qtd}/5)** referente ao ticket **`#{self.canal_nome}`**!",
            ephemeral=True,
        )

    @discord.ui.button(
        label="1",
        emoji="⭐",
        style=discord.ButtonStyle.secondary,
        custom_id="avaliar_1_estrela",
    )
    async def estrela_1(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self._registrar_estrela(interaction, 1)

    @discord.ui.button(
        label="2",
        emoji="⭐",
        style=discord.ButtonStyle.secondary,
        custom_id="avaliar_2_estrelas",
    )
    async def estrela_2(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self._registrar_estrela(interaction, 2)

    @discord.ui.button(
        label="3",
        emoji="⭐",
        style=discord.ButtonStyle.secondary,
        custom_id="avaliar_3_estrelas",
    )
    async def estrela_3(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self._registrar_estrela(interaction, 3)

    @discord.ui.button(
        label="4",
        emoji="⭐",
        style=discord.ButtonStyle.secondary,
        custom_id="avaliar_4_estrelas",
    )
    async def estrela_4(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self._registrar_estrela(interaction, 4)

    @discord.ui.button(
        label="5",
        emoji="⭐",
        style=discord.ButtonStyle.primary,
        custom_id="avaliar_5_estrelas",
    )
    async def estrela_5(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await self._registrar_estrela(interaction, 5)


async def excluir_cupom_terca_ativo(motivo: str):
    await init_db_cupons_terca()
    async with aiosqlite.connect(DB_LOJA) as db:
        async with db.execute(
            "SELECT codigo, canal_id, mensagem_id FROM cupom_terca_ativo WHERE id = 1 AND ativo = 1"
        ) as cur:
            row = await cur.fetchone()
        if not row:
            return
        _, canal_id, mensagem_id = row
        await db.execute("UPDATE cupom_terca_ativo SET ativo = 0 WHERE id = 1")
        await db.commit()

    canal = bot.get_channel(canal_id)
    if canal is None:
        try:
            canal = await bot.fetch_channel(canal_id)
        except Exception:
            canal = None
    if isinstance(canal, discord.TextChannel):
        try:
            msg = await canal.fetch_message(mensagem_id)
            await msg.delete()
        except Exception:
            pass
    print(f"[Cupom Terça] Cupom excluído ({motivo}).")


async def soltar_cupom_terca_agora(
    canal_destino: discord.TextChannel | None = None, forcar: bool = False
) -> int | None:
    await init_db_cupons_terca()
    agora_br = datetime.now(timezone(timedelta(hours=-3)))
    semana_iso = agora_br.strftime("%G-W%V")

    async with aiosqlite.connect(DB_LOJA) as db:
        async with db.execute(
            "SELECT semana_iso, ativo, codigo FROM cupom_terca_ativo WHERE id = 1"
        ) as cur:
            row = await cur.fetchone()

    if not forcar and row and row[0] == semana_iso:
        return

    if row and row[1] == 1:
        await excluir_cupom_terca_ativo("renovação de terça-feira")

    destino = canal_destino
    if not isinstance(destino, discord.TextChannel):
        c = bot.get_channel(ID_CANAL_CUPONS)
        if c is None:
            try:
                c = await bot.fetch_channel(ID_CANAL_CUPONS)
            except Exception:
                c = None
        if isinstance(c, discord.TextChannel):
            destino = c

    if not isinstance(destino, discord.TextChannel):
        return

    desconto = escolher_desconto_cupom_terca(row[2] if row else None)
    codigo = gerar_codigo_cupom_terca(desconto)
    msg = await destino.send(embed=montar_embed_cupom_terca(codigo, desconto))

    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            """
            INSERT INTO cupom_terca_ativo (id, codigo, canal_id, mensagem_id, semana_iso, ativo)
            VALUES (1, ?, ?, ?, ?, 1)
            ON CONFLICT(id) DO UPDATE SET
                codigo = excluded.codigo,
                canal_id = excluded.canal_id,
                mensagem_id = excluded.mensagem_id,
                semana_iso = excluded.semana_iso,
                ativo = 1
            """,
            (codigo, destino.id, msg.id, semana_iso),
        )
        await db.commit()
    print(f"[Cupom Terça] Novo cupom {codigo} ({desconto}% OFF) postado em {destino.id}.")
    return desconto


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


@tasks.loop(minutes=1)
async def verificar_cupom_terca_semanal():
    agora_br = datetime.now(timezone(timedelta(hours=-3)))
    if agora_br.weekday() == 0:
        await excluir_cupom_terca_ativo("prazo encerrado na segunda-feira")
    elif agora_br.weekday() == 1:
        await soltar_cupom_terca_agora()


@verificar_cupom_terca_semanal.before_loop
async def antes_do_loop_cupom_terca():
    await bot.wait_until_ready()


ID_CARGO_FARM = 1462892514423078984
ID_FORUM_PEDIDOS_FINALIZADOS = 1574244442032832613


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


async def _resolver_guild_e_membro(
    user_id: int, guild_id_preferencial: int | None = None
) -> tuple[discord.Guild | None, discord.Member | None]:
    guilds_candidatas: list[discord.Guild] = []
    if guild_id_preferencial:
        g = bot.get_guild(guild_id_preferencial)
        if g is None:
            try:
                g = await bot.fetch_guild(guild_id_preferencial)
            except Exception:
                g = None
        if g:
            guilds_candidatas.append(g)

    for g in bot.guilds:
        if all(item.id != g.id for item in guilds_candidatas):
            guilds_candidatas.append(g)

    for guild in guilds_candidatas:
        membro = guild.get_member(user_id)
        if membro is None:
            try:
                membro = await guild.fetch_member(user_id)
            except Exception:
                membro = None
        if membro:
            return guild, membro

    return (guilds_candidatas[0] if guilds_candidatas else None), None


class ModalCadastroFarm(discord.ui.Modal, title="Cadastro de Farm"):
    apelido_input = discord.ui.TextInput(
        label="Seu apelido (vira 'farm <apelido>')",
        placeholder="Ex: yuyu",
        required=True,
        max_length=25,
    )
    nome_completo_input = discord.ui.TextInput(
        label="Seu nome completo",
        placeholder="Digite seu nome completo...",
        required=True,
        max_length=150,
    )
    pix_input = discord.ui.TextInput(
        label="Sua chave Pix",
        placeholder="CPF, e-mail, telefone ou chave aleatória...",
        required=True,
        max_length=150,
    )

    def __init__(self, guild_id_preferencial: int | None = None):
        super().__init__()
        self.guild_id_preferencial = guild_id_preferencial

    async def on_submit(self, interaction: discord.Interaction):
        apelido_limpo = " ".join(self.apelido_input.value.strip().split())
        nome_completo = " ".join(self.nome_completo_input.value.strip().split())
        chave_pix = self.pix_input.value.strip()

        if not apelido_limpo:
            await interaction.response.send_message(
                "❌ Informe um apelido válido.", ephemeral=True
            )
            return

        guild, membro = await _resolver_guild_e_membro(
            interaction.user.id, self.guild_id_preferencial
        )
        if not guild or not membro:
            await interaction.response.send_message(
                "❌ Não consegui localizar você no servidor para atualizar o apelido e criar o tópico.",
                ephemeral=True,
            )
            return

        novo_nick = f"🌙१﹒farm﹕{apelido_limpo}﹒⠀⨳"[:32]
        aviso_nick = ""
        try:
            await membro.edit(
                nick=novo_nick, reason="Cadastro de apelido aprovado no farm"
            )
        except discord.Forbidden:
            aviso_nick = (
                "\n⚠️ Não consegui alterar seu apelido automaticamente "
                "(verifique se meu cargo está acima do seu ou se tenho permissão de Gerenciar Apelidos)."
            )
        except discord.HTTPException as e:
            aviso_nick = f"\n⚠️ Erro ao atualizar apelido: `{e}`"

        canal_forum = guild.get_channel(ID_FORUM_PEDIDOS_FINALIZADOS)
        if canal_forum is None:
            try:
                canal_forum = await guild.fetch_channel(ID_FORUM_PEDIDOS_FINALIZADOS)
            except Exception:
                canal_forum = None

        if not isinstance(canal_forum, discord.ForumChannel):
            await interaction.response.send_message(
                f"✅ Apelido atualizado para **`{novo_nick}`**{aviso_nick}\n"
                f"❌ O canal `1574244442032832613` não foi encontrado como Fórum.",
                ephemeral=True,
            )
            return

        titulo_topico = f"꣑𓍢⠀﹑⠀Lunar﹒Farm﹕{apelido_limpo}⠀﹒⠀🌙१"[:100]
        conteudo_topico = f"{nome_completo} / pix: {chave_pix}"

        try:
            thread_criada, _ = await canal_forum.create_thread(
                name=titulo_topico,
                content=conteudo_topico,
                reason=f"Tópico de farm criado para {membro} ({novo_nick})",
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                f"✅ Apelido atualizado para **`{novo_nick}`**{aviso_nick}\n"
                f"❌ Sem permissão para criar tópicos no fórum {canal_forum.mention}.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as e:
            await interaction.response.send_message(
                f"✅ Apelido atualizado para **`{novo_nick}`**{aviso_nick}\n"
                f"❌ Erro ao criar o tópico no fórum: `{e}`",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            f"✅ Tudo pronto! Seu apelido foi atualizado para **`{novo_nick}`**{aviso_nick} "
            f"e seu tópico foi criado em {canal_forum.mention}: {thread_criada.mention}",
            ephemeral=True,
        )


class ViewBotaoCadastroFarm(discord.ui.View):
    def __init__(self, guild_id_preferencial: int | None = None):
        super().__init__(timeout=None)
        self.guild_id_preferencial = guild_id_preferencial

    @discord.ui.button(
        label="Preencher dados de Farm",
        style=discord.ButtonStyle.primary,
        custom_id="damselette_btn_cadastro_farm",
    )
    async def btn_abrir_cadastro_farm(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        await interaction.response.send_modal(
            ModalCadastroFarm(guild_id_preferencial=self.guild_id_preferencial)
        )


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
                f"✅ Confirmado! Você recebeu o cargo **{cargo.name}** no servidor **{guild.name}**.\n\n"
                f"Antes de começar, leia com atenção estes dois canais:\n"
                f"• https://discord.com/channels/1454633241930633396/1573078673647603822\n"
                f"• https://discord.com/channels/1454633241930633396/1476619225434165248\n\n"
                f"Agora clique no botão abaixo para preencher seu **apelido**, **nome completo** e **chave Pix** e criar seu tópico no fórum!"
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


class ModalTopicoPedidos(discord.ui.Modal, title="Cadastro de Farm — Tópico"):
    apelido_input = discord.ui.TextInput(
        label="Seu apelido",
        placeholder="Ex: yuyu",
        required=True,
        max_length=15,
    )
    nome_completo_input = discord.ui.TextInput(
        label="Seu nome completo",
        placeholder="Digite seu nome completo...",
        required=True,
        max_length=150,
    )
    pix_input = discord.ui.TextInput(
        label="Sua chave Pix",
        placeholder="CPF, e-mail, telefone ou chave aleatória...",
        required=True,
        max_length=150,
    )

    def __init__(self, guild_id_preferencial: int | None = None):
        super().__init__()
        self.guild_id_preferencial = guild_id_preferencial

    async def on_submit(self, interaction: discord.Interaction):
        apelido_limpo = " ".join(self.apelido_input.value.strip().split())
        nome_completo = " ".join(self.nome_completo_input.value.strip().split())
        chave_pix = self.pix_input.value.strip()

        if not apelido_limpo:
            await interaction.response.send_message(
                "❌ Informe um apelido válido.", ephemeral=True
            )
            return

        guild_id_alvo = (
            interaction.guild.id if interaction.guild else self.guild_id_preferencial
        )
        guild, membro = await _resolver_guild_e_membro(
            interaction.user.id, guild_id_alvo
        )
        if not guild or not membro:
            await interaction.response.send_message(
                "❌ Não consegui localizar você no servidor para atualizar o apelido e criar o tópico.",
                ephemeral=True,
            )
            return

        novo_nick = f"🌙१﹒farm﹕{apelido_limpo}﹒⨳"[:32]
        aviso_nick = ""
        try:
            await membro.edit(
                nick=novo_nick, reason="Atualização de apelido pelo botão de tópico"
            )
        except discord.Forbidden:
            aviso_nick = (
                "\n⚠️ Não consegui alterar seu apelido automaticamente "
                "(verifique se meu cargo está acima do seu ou se tenho permissão de Gerenciar Apelidos)."
            )
        except discord.HTTPException as e:
            aviso_nick = f"\n⚠️ Erro ao atualizar apelido: `{e}`"

        canal_forum = guild.get_channel(ID_FORUM_PEDIDOS_FINALIZADOS)
        if canal_forum is None:
            try:
                canal_forum = await guild.fetch_channel(ID_FORUM_PEDIDOS_FINALIZADOS)
            except Exception:
                canal_forum = None

        if not isinstance(canal_forum, discord.ForumChannel):
            await interaction.response.send_message(
                f"✅ Apelido atualizado para **`{novo_nick}`**{aviso_nick}\n"
                f"❌ O canal `1574244442032832613` não foi encontrado como Fórum.",
                ephemeral=True,
            )
            return

        titulo_topico = "꣑𓍢⠀﹑⠀Lunar﹒Farm﹕⠀﹒⠀🌙१"[:100]
        conteudo_topico = f"{nome_completo} / pix: {chave_pix}"

        try:
            thread_criada, _ = await canal_forum.create_thread(
                name=titulo_topico,
                content=conteudo_topico,
                reason=f"Tópico de pedidos criado por {membro} ({novo_nick})",
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                f"✅ Apelido atualizado para **`{novo_nick}`**{aviso_nick}\n"
                f"❌ Sem permissão para criar tópicos no fórum {canal_forum.mention}.",
                ephemeral=True,
            )
            return
        except discord.HTTPException as e:
            await interaction.response.send_message(
                f"✅ Apelido atualizado para **`{novo_nick}`**{aviso_nick}\n"
                f"❌ Erro ao criar o tópico no fórum: `{e}`",
                ephemeral=True,
            )
            return

        await interaction.response.send_message(
            f"✅ Tudo certo! Seu apelido foi atualizado para **`{novo_nick}`**{aviso_nick} "
            f"e seu tópico foi criado em {canal_forum.mention}: {thread_criada.mention}",
            ephemeral=True,
        )


class ViewBotaoTopicoPedidos(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="Criar meu tópico",
        style=discord.ButtonStyle.secondary,
        custom_id="damselette_btn_criar_topico_pedidos",
    )
    async def btn_criar_topico(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        guild_id = interaction.guild.id if interaction.guild else None
        await interaction.response.send_modal(
            ModalTopicoPedidos(guild_id_preferencial=guild_id)
        )


def montar_embed_topico_pedidos() -> discord.Embed:
    embed = discord.Embed(
        title="🌙१﹒Cadastro de Farm & Tópico",
        description=(
            "Clique no botão abaixo para preencher seu **apelido**, **nome completo** e **chave Pix**.\n\n"
            "• Seu apelido no servidor será atualizado automaticamente\n"
            "• Seu tópico será criado no fórum de pedidos finalizados"
        ),
        color=COR_VERMELHO,
    )
    embed.set_footer(text="Boo Tao Services")
    return embed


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
        return  # sem imagem definida (/definir_imagem), sem banner fixo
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
                f"❌ {message.author.mention}, apenas membros com o cargo <@&{ID_CARGO_PROMOTOR}> podem postar parcerias aqui!",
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
        description=modelo_texto_1(
            "PARCERIA",
            "OBRIGADA",
            f"Muito obrigada pela parceria{' ' + nome_rep if nome_rep else ''}!",
            "Renove daqui 2 dias.",
        )
    )
    embed_parceria.set_image(url=IMAGEM_BANNER_PARCERIA)

    # 4. Botões inferiores (Ver esta mensagem + Entrar no servidor)
    view_parceria = discord.ui.View()
    view_parceria.add_item(
        discord.ui.Button(
            label="Ver esta mensagem",
            style=discord.ButtonStyle.link,
            url=message.jump_url,
        )
    )
    if link_convite:
        view_parceria.add_item(
            discord.ui.Button(
                label="Entrar no servidor",
                style=discord.ButtonStyle.link,
                url=link_convite,
            )
        )

    await message.reply(
        content=f"<@&{ID_CARGO_PING_PARCERIA}>",
        embed=embed_parceria,
        view=view_parceria,
        allowed_mentions=discord.AllowedMentions(
            roles=True, users=False, replied_user=False
        ),
        mention_author=False,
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
        f"💤 {interaction.user.mention} agora está **AFK**: {discord.utils.escape_markdown(motivo)}\n"
        f"-# Quando você mandar uma mensagem, eu tiro seu AFK automaticamente.",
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
                f"👋 Bem-vindo(a) de volta, {message.author.mention}! "
                f"Você ficou AFK por **{_afk_duracao(desde)}**.",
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
                f"💤 **{discord.utils.escape_markdown(membro.display_name)}** está AFK: "
                f"{discord.utils.escape_markdown(motivo)} "
                f"(desde {discord.utils.format_dt(_afk_desde_dt(desde), 'R')})"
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

    sucesso, retorno, guild_id = await _entregar_cargo_aprovacao_farm(
        message.author.id
    )
    try:
        if sucesso:
            await message.channel.send(
                retorno, view=ViewBotaoCadastroFarm(guild_id_preferencial=guild_id)
            )
        else:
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
            "❌ Use este comando dentro de um canal de ticket.", ephemeral=True
        )
        return

    valor_num = parse_valor_mp(valor)
    if valor_num is None:
        await interaction.response.send_message(
            "❌ Valor inválido. Exemplo: `25,00` ou `15.50`.", ephemeral=True
        )
        return

    await interaction.response.defer()

    agora_dt = datetime.now(timezone.utc)
    expira_dt = agora_dt + timedelta(minutes=EXPIRACAO_PIX_MINUTOS)

    try:
        cobranca = await criar_cobranca_pix_mp(valor_num, descricao, expira_dt)
    except Exception as e:
        await interaction.followup.send(f"❌ Erro ao gerar Pix: `{e}`", ephemeral=True)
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
            "❌ Você não pode enviar isso para um bot.", ephemeral=True
        )
        return

    if not interaction.guild:
        await interaction.response.send_message(
            "❌ Use este comando dentro do servidor.", ephemeral=True
        )
        return

    cargo_alvo = cargo or interaction.guild.get_role(ID_CARGO_FARM)
    if not cargo_alvo:
        await interaction.response.send_message(
            "❌ Cargo de farm não encontrado no servidor. Verifique se o cargo existe e se o bot está no servidor.",
            ephemeral=True,
        )
        return

    embed_pv = discord.Embed(
        title="🍒 Formulário de Farm — Aprovado!",
        description=(
            f"Olá, {membro.mention}! Você **passou no formulário** da **Boo Tao Services** "
            f"no servidor **{interaction.guild.name}**.\n\n"
            f"Para confirmar e receber o cargo **{cargo_alvo.name}**, basta responder **`sim`** aqui neste PV!"
        ),
        color=COR_VERMELHO,
    )
    embed_pv.set_footer(text="Boo Tao Services • Confirmação de Farm")

    try:
        await membro.send(embed=embed_pv)
    except discord.Forbidden:
        await interaction.response.send_message(
            f"❌ Não consegui enviar mensagem no PV de {membro.mention} (DM bloqueada).",
            ephemeral=True,
        )
        return

    await salvar_aprovacao_farm_pendente(
        membro.id, interaction.guild.id, cargo_alvo.id
    )

    await interaction.response.send_message(
        f"✅ Mensagem de aprovação enviada no PV de {membro.mention} (cargo previsto: {cargo_alvo.mention}). Aguardando responder **`sim`**.",
        ephemeral=True,
    )


@bot.tree.command(
    name="dadosfarm",
    description="Abre o formulário para cadastrar apelido (farm <apelido>), nome completo, Pix e criar tópico",
)
async def cmd_dados_farm(interaction: discord.Interaction):
    guild_id = interaction.guild.id if interaction.guild else None
    await interaction.response.send_modal(
        ModalCadastroFarm(guild_id_preferencial=guild_id)
    )


@bot.tree.command(
    name="paineltopico",
    description="Envia a embed com o botão para o membro criar seu tópico de pedidos",
)
@app_commands.default_permissions(administrator=True)
async def cmd_painel_topico(interaction: discord.Interaction):
    if not interaction.channel or not isinstance(
        interaction.channel, discord.TextChannel
    ):
        await interaction.response.send_message(
            "❌ Use este comando em um canal de texto do servidor.", ephemeral=True
        )
        return

    await interaction.channel.send(
        embed=montar_embed_topico_pedidos(), view=ViewBotaoTopicoPedidos()
    )
    await interaction.response.send_message(
        "✅ Embed com botão enviada!", ephemeral=True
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
            "❌ Canal inválido para enviar o painel.", ephemeral=True
        )
        return

    embed = discord.Embed(
        description=modelo_texto_1(
            "CARGOS",
            "FARM",
            "Clique nos botões abaixo para pegar ou remover seus cargos de atendimento.",
            "Você pode ativar Manual, Script ou ambos.",
        )
    )

    await destino.send(embed=embed, view=CargosFarmView())
    mencao = destino.mention if hasattr(destino, "mention") else "o canal escolhido"
    await interaction.response.send_message(
        f"✅ Painel de cargos de farm enviado em {mencao}!", ephemeral=True
    )


@bot.tree.command(
    name="demanda", description="Verifica e atualiza a demanda de tickets abertos"
)
async def cmd_demanda(interaction: discord.Interaction):
    abertos = obter_total_tickets_abertos(interaction.guild)
    emoji, nome_nivel, dica, cor = calcular_demanda_tickets(abertos)
    atualizou_voz = await atualizar_canal_voz_demanda(interaction.guild, abertos)
    no_mes = await obter_tickets_abertos_no_mes()

    status_voz = (
        "🔒 Atualizado"
        if atualizou_voz
        else "⚠️ Verifique permissões ou ID do canal"
    )
    embed = discord.Embed(
        description=modelo_texto_2(
            "DEMANDA",
            "TICKETS",
            dica,
            [
                f"Nível atual: {emoji} {nome_nivel}",
                f"Tickets abertos: `{abertos}`",
                f"Tickets abertos no mês: `{no_mes}`",
                f"Canal de voz: {status_voz}",
                "Faixas de demanda: 🟢 `0–20` • 🟠 `21–30` • 🔴 `31–50+`",
            ],
        )
    )
    embed.set_footer(text=f"{NOME_LOJA} • Status de Demanda")
    await interaction.response.send_message(embed=embed)


@bot.tree.command(
    name="entrega",
    description="Registra a entrega de um pedido e exibe o histórico mensal do cliente",
)
@app_commands.describe(
    pedido="Identificação ou resumo do pedido concluído",
    cliente="Cliente que recebeu a entrega",
    feito_por="Membro da equipe que concluiu o pedido",
    canal="Canal opcional para enviar a entrega (se vazio, envia no canal atual)",
)
async def cmd_entrega(
    interaction: discord.Interaction,
    pedido: str,
    cliente: discord.Member,
    feito_por: discord.Member,
    canal: discord.TextChannel | None = None,
):
    if canal is None and ID_CANAL_ENTREGAS and interaction.guild:
        canal_cfg = interaction.guild.get_channel(ID_CANAL_ENTREGAS)
        if isinstance(canal_cfg, discord.TextChannel):
            canal = canal_cfg
    destino = canal or interaction.channel
    if not isinstance(destino, discord.abc.Messageable):
        await interaction.response.send_message(
            "❌ Canal inválido para enviar a entrega.", ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=canal is not None)
    await init_db_loja()

    agora = datetime.now(timezone.utc).isoformat()
    mes = datetime.now(timezone.utc).strftime("%Y-%m")

    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            "INSERT INTO entregas (pedido, cliente_id, feito_por_id, criado_em) VALUES (?, ?, ?, ?)",
            (pedido, cliente.id, feito_por.id, agora),
        )
        await db.commit()
        async with db.execute(
            "SELECT quantidade FROM tickets_mensais WHERE user_id = ? AND ano_mes = ?",
            (cliente.id, mes),
        ) as cursor:
            row = await cursor.fetchone()
            tickets_mes = row[0] if row else 0

    fidelidade_ativa = tickets_mes >= META_TICKETS_MES
    status_fidelidade = (
        "ʚїɞ Ativa • desconto liberado nos cupons"
        if fidelidade_ativa
        else f"⏳ `{tickets_mes}/{META_TICKETS_MES}` tickets este mês"
    )

    descricao = modelo_texto_2(
        "ENTREGA",
        "REALIZADA",
        f"Obrigada por comprar na {NOME_LOJA}! Aqui estão os detalhes.",
        [
            f"Pedido: `{pedido}`",
            f"Cliente: {cliente.mention}",
            f"Feito por: {feito_por.mention}",
            f"Fidelidade ({mes}): `{tickets_mes}` tickets no mês • {status_fidelidade}",
            "Qualquer dúvida sobre sua entrega, abra um ticket de suporte.",
        ],
    )

    embed = discord.Embed(
        description=descricao,
        color=COR_VERMELHO,
    )
    embed.set_image(url=IMAGEM_BANNER_FEEDBACK)

    if canal is not None:
        await destino.send(embed=embed)
        await interaction.followup.send(
            f"✅ Entrega registrada e enviada em {destino.mention}!",
            ephemeral=True,
        )
    else:
        await interaction.followup.send(embed=embed)


@bot.tree.command(
    name="painel",
    description="Envia o painel de abertura de tickets da Boo Tao Services",
)
@app_commands.check(
    lambda i: i.user.id in IDS_USUARIOS_TOTAL
    or (isinstance(i.user, discord.Member) and i.user.guild_permissions.administrator)
)
async def enviar_painel(interaction: discord.Interaction):
    await interaction.response.send_message("✅ Enviando o painel...", ephemeral=True)

    embed = discord.Embed(
        description=modelo_texto_2(
            "TICKET",
            "SERVIÇOS",
            "Abra seu ticket e veja seu orçamento. Antes, confira os canais abaixo.",
            [
                f"{mencao_termos()} ﹒ Veja nossos termos.",
                f"{mencao_canal(ID_CANAL_SERVICOS, 'o canal de serviços')} ﹒ Veja nossos preços.",
                "Evite muitas menções no ticket, o bot já marca por você.",
            ],
        )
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
        "** *❜❜*⠀﹒⠀<:hutao:1467229432615010316>꣑⠀﹒⠀`P` `E` `D` `I` `D` `O`⠀﹒⠀⏒⏒\n"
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
        f"{DECOR_FECHO_A}"
    )
    embed = discord.Embed(description=descricao)
    if banner_url and banner_url.startswith("http"):
        embed.set_image(url=banner_url)
    embed.set_footer(text=f"{NOME_LOJA} • Reaja para assumir")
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
            "❌ Canal inválido para postar o pedido.", ephemeral=True
        )
        return

    if not ID_CARGO_EQUIPE_SCRIPT:
        await interaction.response.send_message(
            "❌ O cargo **Script** ainda não foi definido. Use `/definir_cargoscript`.",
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
        content=f"❛❜⠀﹒⠀<:v_lacinho:1580280717093503148> ﹕<@&{ID_CARGO_EQUIPE_SCRIPT}>",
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
        f"✅ Pedido (**{jogo.value}** • **{metodo}**) postado em {mencao_destino} vinculado ao ticket {mencao_ticket}!",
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
            "❌ Canal inválido para postar o pedido.", ephemeral=True
        )
        return

    if not ID_CARGO_EQUIPE_MANUAL:
        await interaction.response.send_message(
            "❌ O cargo **Manual** ainda não foi definido. Use `/definir_cargomanual`.",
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
        content=f"❛❜⠀﹒⠀<:v_lacinho:1580280717093503148> ﹕<@&{ID_CARGO_EQUIPE_MANUAL}>",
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
        f"✅ Pedido (**{jogo.value}** • **{metodo}**) postado em {mencao_destino} vinculado ao ticket {mencao_ticket}!",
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
        f"✅ {membro.mention} foi adicionado(a) ao ticket por {interaction.user.mention}!"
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
        f"🚫 {membro.mention} foi removido(a) do ticket por {interaction.user.mention}!"
    )


@bot.tree.command(
    name="fechar", description="Salva o transcript e deleta o ticket atual"
)
async def fechar_ticket(interaction: discord.Interaction):
    canal = interaction.channel
    if not isinstance(canal, discord.TextChannel) or not canal.name.startswith(
        ("ticket-", "🍒・", "✅-")
    ):
        await interaction.response.send_message(
            "❌ Este comando só pode ser usado dentro de um canal de ticket!",
            ephemeral=True,
        )
        return

    await interaction.response.send_message(
        "🔒 Gerando transcript e fechando o ticket em 3 segundos...",
        ephemeral=True,
    )

    nome_arquivo = f"transcript-{canal.name}.html"
    conteudo_bytes = await gerar_transcript_html(canal, interaction.user)

    canal_logs = (
        interaction.guild.get_channel(ID_CANAL_LOGS) if interaction.guild else None
    )
    if isinstance(canal_logs, discord.TextChannel):
        await canal_logs.send(
            content=f"📄 Transcript de **#{canal.name}** (fechado por {interaction.user.mention})",
            file=discord.File(io.BytesIO(conteudo_bytes), filename=nome_arquivo),
        )

    cliente_id: int | None = None
    if canal.topic:
        match = re.search(r"Ticket de (\d+)", canal.topic)
        if match:
            cliente_id = int(match.group(1))

    responsaveis_ids = list(dict.fromkeys(responsaveis_ticket.pop(canal.id, [])))
    if not responsaveis_ids and cliente_id and cliente_id in ultimos_atendimentos:
        resp_salvo = ultimos_atendimentos[cliente_id].get("responsavel_id")
        if resp_salvo:
            responsaveis_ids.append(int(resp_salvo))
    if not responsaveis_ids:
        responsaveis_ids.append(interaction.user.id)

    await salvar_dados_avaliacao_ticket(
        canal_id=canal.id,
        guild_id=interaction.guild.id if interaction.guild else 0,
        canal_nome=canal.name,
        cliente_id=cliente_id,
        responsaveis_ids=responsaveis_ids,
    )

    if cliente_id:
        try:
            cliente = await bot.fetch_user(cliente_id)
            nome_guild = (
                interaction.guild.name if interaction.guild else "servidor"
            )
            await cliente.send(
                embed=discord.Embed(
                    description=DESCRICAO_TRANSCRIPT_PV,
                    color=COR_VERMELHO,
                ),
                file=discord.File(io.BytesIO(conteudo_bytes), filename=nome_arquivo),
            )
            await cliente.send(
                embed=montar_embed_avalie_pv(canal.name, nome_guild),
                view=AvaliacaoEstrelasView(canal.name, canal_id=canal.id),
            )
        except discord.Forbidden:
            print(
                f"Não foi possível enviar o transcript no PV do usuário {cliente_id} (DM bloqueada)."
            )
        except discord.HTTPException as e:
            print(
                f"Erro ao enviar transcript no PV do usuário {cliente_id}: {e}"
            )

    await asyncio.sleep(3)
    await canal.delete(reason=f"Ticket fechado por {interaction.user}")


@bot.tree.command(
    name="feedback",
    description="Marca o pedido como entregue e envia o pedido de feedback",
)
@app_commands.describe(
    cliente="O cliente que fez o pedido",
    responsavel="Quem realizou o atendimento (opcional, padrão é você)",
)
async def concluido(
    interaction: discord.Interaction,
    cliente: discord.Member,
    responsavel: discord.Member | None = None,
):
    await interaction.response.defer(ephemeral=True)

    canal = interaction.channel
    atendente = responsavel or interaction.user

    if isinstance(canal, discord.TextChannel):
        registrar_responsavel_ticket(canal.id, atendente.id)
        ultimos_atendimentos[cliente.id] = {
            "canal_id": canal.id,
            "responsavel_id": atendente.id,
        }

        novo_nome = canal.name if canal.name.startswith("✅") else f"✅-{canal.name}"
        categoria_destino = (
            interaction.guild.get_channel(ID_CATEGORIA_FINALIZADOS)
            if ID_CATEGORIA_FINALIZADOS and interaction.guild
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
        description=modelo_texto_2(
            "PEDIDO",
            "FINALIZADO",
            f"Sua opinião faz a diferença! Deixe uma avaliação no canal de [feedback](https://discord.com/channels/{guild_id}/{ID_CANAL_FEEDBACK}).",
            [
                "Além de nos ajudar a melhorar, sua avaliação transmite confiança para novos clientes.",
                f"Obrigado por fazer parte da {NOME_LOJA}",
                f"Avalie o atendente: {atendente.mention}",
            ],
        )
    )

    icone_guild = (
        interaction.guild.icon.url
        if interaction.guild and interaction.guild.icon
        else None
    )
    embed_entregue.set_footer(text="Boo Tao Services", icon_url=icone_guild)
    embed_entregue.timestamp = discord.utils.utcnow()
    embed_entregue.set_image(url=IMAGEM_BANNER_FEEDBACK)

    view_entregue = discord.ui.View(timeout=None)
    view_entregue.add_item(
        discord.ui.Button(
            label="⚘१﹒⠀Avaliar atendimento﹑ 𖹭",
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
        "✅ Pedido marcado como concluído!", ephemeral=True
    )


@bot.tree.command(
    name="login",
    description="Envia um painel com botão para abrir o formulário de login",
)
async def cmd_login(interaction: discord.Interaction):
    embed_aviso = discord.Embed(
        description=modelo_texto_1(
            "FICHA",
            "LOGIN",
            "Preencha com suas informações para facilitar na hora de entrar na conta.",
            "Se sua conta usa login Google, Twitter ou Facebook, crie um usuário no site oficial: "
            "[account.hoyoverse](https://account.hoyoverse.com/#/login?cb_route=account-overview)",
        )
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
        description=modelo_texto_1(
            "EXPLORAÇÃO",
            "CAPTURAS",
            "Envie capturas de tela da sua exploração, missões, end game e eventos.",
            "Capturas falsas resultam em banimento imediato.",
        )
    )
    embed_exploracao.set_image(url=IMAGEM_BANNER_EXPLORACAO)
    await interaction.response.send_message(embed=embed_exploracao)


@bot.tree.command(
    name="farm",
    description="Envia o encaminhamento do farm, as regras e o canal de termos",
)
async def cmd_farm(interaction: discord.Interaction):
    embed_farm = discord.Embed(
        description=modelo_texto_2(
            "FARM",
            "REGRAS",
            "Encaminhamos o seu pedido para o andamento do farm.",
            [
                "Sem conversas no privado",
                "Sem pressão, respeite os prazos",
                "Proibido qualquer desrespeito com o funcionário",
                f"Confira os termos em {mencao_termos()}",
            ],
        )
    )
    embed_farm.set_image(url=IMAGEM_BANNER_REGRAS)
    await interaction.response.send_message(embed=embed_farm)


@bot.tree.command(
    name="diferenca",
    description="Explica a diferença entre os métodos Manual e Script",
)
async def cmd_diferenca(interaction: discord.Interaction):
    embed_diferenca = discord.Embed(
        description=modelo_texto_2(
            "MÉTODOS",
            "MANUAL VS SCRIPT",
            "Entenda a diferença entre os dois métodos.",
            [
                "Manual: execução humana e cuidadosa na conta, com prazo maior conforme a demanda.",
                f"Script: execução automatizada, mais rápida, sujeita aos termos em {mencao_termos()}.",
            ],
        )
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
    if not isinstance(canal, discord.TextChannel) or not canal.name.startswith(
        ("ticket-", "🍒・", "✅-")
    ):
        await interaction.response.send_message(
            "❌ Este comando só pode ser usado dentro de um canal de ticket!",
            ephemeral=True,
        )
        return

    nome_formatado = re.sub(r"\s+", "-", novo_nome.strip().lower())
    nome_formatado = re.sub(r"-{2,}", "-", nome_formatado).strip("-")

    if not nome_formatado:
        await interaction.response.send_message(
            "❌ Informe um nome válido para o canal.", ephemeral=True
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
            "❌ Não tenho permissão de **Gerenciar Canais** para renomear ou mover este ticket.",
            ephemeral=True,
        )
        return
    except discord.HTTPException as e:
        await interaction.response.send_message(
            f"❌ Não foi possível atualizar o canal agora: `{e}`",
            ephemeral=True,
        )
        return

    extra_cat = (
        f" e movido para **`{categoria.name}`**"
        if categoria is not None
        else ""
    )
    await interaction.response.send_message(
        f"✅ Ticket renomeado para **`#{nome_final}`**{extra_cat} por {interaction.user.mention}!"
    )


@bot.tree.command(
    name="giros",
    description="Calcula o valor total de um pedido de giros (Manual ou Script)",
)
@app_commands.describe(
    quantidade="Quantidade de giros solicitados",
    metodo="Escolha entre Manual ou Script",
    exploracao="Nível de exploração (Abaixo de 50% ou Acima de 50%)",
    desconto_pct="Desconto opcional em % (ex: 10 para 10%)",
)
@app_commands.choices(
    metodo=[
        app_commands.Choice(name="Manual", value="manual"),
        app_commands.Choice(name="Script", value="script"),
    ],
    exploracao=[
        app_commands.Choice(name="Abaixo de 50%", value="abaixo"),
        app_commands.Choice(name="Acima de 50%", value="acima"),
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
            "❌ A quantidade de giros precisa ser maior que zero.",
            ephemeral=True,
        )
        return

    if desconto_pct < 0 or desconto_pct >= 100:
        await interaction.response.send_message(
            "❌ O desconto deve ficar entre 0% e 99%.",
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
    exp_desc = "(Abaixo de 50%)" if exploracao.value == "abaixo" else "(Acima de 50%)"
    label_giros = "1 giro" if quantidade == 1 else f"{quantidade} giros"

    linha_desconto = (
        f"\n⪩⠀﹒⠀<:Primogem:1576781841392861246> ⠀﹕Subtotal: {subtotal_fmt} | Desconto ({desconto_pct:g}%): -{desconto_fmt}"
        if desconto_pct > 0
        else ""
    )

    embed_giros = discord.Embed(
        description=(
            f"**꣑𓍢⠀﹒⠀<:2_midias:1577712864720855121> ⠀﹒⠀CALCU__LADORA __⠀﹒⠀❜`𖹭`\n"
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
            f"                      ⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**"
        ),
        color=COR_VERMELHO,
    )
    await interaction.response.send_message(embed=embed_giros)


@bot.tree.command(
    name="postarregras",
    description="Envia as regras básicas do servidor com a decoração da loja",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(canal="Canal onde enviar (padrão: canal de regras/termos)")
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
            "❌ Canal de regras não encontrado.", ephemeral=True
        )
        return

    await destino.send(embeds=montar_embeds_regras_servidor())
    await interaction.response.send_message(
        f"✅ Regras do servidor enviadas em {destino.mention}!", ephemeral=True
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
            "❌ Canal inválido para enviar mensagem.", ephemeral=True
        )
        return

    stickers_para_enviar: list[discord.GuildSticker] = []
    if figurinha_id:
        try:
            sid = int(figurinha_id.strip())
        except ValueError:
            await interaction.response.send_message(
                "❌ ID de figurinha inválido. Use apenas números (ex: `1234567890123456789`).",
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
                "❌ Não encontrei essa figurinha (sticker) para o bot enviar.",
                ephemeral=True,
            )
            return

    arquivo_discord = await arquivo.to_file() if arquivo else None

    if not texto and not stickers_para_enviar and not arquivo_discord:
        await interaction.response.send_message(
            "❌ Informe um **texto/emoji**, um **ID de figurinha** ou um **arquivo**.",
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
        f"✅ Enviado em {destino.mention}!", ephemeral=True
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
            "❌ Canal de feedback não encontrado.", ephemeral=True
        )
        return

    await interaction.response.defer(ephemeral=True)
    await reenviar_sticky_feedback(destino)
    await interaction.followup.send(
        f"✅ Imagem de feedback enviada/atualizada em {destino.mention}!",
        ephemeral=True,
    )
    

@bot.tree.command(
    name="postarcupons",
    description="Envia o embed decorado de COUPONS da Boo Tao Services",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(canal="Canal onde enviar (padrão: canal de cupons)")
async def cmd_postar_cupons(
    interaction: discord.Interaction,
    canal: discord.TextChannel | None = None,
):
    destino = canal or (
        interaction.guild.get_channel(ID_CANAL_CUPONS)
        if interaction.guild
        else None
    )
    if not isinstance(destino, discord.TextChannel):
        await interaction.response.send_message(
            "❌ Canal de cupons não encontrado.", ephemeral=True
        )
        return

    await destino.send(embed=montar_embed_cupons_fixos())
    await interaction.response.send_message(
        f"✅ Embed de cupons enviado em {destino.mention}!", ephemeral=True
    )


@bot.tree.command(
    name="cupomterca",
    description="Solta agora um cupom aleatório de terça (5 a 10% OFF; exclui ao abrir ticket ou na segunda)",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(canal="Canal onde enviar (padrão: canal de cupons)")
async def cmd_cupom_terca(
    interaction: discord.Interaction,
    canal: discord.TextChannel | None = None,
):
    destino = canal or (
        interaction.guild.get_channel(ID_CANAL_CUPONS)
        if interaction.guild
        else None
    )
    if not isinstance(destino, discord.TextChannel):
        await interaction.response.send_message(
            "❌ Canal de cupons não encontrado.", ephemeral=True
        )
        return

    desconto = await soltar_cupom_terca_agora(canal_destino=destino, forcar=True)
    await interaction.response.send_message(
        f"✅ Cupom de terça-feira de {desconto}% OFF postado em {destino.mention}!",
        ephemeral=True,
    )


# ==============================================================================
# 📋 TABELA DE VALORES (GENSHIN IMPACT — MANUAL & SCRIPT)
# ==============================================================================


def _fmt_brl_tabela(valor: float) -> str:
    return f"R$ {valor:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _calc_manual_redondo(valor_script: float) -> float:
    return round(valor_script * 1.25)


def _parse_emoji_botao(emoji_str: str):
    match = re.match(r"^<(a?):([A-Za-z0-9_]+):(\d+)>$", emoji_str.strip())
    if match:
        return discord.PartialEmoji(
            animated=bool(match.group(1)),
            name=match.group(2),
            id=int(match.group(3)),
        )
    return emoji_str


def montar_embed_tabela_principal() -> discord.Embed:
    embed = discord.Embed(
        description=(
            "**❜୧⠀﹒⠀<:__:1529714692522639440> ⠀﹒⠀TA__BELA__ ⠀﹒⠀`👒`१\n"
            "<:__:1574458354225516666> ⠀﹒⠀⩇⠀﹒⠀DE VA__LORES__⠀﹒⠀爱\n"
            "﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            "❜❜⠀﹒⠀<:__:1529714751586697406> ᰍ⠀﹒⠀＞＜⠀﹒⠀Aqui você encontra serviços com valores acessíveis, com duas opções de farm⠀﹑⠀꣑𓍢\n\n"
            "<:__:1574458354225516666> ⠀﹒⠀⏒⏒⠀﹒⠀`🍒`᠀⠀﹒⠀O farm manual é o método que mais valorizamos, por ser seguro e sem riscos de banimento, embora tenha um prazo maior⠀﹒⠀▧१⠀﹒⠀<:__:1529714732477452348> ⠀⠀◞\n\n"
            "𓄲⠀﹒⠀`🌂`१⠀﹒⠀Já o farm por script é mais rápido e acessível, porém apresenta riscos de banimento⠀﹒⠀✿९⠀﹒⠀<a:emoji_175:1571478800011894855> \n\n"
            "⸺⠀﹒⠀❜<:__:1529714692522639440> ⠀﹒⠀Em caso de dúvidas sobre os métodos, consulte nosso canal de dúvidas⠀﹒⪩⪨\n"
            "ㅤ⊂⊃ㅤㅤ︶͏⏝︶͏⏝︶͏⏝︶⏝︶ ⠀  ⊂⊃\n"
            "                      ⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**"
        ),
        color=COR_VERMELHO,
    )
    embed.set_image(url=IMAGEM_BANNER_PAINEL)
    embed.set_footer(text="Boo Tao Services • Selecione uma modalidade abaixo")
    return embed


_SEP_TABELA = "﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒"
_HDR_SECAO_TABELA = "✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀"
_NOTA_TABELA = "-# 𓄲﹕⠀﹒⠀▧१⠀﹒⠀❜"
_TITULOS_CATEGORIA_TABELA = {
    "giros": "GIROS",
    "exploracao": "EXPLORAÇÃO",
    "endgames": "END GAMES",
    "tcg": "TCG",
    "coletaveis": "COLETÁVEIS",
    "missoes": "MISSÕES",
    "up": "UP GERAL",
    "pesca": "PESCA",
    "oculi": "OCULI & OUTROS",
    "builds": "BUILDS",
    "cuidados": "CUIDADOS",
    "eventos": "EVENTOS",
    "limiar": "LIMIAR",
}


def _titulo_espacado_tabela(texto: str) -> str:
    palavras = []
    for palavra in texto.split():
        palavras.append(" ".join(f"`{c}`" for c in palavra))
    return "⠀".join(palavras)


def _linha_aviso_tabela(texto: str) -> str:
    return f"*𓄲⠀﹒⠀⩇⩇⠀﹒⠀❜<a:roxo6:1574458364094713926> ⠀﹒⠀{texto}*"


def _descricao_categoria_tabela(titulo_modo: str, categoria: str, corpo: str) -> str:
    """Monta a categoria interna no mesmo modelo da tabela de Giros."""
    corpo = corpo.replace("**", "")
    linhas = [l.rstrip() for l in corpo.split("\n")]
    qtd_secoes = sum(1 for l in linhas if l.startswith(_HDR_SECAO_TABELA))

    saida: list[str] = []
    avisos: list[str] = []
    secao_atual = 0

    for linha in linhas:
        if not linha.strip():
            continue

        if linha.startswith(_HDR_SECAO_TABELA):
            titulo = linha[len(_HDR_SECAO_TABELA):]
            if qtd_secoes <= 1:
                if "(" in titulo:  # ex.: TCG (Chamado Sagrado dos 7)
                    saida.append("-# " + titulo[titulo.index("("):].replace("__", ""))
                continue
            if secao_atual > 0:
                saida.append(_SEP_TABELA)
            saida.append(f"❜❜⠀﹒⠀<:__:1529714692522639440> ⠀﹒⠀⪩⠀﹒⠀ {titulo}")
            secao_atual += 1
            continue

        if linha.startswith("-# Só serão pegos os oculis"):
            avisos.insert(0, "Aviso: Só pegamos oculis necessários para 100%.")
            continue

        if linha.startswith(_NOTA_TABELA):
            avisos.append(linha[len(_NOTA_TABELA):])
            continue

        linha = re.sub(
            r"⨳१﹒⠀(<a?:\w+:\d+>|`[^`]+`)⠀﹒",
            r"⪩⠀﹒⠀\1 ⠀﹕",
            linha,
        )
        saida.append(linha)

    titulo_cat = _titulo_espacado_tabela(
        _TITULOS_CATEGORIA_TABELA.get(categoria, categoria.upper())
    )
    partes = [
        "**꣑𓍢⠀﹒⠀<:2_midias:1577712864720855121> ⠀﹒⠀`T` `A` `B` `E` `L` `A`⠀﹒⠀❜`𖹭`",
        f"⸺⠀﹒⠀`⪩⪨`⠀﹒⠀{titulo_modo}⠀﹒⠀<:Lunnotar:1571007172035346533> ",
        _SEP_TABELA,
        f"爱⠀﹒⠀<:__:1574458354225516666> ⠀﹒⠀{titulo_cat}⠀﹒⠀＞",
        *saida,
        _SEP_TABELA,
    ]
    for aviso in avisos:
        partes.append(_linha_aviso_tabela(aviso))
    partes += [
        "*`⚠️`꣑⠀﹒⠀⏒⏒⠀﹒⠀AVISO: Os valores podem sofrer alterações sem aviso prévio.*",
        "ㅤ*𖹭ㅤㅤ︶͏⏝︶͏⏝︶͏⏝︶⏝︶ ⠀  𖹭*",
        "                      ⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**",
    ]
    return "\n".join(partes)


# (nome, valor, nota opcional)
EXPLORACAO_SCRIPT: list[tuple[str, float, str | None]] = [
    ("Mondstadt", 25.00, None),
    ("Espinha do Dragão", 45.00, None),
    ("Pico do Repouso", 20.00, None),
    ("Liyue", 60.00, None),
    ("Vale Chenyu", 60.00, None),
    ("Despenhadeiro + Minas Subterrâneas", 45.00, None),
    ("Inazuma", 70.00, None),
    ("Enkanomiya", 55.00, None),
    ("Sumeru — Floresta", 90.00, None),
    ("Sumeru — Deserto", 95.00, None),
    ("Fontaine", 90.00, None),
    ("Mar Antigo", 55.00, None),
    ("Natlan", 120.00, "inclui atocpan"),
    ("Resort da Brisa", 55.00, None),
    ("Montanha Sagrada", 55.00, None),
    ("Nod-Krai", 120.00, None),
    ("Templo do Espaço", 60.00, None),
    ("Snezhnaya (7.2)", 100.00, None),
    ("Lua Gelada", 58.00, None),
]
EXPLORACAO_SCRIPT_BUSSOLA: list[tuple[str, float, str | None]] = [
    ("Lua Gelada", 60.00, None),
    ("Templo do Espaço", 45.00, None),
    ("Nod-Krai", 100.00, None),
    ("Snezhnaya (7.2)", 100.00, None),
]
EXPLORACAO_MANUAL: list[tuple[str, float, str | None]] = [
    ("Mondstadt", 45.00, None),
    ("Espinha do Dragão", 60.00, None),
    ("Pico do Repouso", 30.00, None),
    ("Liyue", 78.00, None),
    ("Vale Chenyu", 70.00, None),
    ("Despenhadeiro + Minas Subterrâneas", 65.00, None),
    ("Inazuma", 85.00, None),
    ("Enkanomiya", 75.00, None),
    ("Sumeru — Floresta", 105.00, None),
    ("Sumeru — Deserto", 120.00, None),
    ("Fontaine", 110.00, None),
    ("Mar Antigo", 70.00, None),
    ("Natlan", 138.00, "inclui atocpan"),
    ("Resort da Brisa", 70.00, None),
    ("Montanha Sagrada", 70.00, None),
    ("Nod-Krai", 150.00, None),
    ("Templo do Espaço", 60.00, None),
    ("Snezhnaya (7.2)", 130.00, None),
    ("Lua Gelada", 68.00, None),
]
EXPLORACAO_MANUAL_BUSSOLA: list[tuple[str, float, str | None]] = [
    ("Lua Gelada", 55.00, None),
    ("Templo do Espaço", 45.00, None),
    ("Nod-Krai", 120.00, None),
    ("Snezhnaya (7.2)", 118.00, None),
]


def _linhas_exploracao(itens: list[tuple[str, float, str | None]]) -> str:
    linhas: list[str] = []
    for nome, valor, nota in itens:
        linhas.append(
            f"⨳१﹒⠀<:binapray:1571007177941061663>⠀﹒{nome}: **{_fmt_brl_tabela(valor)}**"
        )
        if nota:
            linhas.append(f"-# {nota}")
    return "\n".join(linhas)


def _corpo_exploracao(eh_manual: bool) -> str:
    principal = EXPLORACAO_MANUAL if eh_manual else EXPLORACAO_SCRIPT
    bussola = EXPLORACAO_MANUAL_BUSSOLA if eh_manual else EXPLORACAO_SCRIPT_BUSSOLA
    return (
        "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀EX__PLO__RA__ÇÃO__**\n"
        "-# Só serão pegos os oculis necessários para dar 100%. Terá que pagar por fora para pegar todos.\n\n"
        + _linhas_exploracao(principal)
        + "\n\n**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀COM BÚS__SO__LA__**\n"
        + _linhas_exploracao(bussola)
    )


def montar_embed_categoria_tabela(modo: str, categoria: str) -> discord.Embed:
    eh_manual = modo == "manual"
    titulo_modo = "MA__NUAL__" if eh_manual else "SC__RIPT__"
    banner_modo = (
        IMAGEM_BANNER_PEDIDO_MANUAL if eh_manual else IMAGEM_BANNER_PEDIDO_SCRIPT
    )
    aviso_rodape = (
        "-# 𓄲﹕⠀﹒⠀▧१⠀﹒⠀❜MÉTODO MANUAL • SEM RISCO DE BAN."
        if eh_manual
        else "-# 𓄲﹕⠀﹒⠀▧१⠀﹒⠀❜MÉTODO SCRIPT • RÁPIDO E ACESSÍVEL (SUJEITO A RISCO)."
    )

    def v(valor_script: float) -> str:
        val = _calc_manual_redondo(valor_script) if eh_manual else valor_script
        return _fmt_brl_tabela(val)

    cabecalho = (
        f"`⨳`१⠀﹒⠀<:__:1574458354225516666> ⠀﹒⠀TA__BELA__ {titulo_modo}⠀﹒⠀⏒⏒\n"
        f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
        f"❛❛⠀﹒⠀＞＜⠀﹒⠀GEN__SHIN__ IMP__ACT__\n"
        f"{aviso_rodape}\n"
    )

    rodape_decorado = (
        "\n-# Os valores podem sofrer alterações sem aviso prévio.\n"
        "ㅤ𖹭ㅤㅤ︶͏⏝︶͏⏝︶͏⏝︶⏝︶ ⠀  𖹭\n"
        "                      ⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀"
    )

    if categoria == "inicio":
        descricao_inicio = (
            f"**`⨳`१⠀﹒⠀<:__:1574458354225516666> ⠀﹒⠀TA__BELA__ {titulo_modo}⠀﹒⠀⏒⏒\n"
            f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            f"⩇⩇⠀﹒⠀⨳१﹒⠀<:Primogem:1576781841392861246>⠀﹒Giros\n"
            f"⩇⩇⠀﹒⠀▧१﹒⠀<:binapray:1571007177941061663>⠀﹒Exploração\n"
            f"⩇⩇⠀﹒⠀⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒End Games\n"
            f"⩇⩇⠀﹒⠀▧१﹒⠀`🃏`⠀﹒TCG\n"
            f"⩇⩇⠀﹒⠀⨳१﹒⠀<:roxo13:1574458359115948154>⠀﹒Coletáveis\n"
            f"⩇⩇⠀﹒⠀▧१﹒⠀<:Archon_Quest:1559786324586790912>⠀﹒Missões\n"
            f"⩇⩇⠀﹒⠀⨳१﹒⠀<:__:1529714751586697406>⠀﹒Up Geral\n"
            f"⩇⩇⠀﹒⠀▧१﹒⠀<:refino:1560884971487367170>⠀﹒Pesca\n"
            f"⩇⩇⠀﹒⠀⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Oculi & Outros\n"
            f"⩇⩇⠀﹒⠀▧१﹒⠀<:pontoroxo:1574885033054044410>⠀﹒Builds\n"
            f"⩇⩇⠀﹒⠀⨳१﹒⠀<:Fragile_resin:1559786322632245300>⠀﹒Cuidados \n"
            f"⩇⩇⠀﹒⠀▧१﹒⠀<:Lunnotar:1571007172035346533>⠀﹒Eventos \n"
            f"⩇⩇⠀﹒⠀⨳१﹒⠀<:BinaHeadpiece:1574885006260838520>⠀﹒Limiar \n"
            f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            f"⚘१⠀﹒⠀Clique nos botões abaixo para abrir os valores de cada categoria!\n"
            f"-# *⩇⩇⠀﹒⠀꣑𓍢⠀﹑⠀ <:2_midias:1577712864720855121> ⠀﹒⠀Os valores podem sofrer alterações sem aviso prévio.*\n"
            f"ㅤ*𖹭ㅤㅤ︶͏⏝︶͏⏝︶͏⏝︶⏝︶ ⠀  𖹭*\n"
            f"                      ⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**"
        )
        embed = discord.Embed(
            description=descricao_inicio,
            color=COR_VERMELHO,
        )
        embed.set_image(url=banner_modo)
        embed.set_footer(
            text=f"Boo Tao Services • Tabela {'Manual' if eh_manual else 'Script'}"
        )
        return embed

    elif categoria == "giros":
        pacotes_abaixo = PACOTES_GIROS[modo]["abaixo"]
        pacotes_acima = PACOTES_GIROS[modo]["acima"]

        linhas_abaixo = "\n".join(
            f"⪩⠀﹒⠀<:Primogem:1576781841392861246> ⠀﹕{qtd} giros: {_fmt_brl_tabela(val)}"
            for qtd, val in pacotes_abaixo.items()
        )
        linhas_acima = "\n".join(
            f"⪩⠀﹒⠀<:Primogem:1576781841392861246> ⠀﹕{qtd} giros: {_fmt_brl_tabela(val)}"
            for qtd, val in pacotes_acima.items()
        )

        descricao_giros = (
            f"**꣑𓍢⠀﹒⠀<:2_midias:1577712864720855121> ⠀﹒⠀`T` `A` `B` `E` `L` `A`⠀﹒⠀❜`𖹭`\n"
            f"⸺⠀﹒⠀`⪩⪨`⠀﹒⠀{titulo_modo}⠀﹒⠀<:Lunnotar:1571007172035346533> \n"
            f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            f"爱⠀﹒⠀<:__:1574458354225516666> ⠀﹒⠀`G` `I` `R` `O` `S`⠀﹒⠀＞\n"
            f"❜❜⠀﹒⠀<:__:1529714692522639440> ⠀﹒⠀⪩⠀﹒⠀ EXP. BAIXA \n"
            f"<:BinaHeadpiece:1574885006260838520>  ⠀﹒⠀`↷`⠀﹒⠀(Abaixo de 50%)\n"
            f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            f"{linhas_abaixo}\n"
            f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            f"❜❜⠀﹒⠀<:__:1529714692522639440> ⠀﹒⠀⪩⠀﹒⠀ EXP. ALTA \n"
            f"<:BinaHeadpiece:1574885006260838520>  ⠀﹒⠀`↷`⠀﹒⠀(Acima de 50%)\n"
            f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            f"{linhas_acima}\n"
            f"﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒﹒\n"
            f"*`⚠️`꣑⠀﹒⠀⏒⏒⠀﹒⠀AVISO: Os valores podem sofrer alterações sem aviso prévio.*\n"
            f"ㅤ*𖹭ㅤㅤ︶͏⏝︶͏⏝︶͏⏝︶⏝︶ ⠀  𖹭*\n"
            f"                      ⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**"
        )
        embed = discord.Embed(
            description=descricao_giros,
            color=COR_VERMELHO,
        )
        embed.set_image(url=banner_modo)
        embed.set_footer(
            text=f"Boo Tao Services • Tabela {'Manual' if eh_manual else 'Script'}"
        )
        return embed

    elif categoria == "exploracao":
        corpo = _corpo_exploracao(eh_manual)

    elif categoria == "endgames":
        if eh_manual:
            corpo = (
                "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀AB__IS__MO**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Por sala: **{v(4.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Andares 9 a 12: **{v(15.00)}**\n\n"
                "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀TE__AT__RO**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Fácil: **{_fmt_brl_tabela(5.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Normal: **{_fmt_brl_tabela(10.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Difícil: **{_fmt_brl_tabela(15.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Visionário: **{_fmt_brl_tabela(25.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Lunar: **{_fmt_brl_tabela(28.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Rastro: **{_fmt_brl_tabela(10.00)}**\n\n"
                "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀CON__FRON__TO**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Difícil: **{_fmt_brl_tabela(10.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Malefício: **{_fmt_brl_tabela(15.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Destemido: **{_fmt_brl_tabela(25.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Skins de Arma: **{_fmt_brl_tabela(35.00)}**"
            )
        else:
            corpo = (
                "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀AB__IS__MO**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Por sala: **{v(4.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Andares 9 a 12: **{v(15.00)}**\n\n"
                "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀TE__AT__RO**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Fácil: **{v(4.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Normal: **{v(7.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Difícil: **{v(10.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Visionário: **{v(15.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Lunar: **{v(18.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Rastro: **{v(4.00)}**\n\n"
                "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀CON__FRON__TO**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Difícil: **{v(8.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Malefício: **{v(10.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Destemido: **{v(15.00)}**\n"
                f"⨳१﹒⠀<:0001_cute:1574605314127433849>⠀﹒Skins de Arma: **{v(15.00)}**"
            )

    elif categoria == "tcg":
        corpo = (
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀TCG (CHA__MA__DO SA__GRA__DO DOS 7)**\n"
            f"⨳१﹒⠀`🃏`⠀﹒1 ao 10: **{_fmt_brl_tabela(35.00)}**\n"
            f"⨳१﹒⠀`🃏`⠀﹒4 ao 10: **{_fmt_brl_tabela(20.00)}**\n"
            f"⨳१﹒⠀`🃏`⠀﹒6 ao 10: **{_fmt_brl_tabela(18.00)}**\n"
            f"⨳१﹒⠀`🃏`⠀﹒8 ao 10: **{_fmt_brl_tabela(12.00)}**\n"
            f"⨳१﹒⠀`🃏`⠀﹒9 ao 10: **{_fmt_brl_tabela(10.00)}**\n\n"
            "-# 𓄲﹕⠀﹒⠀▧१⠀﹒⠀❜Observação: Os valores do TCG são os mesmos no Manual e no Script."
        )

    elif categoria == "coletaveis":
        unid_minerio = (
            _fmt_brl_tabela(round(0.30 * 1.25, 2))
            if eh_manual
            else _fmt_brl_tabela(0.30)
        )
        corpo = (
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀CO__LE__TÁ__VEIS__\n"
            f"⨳१﹒⠀<:roxo13:1574458359115948154>⠀﹒250x Madeiras: **{v(7.50)}**\n"
            f"⨳१﹒⠀<:roxo13:1574458359115948154>⠀﹒168x Especiarias: **{v(10.80)}**\n"
            f"⨳१﹒⠀<:roxo13:1574458359115948154>⠀﹒50x Minerais: **{v(10.00)}**\n"
            f"⨳१﹒⠀<:roxo13:1574458359115948154>⠀﹒Unidade de minério (completa): **{unid_minerio}**"
        )

    elif categoria == "missoes":
        corpo = (
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀MIS__SÕ__ES__\n"
            f"⨳१﹒⠀<:Archon_Quest:1559786324586790912>⠀﹒Missão de Mundo: **{v(7.00)}** por ato\n"
            f"⨳१﹒⠀<:Archon_Quest:1559786324586790912>⠀﹒Missão de Arconte: **{v(8.50)}** por ato\n"
            f"⨳१﹒⠀<:Archon_Quest:1559786324586790912>⠀﹒Missão Pequena: **{v(6.00)}**\n"
            f"⨳१﹒⠀<:Archon_Quest:1559786324586790912>⠀﹒Missão de Encontro: **{v(12.50)}** todos os atos\n"
            f"⨳१﹒⠀<:Archon_Quest:1559786324586790912>⠀﹒Missão Lendária: **{v(15.00)}** completa"
        )

    elif categoria == "up":
        corpo = (
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀PER__SO__NA__GEM__\n"
            f"⨳१﹒⠀<:__:1529714751586697406>⠀﹒Ascensão de Personagem: **{v(4.50)}** por ascensão\n"
            f"⨳१﹒⠀<:__:1529714751586697406>⠀﹒Personagem Completo: **{v(25.00)}**\n\n"
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀AR__MA__\n"
            f"⨳१﹒⠀<:__:1529714751586697406>⠀﹒Ascensão de Arma: **{v(4.00)}** por ascensão\n"
            f"⨳१﹒⠀<:__:1529714751586697406>⠀﹒Arma Completa: **{v(20.00)}**\n\n"
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀TA__LEN__TOS__\n"
            f"⨳१﹒⠀<:__:1529714751586697406>⠀﹒1 Talento até lvl 10: **{v(12.50)}**\n"
            f"⨳१﹒⠀<:__:1529714751586697406>⠀﹒3 Talentos até lvl 10: **{v(28.00)}**"
        )

    elif categoria == "pesca":
        corpo = (
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀VA__LO__RES DA PES__CA__\n"
            f"⨳१﹒⠀<:refino:1560884971487367170>⠀﹒Fisgada: **{v(20.00)}**\n"
            f"⨳१﹒⠀<:refino:1560884971487367170>⠀﹒Cada Refino (Fisgada): **{v(3.50)}**\n"
            f"⨳१﹒⠀<:refino:1560884971487367170>⠀﹒Cano PVC: **{v(28.00)}**\n"
            f"⨳१﹒⠀<:refino:1560884971487367170>⠀﹒Cada Refino (Cano PVC): **{v(3.50)}**"
        )

    elif categoria == "oculi":
        corpo = (
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀OC__U__LI\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Anemoculus: **{v(20.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Geoculus: **{v(30.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Electroculus: **{v(40.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Dendroculus: **{v(50.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Hydroculus: **{v(50.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Pyroculus: **{v(50.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Lunaroculus: **{v(65.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Cryoculus (7.2): **{v(55.00)}**\n\n"
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀OU__TROS__\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Crimson: **{v(18.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Diárias Crimson (por semana): **{v(6.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Espato Lumen: **{v(25.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Carpas Espirituais: **{v(25.00)}**\n"
            f"⨳१﹒⠀<:Lunoculus:1576773362045165698>⠀﹒Plumas de Luz Purificadora: **{v(25.00)}**"
        )

    elif categoria == "cuidados":
        corpo = (
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀CUI__DA__DOS__\n"
            f"⨳१﹒⠀<:Fragile_resin:1559786322632245300>⠀﹒7 dias: **{_fmt_brl_tabela(14.00)}**\n"
            f"⨳१﹒⠀<:Fragile_resin:1559786322632245300>⠀﹒15 dias: **{_fmt_brl_tabela(20.00)}**\n"
            f"⨳१﹒⠀<:Fragile_resin:1559786322632245300>⠀﹒30 dias: **{_fmt_brl_tabela(35.00)}**\n"
            f"⨳१﹒⠀<:Fragile_resin:1559786322632245300>⠀﹒60 dias: **{_fmt_brl_tabela(68.00)}**"
        )

    elif categoria == "eventos":
        corpo = (
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀EV__EN__TOS__\n"
            f"⨳१﹒⠀<:Lunnotar:1571007172035346533>⠀﹒Evento Principal: **{_fmt_brl_tabela(18.00)}**\n"
            f"⨳१﹒⠀<:Lunnotar:1571007172035346533>⠀﹒Evento Pequeno: **{_fmt_brl_tabela(12.00)}**\n"
            f"⨳१﹒⠀<:Lunnotar:1571007172035346533>⠀﹒Evento de Música: **{_fmt_brl_tabela(8.00)}**\n"
            f"⨳१﹒⠀<:Lunnotar:1571007172035346533>⠀﹒Evento de Gema do Miliastra: **{_fmt_brl_tabela(8.00)}**"
        )

    elif categoria == "limiar":
        valor_portal = 7.00 if eh_manual else 4.00
        valor_9_portais = valor_portal * 9
        corpo = (
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀LI__MI__AR__\n"
            f"⨳१﹒⠀<:BinaHeadpiece:1574885006260838520>⠀﹒Cada Portal: **{_fmt_brl_tabela(valor_portal)}**\n"
            f"⨳१﹒⠀<:BinaHeadpiece:1574885006260838520>⠀﹒9 Portais: **{_fmt_brl_tabela(valor_9_portais)}**"
        )

    else:  # builds
        taxa_resina = _fmt_brl_tabela(8.00) if eh_manual else v(8.00)
        val_normal = _fmt_brl_tabela(10.00) if eh_manual else v(10.00)
        val_mediana = _fmt_brl_tabela(18.00) if eh_manual else v(18.00)
        val_excelente = _fmt_brl_tabela(25.00) if eh_manual else v(25.00)
        corpo = (
            "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀BU__IL__DS__\n"
            "-# Lembrando que são apenas 4 peças e 1 coringa.\n"
            f"-# Caso a conta não tenha resinas, será cobrada uma taxa adicional de {taxa_resina}.\n\n"
            f"⨳१﹒⠀<:pontoroxo:1574885033054044410>⠀﹒**Normal:** **{val_normal}**\n"
            "-# Apenas 4 peças com status principais, sub status aleatórios.\n"
            f"⨳१﹒⠀<:pontoroxo:1574885033054044410>⠀﹒**Mediana:** **{val_mediana}**\n"
            f"⨳१﹒⠀<:pontoroxo:1574885033054044410>⠀﹒**Excelente:** **{val_excelente}**"
        )

    embed = discord.Embed(
        description=_descricao_categoria_tabela(titulo_modo, categoria, corpo),
        color=COR_VERMELHO,
    )
    embed.set_image(url=banner_modo)
    embed.set_footer(
        text=f"Boo Tao Services • Tabela {'Manual' if eh_manual else 'Script'}"
    )
    return embed


class CategoriasTabelaView(discord.ui.View):
    def __init__(self, modo: str):
        super().__init__(timeout=600)
        self.modo = modo

        categorias = [
            ("giros", "Giros", "<:Primogem:1576781841392861246>"),
            ("exploracao", "Exploração", "<:h_ss_pink7:1574458372235862270>"),
            ("endgames", "End Games", "<:0001_cute:1574605314127433849>"),
            ("tcg", "TCG", "🃏"),
            ("coletaveis", "Coletáveis", "<:roxo13:1574458359115948154>"),
            ("missoes", "Missões", "<:Archon_Quest:1559786324586790912>"),
            ("up", "Up Geral", "<:__:1529714751586697406>"),
            ("pesca", "Pesca", "<:refino:1560884971487367170>"),
            ("oculi", "Oculi & Outros", "<:Lunoculus:1576773362045165698>"),
            ("builds", "Builds", "<:pontoroxo:1574885033054044410>"),
            ("cuidados", "Cuidados", "<:Fragile_resin:1559786322632245300>"),
            ("eventos", "Eventos", "<:Lunnotar:1571007172035346533>"),
            ("limiar", "Limiar", "<:BinaHeadpiece:1574885006260838520>"),
        ]

        for cat_id, label, emoji in categorias:
            botao = discord.ui.Button(
                label=f"१⠀﹒⠀{label}⠀﹒⠀⨳",
                emoji=_parse_emoji_botao(emoji),
                style=discord.ButtonStyle.secondary,
            )
            botao.callback = self._criar_callback(cat_id)
            self.add_item(botao)

    def _criar_callback(self, cat_id: str):
        async def callback(interaction: discord.Interaction):
            embed = montar_embed_categoria_tabela(self.modo, cat_id)
            await interaction.response.edit_message(embed=embed, view=self)

        return callback


class TabelaValoresPrincipalView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)

    @discord.ui.button(
        label="१⠀﹒⠀Script⠀﹒⠀⨳ᰍ",
        emoji="<:emoji_170:1570990477874831492>",
        style=discord.ButtonStyle.secondary,
        custom_id="damselette_tabela_btn_script",
    )
    async def btn_script(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        embed = montar_embed_categoria_tabela("script", "inicio")
        await interaction.response.send_message(
            embed=embed, view=CategoriasTabelaView("script"), ephemeral=True
        )

    @discord.ui.button(
        label="१⠀﹒⠀Manual⠀﹒⠀⨳ᰍ",
        emoji="<:__:1529714751586697406>",
        style=discord.ButtonStyle.secondary,
        custom_id="damselette_tabela_btn_manual",
    )
    async def btn_manual(
        self, interaction: discord.Interaction, button: discord.ui.Button
    ):
        embed = montar_embed_categoria_tabela("manual", "inicio")
        await interaction.response.send_message(
            embed=embed, view=CategoriasTabelaView("manual"), ephemeral=True
        )


@bot.tree.command(
    name="tabelavalores",
    description="Envia a Tabela de Valores com botões de Script e Manual",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(canal="Canal onde enviar (padrão: canal atual)")
async def cmd_tabela_valores(
    interaction: discord.Interaction,
    canal: discord.TextChannel | None = None,
):
    destino = canal or interaction.channel
    if not isinstance(destino, discord.abc.Messageable):
        await interaction.response.send_message(
            "❌ Canal inválido para enviar a tabela.", ephemeral=True
        )
        return

    await destino.send(
        embed=montar_embed_tabela_principal(),
        view=TabelaValoresPrincipalView(),
    )
    mencao = destino.mention if hasattr(destino, "mention") else "o canal"
    await interaction.response.send_message(
        f"✅ Tabela de valores enviada em {mencao}!", ephemeral=True
    )
# ==============================================================================

# ==============================================================================
# 🎫 PAINEL & FORMULÁRIO DE SUPORTE (IGUAL À IMAGEM + EMBED PERSONALIZADO)
# ==============================================================================
OPCOES_MOTIVO_SUPORTE = [
    ("Suporte geral", "Opções não citadas abaixo"),
    ("Denúncias", "venha com provas."),
    ("Parcerias", "Veja os requisitos."),
    ("intermediário/mid", "não negociei sozinho."),
    ("Recompensas", "Resgatar Sorteio e eventos."),
]


def montar_embed_painel_suporte(usar_anexo: bool = False) -> discord.Embed:
    embed = discord.Embed(
        description=modelo_texto_2(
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
        )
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
            "❌ Este formulário só funciona em um servidor.", ephemeral=True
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

    slug_motivo = re.sub(
        r"[^a-z0-9]+", "-", motivo_escolhido.lower()
    ).strip("-")
    nome_canal = f"🍒・{slug_motivo}-{interaction.user.name}"[:100]

    canal_ticket = await guild.create_text_channel(
        name=nome_canal,
        category=categoria if isinstance(categoria, discord.CategoryChannel) else None,
        overwrites=overwrites,
        topic=f"Ticket de {interaction.user.id} | Suporte: {motivo_escolhido}",
    )

    if isinstance(interaction.user, discord.Member):
        await registrar_abertura_ticket_mensal(interaction.user, canal_ticket)
    await excluir_cupom_terca_ativo("ticket aberto por cliente")

    embed_suporte = discord.Embed(
        description=modelo_texto_2(
            "SUPORTE",
            "ATENDIMENTO",
            f"Olá {interaction.user.mention}, seja bem-vindo(a) ao seu atendimento! Nossa equipe já foi notificada.",
            [f"Motivo da abertura: {motivo_escolhido}"],
        )
    )
    embed_suporte.set_footer(text="Boo Tao Services • Suporte")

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
        f"✅ Ticket de suporte criado em {canal_ticket.mention}!", ephemeral=True
    )


class SelectMotivoSuporte(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(
                label=titulo,
                description=subtitulo,
                value=titulo,
            )
            for titulo, subtitulo in OPCOES_MOTIVO_SUPORTE
        ]
        super().__init__(
            placeholder="» . ’▯ . Motivo da abertura *",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="select_motivo_suporte_damsalette",
        )

    async def callback(self, interaction: discord.Interaction):
        view: FormularioSuporteSelectView = self.view  # type: ignore
        view.motivo_selecionado = self.values[0]
        await interaction.response.edit_message(
            content=f"✨ Motivo selecionado: **{view.motivo_selecionado}**. Agora clique em **Enviar** abaixo!",
            view=view,
        )


class BotaoEnviarSuporte(discord.ui.Button):
    def __init__(self):
        super().__init__(
            label="Enviar",
            emoji="✅",
            style=discord.ButtonStyle.success,
            custom_id="btn_enviar_suporte_damsalette",
        )

    async def callback(self, interaction: discord.Interaction):
        view: FormularioSuporteSelectView = self.view  # type: ignore
        if not view.motivo_selecionado:
            await interaction.response.send_message(
                "❌ Selecione uma opção no menu acima antes de clicar em **Enviar**!",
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
        embed_escolha = discord.Embed(
            description=(
                "**» . ’▯ . Motivo da abertura `*`\n\n"
                "🔘 **Suporte geral**\n"
                "-# Opções não citadas abaixo\n\n"
                "🔘 **Denúncias**\n"
                "-# venha com provas.\n\n"
                "🔘 **Parcerias**\n"
                "-# Veja os requisitos.\n\n"
                "🔘 **intermediário/mid**\n"
                "-# não negociei sozinho.\n\n"
                "🔘 **Recompensas**\n"
                "-# Resgatar Sorteio e eventos.**"
            ),
            color=COR_VERMELHO,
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
            "❌ Apenas a **dona** e a **equipe** podem enviar o painel de `/suporte`.",
            ephemeral=True,
        )
        return

    destino = canal or interaction.channel
    if not isinstance(destino, discord.abc.Messageable):
        await interaction.response.send_message(
            "❌ Canal inválido para enviar o painel.", ephemeral=True
        )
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
        f"✅ Painel de suporte enviado em {mencao}!", ephemeral=True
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
                    "❌ Informe o `valor` (ou use o campo `expressao`).", ephemeral=True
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
                        "❌ Não dá pra dividir por zero.", ephemeral=True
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
            "❌ Não dá pra dividir por zero.", ephemeral=True
        )
        return
    except (ValueError, SyntaxError, OverflowError, TypeError):
        await interaction.response.send_message(
            "❌ Não entendi algum número ou a conta. Exemplos: `10000`, `1.500,50`, `32,5`, `2k`.",
            ephemeral=True,
        )
        return

    linhas = [
        "**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀CAL__CULA__DORA⠀﹒<:__:1529714692522639440>",
        *[f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{p}" for p in passos],
        "",
        "`01`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Resultado:",
        f"-# ꣑९⠀﹒⠀↷⠀﹒⠀`{_calc_fmt(atual)}`",
    ]
    if equivale is not None:
        linhas += [
            "`02`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Equivale a:",
            f"-# ꣑९⠀﹒⠀↷⠀﹒⠀`{_calc_fmt(equivale)}%` do valor",
        ]
    if restante is not None:
        linhas += [
            "`03`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Restante (valor − resultado):",
            f"-# ꣑९⠀﹒⠀↷⠀﹒⠀`{_calc_fmt(restante)}`",
        ]
    linhas += [
        "︶͏⏝︶͏⏝︶͏⏝︶⏝︶",
        "   ⠀⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**",
    ]
    embed = discord.Embed(description="\n".join(linhas), color=COR_VERMELHO)
    embed.set_footer(text="Boo Tao Services • Calculadora")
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
    corpo = [f"**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀{titulo}⠀﹒<:__:1529714692522639440>"]
    for i, (rotulo, valor) in enumerate(linhas, start=1):
        corpo.append(f"`0{i}`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀{rotulo}:")
        corpo.append(f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{valor}")
    corpo.append("︶͏⏝︶͏⏝︶͏⏝︶⏝︶")
    corpo.append("   ⠀⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**")
    emb = discord.Embed(description="\n".join(corpo), color=COR_VERMELHO)
    emb.set_footer(text="Boo Tao Services • Convites")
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
            f"**✿ᰍ⠀﹒⠀<a:emoji_175:1571478800011894855> १⠀﹒⠀LOG DE CONVITE⠀﹒<:__:1529714692522639440>\n"
            f"`01`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Membro:\n"
            f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{member.mention} (`{member.id}`)\n"
            f"`02`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Convidado por:\n"
            f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{convidado_por}\n"
            f"`03`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Convite:\n"
            f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{convite_txt}\n"
            f"`04`⠀﹒⠀<:__:1574458354225516666>⠀﹒⠀Conta criada:\n"
            f"-# ꣑९⠀﹒⠀↷⠀﹒⠀{discord.utils.format_dt(member.created_at, 'R')}\n"
            f"︶͏⏝︶͏⏝︶͏⏝︶⏝︶\n"
            f"   ⠀⑅⠀⠀⠀ ⑅⠀⠀⠀⑅⠀⠀ ⠀⑅⠀⠀**"
        ),
        color=COR_VERMELHO,
    )
    embed.set_thumbnail(url=member.display_avatar.url)
    embed.set_footer(text=f"Boo Tao Services • Membros: {guild.member_count}")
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
            f"❌ JSON inválido: {e.msg} (linha {e.lineno}, coluna {e.colno}).",
            ephemeral=True,
        )
        return

    try:
        conteudo, embeds, view, avisos = _json_montar(dados)
    except (ValueError, TypeError, KeyError, AttributeError) as e:
        await interaction.followup.send(f"❌ Não consegui montar a mensagem: {e}", ephemeral=True)
        return

    if not conteudo and not embeds:
        await interaction.followup.send(
            "❌ O JSON não tem `content` nem `embeds` para enviar.", ephemeral=True
        )
        return

    try:
        await destino.send(content=conteudo, embeds=embeds, view=view)
    except discord.Forbidden:
        await interaction.followup.send(
            "❌ Não tenho permissão para enviar nesse canal.", ephemeral=True
        )
        return
    except discord.HTTPException as e:
        await interaction.followup.send(
            f"❌ O Discord recusou a mensagem: {str(e.text)[:400]}", ephemeral=True
        )
        return

    mencao = destino.mention if hasattr(destino, "mention") else "o canal"
    resposta = f"✅ Mensagem enviada em {mencao}!"
    if avisos:
        resposta += "\n" + "\n".join(f"⚠️ {a}" for a in avisos[:5])
    await interaction.followup.send(resposta, ephemeral=True)


class JsonEmbedModal(discord.ui.Modal):
    def __init__(self, destino: discord.abc.Messageable):
        super().__init__(title="Criar mensagem via JSON")
        self.destino = destino
        self.json_texto = discord.ui.TextInput(
            label="JSON (embeds / components)",
            style=discord.TextStyle.paragraph,
            placeholder='{"embeds":[{"description":"oi","color":14173432}]}',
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
        await interaction.response.send_message("❌ Canal inválido.", ephemeral=True)
        return

    if arquivo is not None:
        if arquivo.size > 300_000:
            await interaction.response.send_message(
                "❌ Arquivo grande demais (máx. 300 KB).", ephemeral=True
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
            "SELECT cargo_id, nome, emoji FROM cores_cargos ORDER BY ordem, cargo_id"
        )
        rows = await cur.fetchall()

    CARGOS_CORES[:] = [(r[0], r[1]) for r in rows]
    EMOJIS_CORES.clear()
    EMOJIS_CORES.update({r[1]: r[2] for r in rows})


async def salvar_cor_db(cargo_id: int, nome: str, emoji: str):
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
                "INSERT INTO cores_cargos (cargo_id, nome, emoji, ordem) "
                "VALUES (?, ?, ?, ?)",
                (cargo_id, nome, emoji, ordem),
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


async def atualizar_paineis_cores() -> tuple[int, int]:
    """Re-edita todos os painéis de cores salvos. Retorna (atualizados, falhas)."""
    ok = 0
    falhas = 0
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


def montar_embeds_cores() -> list[discord.Embed]:
    linhas = [
        f"⪩⠀﹒⠀❜<:v_lacinho:1580280717093503148> ⠀﹒⠀<@&{cargo_id}>"
        for cargo_id, _ in CARGOS_CORES
    ]
    return [
        discord.Embed(description=DESCRICAO_CORES_1, color=COR_VERMELHO),
        discord.Embed(description="\n".join(linhas), color=COR_VERMELHO),
    ]


# ------------------------------------------------------------------------------
# Menu / view do painel
# ------------------------------------------------------------------------------
class CoresSelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(
                label=nome_padrao_cor(nome),
                value=str(cargo_id),
            )
            for cargo_id, nome in CARGOS_CORES[:MAX_CORES_MENU]
        ]
        if not options:  # o Discord não aceita menu vazio
            options = [discord.SelectOption(label="Nenhuma cor criada ainda", value="0")]
        super().__init__(
            placeholder="✿ ﹒ escolha a cor do seu nome",
            min_values=1,
            max_values=1,
            options=options,
            custom_id="select_cores_damselette",
        )

    async def callback(self, interaction: discord.Interaction):
        guild = interaction.guild
        membro = interaction.user
        if not guild or not isinstance(membro, discord.Member):
            await interaction.response.send_message(
                "❌ Só funciona dentro do servidor.", ephemeral=True
            )
            return

        cargo = guild.get_role(int(self.values[0]))
        if cargo is None or self.values[0] == "0":
            await interaction.response.send_message(
                "❌ Esse cargo de cor não existe mais.", ephemeral=True
            )
            return

        await interaction.response.defer(ephemeral=True)
        ids_cores = {cargo_id for cargo_id, _ in CARGOS_CORES}
        outras = [r for r in membro.roles if r.id in ids_cores and r.id != cargo.id]
        try:
            if cargo in membro.roles:
                await membro.remove_roles(cargo, reason="Cores: removeu a cor")
                aviso = f"🗑️ Cor {cargo.mention} removida."
            else:
                if outras:
                    await membro.remove_roles(*outras, reason="Cores: trocou de cor")
                await membro.add_roles(cargo, reason="Cores: escolheu a cor")
                aviso = f"✨ Cor {cargo.mention} aplicada!"
        except discord.Forbidden:
            aviso = (
                "❌ Não tenho permissão para mexer nesse cargo. "
                "Coloque o cargo do bot acima dos cargos de cor."
            )
        except discord.HTTPException:
            aviso = "❌ Deu erro ao trocar a cor, tente de novo."
        await interaction.followup.send(
            aviso, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
        )


class CoresView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(CoresSelect())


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
            "❌ Canal inválido para enviar o painel.", ephemeral=True
        )
        return

    if not CARGOS_CORES:
        await interaction.response.send_message(
            "❌ Ainda não há cores. Crie a primeira com `/criar_cor` e depois use `/cores`.",
            ephemeral=True,
        )
        return
    await interaction.response.defer(ephemeral=True)
    msg = await destino.send(embeds=montar_embeds_cores(), view=CoresView())
    # guarda o painel para o /editarpainel_cor e o /criar_cor conseguirem atualizá-lo
    await salvar_painel_cores(msg.id, msg.channel.id)
    mencao = destino.mention if hasattr(destino, "mention") else "o canal"
    await interaction.followup.send(
        f"✅ Painel de cores enviado em {mencao}!", ephemeral=True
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
    adicionar_ao_painel="Adicionar já no painel /cores e atualizar os painéis enviados (padrão: sim)",
)
async def cmd_criar_cor(
    interaction: discord.Interaction,
    nome: str,
    emoji: str,
    cor: str,
    adicionar_ao_painel: bool = True,
):
    guild = interaction.guild
    if guild is None:
        await interaction.response.send_message(
            "❌ Use este comando dentro do servidor.", ephemeral=True
        )
        return

    nome = nome.strip().lower()
    emoji = emoji.strip()
    if not nome or len(nome) > 40:
        await interaction.response.send_message(
            "❌ O nome precisa ter entre 1 e 40 caracteres.", ephemeral=True
        )
        return
    if not emoji_valido(emoji):
        await interaction.response.send_message(
            "❌ Use um emoji normal (ex: 🍑). Emoji customizado do servidor não "
            "funciona em nome de cargo nem no menu.",
            ephemeral=True,
        )
        return
    cor_obj = parse_cor_hex(cor)
    if cor_obj is None:
        await interaction.response.send_message(
            "❌ Cor inválida. Use um hex como `#FFB38A` ou `FFB38A`.", ephemeral=True
        )
        return
    if any(n.lower() == nome for _, n in CARGOS_CORES):
        await interaction.response.send_message(
            f"❌ Já existe uma cor chamada **{nome}** no painel.", ephemeral=True
        )
        return
    if adicionar_ao_painel and len(CARGOS_CORES) >= MAX_CORES_MENU:
        await interaction.response.send_message(
            f"❌ O menu já está com {MAX_CORES_MENU} cores (limite do Discord). "
            "Remova alguma com `/editarpainel_cor` antes.",
            ephemeral=True,
        )
        return

    await interaction.response.defer(ephemeral=True)
    nome_cargo = nome_cargo_cor(emoji, nome)
    try:
        cargo = await guild.create_role(
            name=nome_cargo,
            colour=cor_obj,
            permissions=discord.Permissions.none(),
            reason=f"/criar_cor por {interaction.user}",
        )
    except discord.Forbidden:
        await interaction.followup.send(
            "❌ Não tenho permissão de **Gerenciar Cargos**.", ephemeral=True
        )
        return
    except discord.HTTPException as e:
        await interaction.followup.send(
            f"❌ Erro ao criar o cargo: {e}", ephemeral=True
        )
        return

    # tenta deixar o cargo novo na mesma altura dos outros cargos de cor
    try:
        for ref_id, _ in reversed(CARGOS_CORES):
            ref = guild.get_role(ref_id)
            if ref is not None:
                await cargo.edit(position=ref.position, reason="/criar_cor: posição")
                break
    except discord.HTTPException:
        pass

    texto = f"✅ Cargo {cargo.mention} criado (`{nome_cargo}`, cor `#{cor_obj.value:06X}`)."
    if adicionar_ao_painel:
        await salvar_cor_db(cargo.id, nome, emoji)
        ok, falhas = await atualizar_paineis_cores()
        texto += f"\n🎨 Adicionada ao painel de cores ({ok} painel(is) atualizado(s))."
        if ok == 0:
            texto += (
                "\n⚠️ Nenhum painel salvo ainda. Envie um novo com `/cores` ou aponte "
                "o antigo com `/editarpainel_cor` (opção `mensagem`)."
            )
        if falhas:
            texto += f"\n⚠️ {falhas} painel(is) não consegui atualizar."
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
                "❌ Não entendi a `mensagem`. Mande o link da mensagem (botão direito → "
                "Copiar link) ou o ID dela estando no mesmo canal.",
                ephemeral=True,
            )
            return
        try:
            canal = bot.get_channel(ids[0]) or await bot.fetch_channel(ids[0])
            await canal.fetch_message(ids[1])
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            await interaction.followup.send(
                "❌ Não achei essa mensagem (ou não tenho acesso).", ephemeral=True
            )
            return
        await salvar_painel_cores(ids[1], ids[0])
        linhas.append("📌 Painel passou a ser acompanhado.")

    # 2) ação
    if acao.value in ("adicionar", "remover") and cargo is None:
        await interaction.followup.send(
            "❌ Escolha o `cargo` para essa ação.", ephemeral=True
        )
        return

    if acao.value == "adicionar":
        existente = next((n for cid, n in CARGOS_CORES if cid == cargo.id), None)
        if existente is None and len(CARGOS_CORES) >= MAX_CORES_MENU:
            await interaction.followup.send(
                f"❌ O menu já está com {MAX_CORES_MENU} cores (limite do Discord). "
                "Remova alguma antes.",
                ephemeral=True,
            )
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
                "❌ Use um emoji normal (ex: 🍑). Emoji customizado não funciona no menu.",
                ephemeral=True,
            )
            return
        if any(
            n.lower() == nome_final and cid != cargo.id for cid, n in CARGOS_CORES
        ):
            await interaction.followup.send(
                f"❌ Já existe outra cor chamada **{nome_final}** no painel.",
                ephemeral=True,
            )
            return

        await salvar_cor_db(cargo.id, nome_final, emoji_final)
        verbo = "atualizada" if existente else "adicionada"
        linhas.append(f"🎨 Cor {cargo.mention} {verbo}: {nome_padrao_cor(nome_final)}")

    elif acao.value == "remover":
        if not any(cid == cargo.id for cid, _ in CARGOS_CORES):
            await interaction.followup.send(
                "❌ Esse cargo não está no painel de cores.", ephemeral=True
            )
            return
        if len(CARGOS_CORES) <= 1:
            await interaction.followup.send(
                "❌ O painel precisa ter pelo menos 1 cor.", ephemeral=True
            )
            return
        await remover_cor_db(cargo.id)
        linhas.append(f"🗑️ {cargo.mention} saiu do painel (o cargo continua no servidor).")

    # 3) atualiza as mensagens
    ok, falhas = await atualizar_paineis_cores()
    linhas.append(f"✅ {ok} painel(is) atualizado(s).")
    if ok == 0:
        linhas.append(
            "⚠️ Nenhum painel salvo. Envie um novo com `/cores` ou use a opção `mensagem`."
        )
    if falhas:
        linhas.append(f"⚠️ {falhas} painel(is) não consegui atualizar.")
    linhas.append(f"📊 Cores no menu: {len(CARGOS_CORES)}/{MAX_CORES_MENU}")

    await interaction.followup.send(
        "\n".join(linhas),
        ephemeral=True,
        allowed_mentions=discord.AllowedMentions.none(),
    )


# ==============================================================================
# 📊 /statsfarm (pedidos pegos e avaliações de cada farm)
# ==============================================================================
@bot.tree.command(
    name="statsfarm",
    description="Mostra quantos pedidos cada farm pegou e quantas avaliações recebeu",
)
@app_commands.describe(farm="Farm específico (se vazio, mostra o ranking de todos)")
async def cmd_stats_farm(
    interaction: discord.Interaction, farm: discord.Member | None = None
):
    await interaction.response.defer(ephemeral=True)
    stats = await buscar_stats_farms()

    if farm is not None:
        s = stats.get(farm.id, {"pedidos": 0, "avaliacoes": 0, "media": 0.0, "cinco": 0})
        media = f"{s['media']:.2f}/5 ⭐" if s["avaliacoes"] else "sem avaliações"
        descricao = modelo_texto_2(
            "STATS",
            "FARM",
            f"{farm.mention}",
            [
                f"Pedidos pegos: `{s['pedidos']}`",
                f"Avaliações: `{s['avaliacoes']}` (5 estrelas: `{s['cinco']}`)",
                f"Média: `{media}`",
            ],
        )
    else:
        if not stats:
            await interaction.followup.send(
                "📭 Ainda não há pedidos registrados. A contagem começa a valer a partir de agora.",
                ephemeral=True,
            )
            return
        ordenados = sorted(
            stats.items(), key=lambda kv: (kv[1]["pedidos"], kv[1]["avaliacoes"]), reverse=True
        )[:25]
        linhas = []
        for pos, (farm_id, s) in enumerate(ordenados, start=1):
            media = f" • média {s['media']:.2f}⭐" if s["avaliacoes"] else ""
            linhas.append(
                f"`{pos:02d}`﹒<@{farm_id}>⠀﹕⠀**{s['pedidos']}** pedidos • "
                f"**{s['avaliacoes']}** avaliações{media}"
            )
        descricao = modelo_texto_2(
            "STATS",
            "FARMS",
            "Ranking de pedidos pegos e avaliações recebidas.",
            linhas,
        )

    embed = discord.Embed(description=descricao[:4096], color=COR_VERMELHO)
    embed.set_footer(text="Boo Tao Services • Contagem desde o registro de pedidos")
    await interaction.followup.send(
        embed=embed, ephemeral=True, allowed_mentions=discord.AllowedMentions.none()
    )


# ==============================================================================
# ⚙️ CONFIGURAÇÃO POR COMANDO (/definir_*)
# ==============================================================================
# Em vez de editar IDs no código, use os comandos /definir_*. Os valores ficam
# salvos no banco (loja.db) e são carregados toda vez que o bot liga.
ID_CANAL_CORES = 0
ID_CANAL_BOOST = 0
ID_CANAL_SERVICOS = 0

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
    "canal_termos": ("ID_CANAL_TERMOS", "ID_CANAL_TERMOS_CLIENTE"),
    "canal_ticket": ("ID_CATEGORIA_TICKETS",),
    "canal_feedback": ("ID_CANAL_FEEDBACK",),
    "canal_demanda": ("ID_CANAL_VOZ_DEMANDA",),
    "canal_servicos": ("ID_CANAL_SERVICOS",),
    "cargo_manual": ("ID_CARGO_EQUIPE_MANUAL",),
    "cargo_script": ("ID_CARGO_EQUIPE_SCRIPT",),
    "categoria_finalizados": ("ID_CATEGORIA_FINALIZADOS",),
}

# nomes bonitos para o /ver_configuracoes
CONFIG_ROTULOS: dict[str, str] = {
    "canal_parceria": "Canal de parcerias",
    "canal_pedidosgeral": "Canal de pedidos (geral)",
    "canal_cores": "Canal de cores",
    "canal_logs": "Canal de logs",
    "canal_contador": "Contador de membros",
    "canal_pedidos_finalizados": "Canal de pedidos finalizados",
    "canal_boost": "Canal de boost",
    "canal_regras": "Canal de regras",
    "canal_termos": "Canal de termos",
    "canal_ticket": "Categoria dos tickets",
    "canal_feedback": "Canal de feedback",
    "canal_demanda": "Canal de demanda",
    "canal_servicos": "Canal de serviços",
    "cargo_manual": "Cargo Manual",
    "cargo_script": "Cargo Script",
    "categoria_finalizados": "Categoria de finalizados",
}

EMOJI_ASSUMIR_PADRAO = "<a:hutaolick1:1511450421263208460>"


async def init_db_config():
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            "CREATE TABLE IF NOT EXISTS config_servidor ("
            "chave TEXT PRIMARY KEY, valor TEXT NOT NULL)"
        )
        await db.commit()


async def salvar_config(chave: str, valor: str):
    async with aiosqlite.connect(DB_LOJA) as db:
        await db.execute(
            "INSERT INTO config_servidor (chave, valor) VALUES (?, ?) "
            "ON CONFLICT(chave) DO UPDATE SET valor = excluded.valor",
            (chave, valor),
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


async def _definir_config(chave: str, valor: int | str):
    await salvar_config(chave, str(valor))
    _aplicar_config(chave, str(valor))


def mencao_canal(canal_id: int, fallback: str) -> str:
    return f"<#{canal_id}>" if canal_id else fallback


def mencao_termos() -> str:
    return mencao_canal(ID_CANAL_TERMOS, "o canal de termos")


def _fabricar_comando_config(
    nome: str,
    descricao: str,
    chave: str,
    tipo,
    nome_param: str,
    desc_param: str,
    rotulo: str,
):
    """Cria um comando /definir_* que recebe 1 canal/categoria/cargo e salva."""

    async def _cmd(interaction: discord.Interaction, **kwargs):
        alvo = kwargs[nome_param]
        await _definir_config(chave, alvo.id)

        if chave == "canal_ticket":
            # a categoria dos tickets também entra na contagem de demanda
            if alvo.id not in CATEGORIAS_TICKET_DEMANDA:
                novas = list(CATEGORIAS_TICKET_DEMANDA) + [alvo.id]
                await _definir_config("categorias_demanda", json.dumps(novas))

        extra = ""
        if chave == "canal_contador":
            try:
                await atualizar_contador()
            except Exception:
                extra = "\n-# O nome será atualizado no próximo ciclo (até 5 minutos)."
        elif chave == "canal_demanda" and interaction.guild:
            try:
                await atualizar_canal_voz_demanda(
                    interaction.guild, obter_total_tickets_abertos(interaction.guild)
                )
            except Exception:
                extra = "\n-# O nome será atualizado no próximo ciclo."

        mencao = alvo.mention if hasattr(alvo, "mention") and not isinstance(
            alvo, discord.CategoryChannel
        ) else f"**{alvo.name}**"
        await interaction.response.send_message(
            f"✅ **{rotulo}** definido para {mencao}.{extra}", ephemeral=True
        )

    _cmd.__signature__ = inspect.Signature(
        [
            inspect.Parameter(
                "interaction",
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=discord.Interaction,
            ),
            inspect.Parameter(
                nome_param,
                inspect.Parameter.POSITIONAL_OR_KEYWORD,
                annotation=tipo,
            ),
        ]
    )
    app_commands.describe(**{nome_param: desc_param})(_cmd)
    comando = app_commands.Command(name=nome, description=descricao, callback=_cmd)
    comando.default_permissions = discord.Permissions(administrator=True)
    bot.tree.add_command(comando)


_CANAL_TEXTO = discord.TextChannel
_CANAL_VOZ_OU_TEXTO = discord.VoiceChannel | discord.TextChannel
_CATEGORIA = discord.CategoryChannel

for _args in (
    ("definir_canal_parceria", "Define o canal de parcerias", "canal_parceria",
     _CANAL_TEXTO, "canal", "Canal onde as parcerias são postadas", "Canal de parcerias"),
    ("definir_canal_pedidosgeral", "Define o canal onde os pedidos (script/manual) são postados",
     "canal_pedidosgeral", _CANAL_TEXTO, "canal", "Canal de pedidos geral", "Canal de pedidos"),
    ("definir_canal_cores", "Define o canal de cores", "canal_cores",
     _CANAL_TEXTO, "canal", "Canal do painel de cores", "Canal de cores"),
    ("definir_canal_logs", "Define o canal de logs", "canal_logs",
     _CANAL_TEXTO, "canal", "Canal de logs (tickets e convites)", "Canal de logs"),
    ("definir_canal_contadordemembros", "Define o canal do contador de membros", "canal_contador",
     _CANAL_VOZ_OU_TEXTO, "canal", "Canal que mostra o número de membros", "Contador de membros"),
    ("definir_canal_finalizados", "Define o canal de pedidos finalizados (entregas)",
     "canal_pedidos_finalizados", _CANAL_TEXTO, "canal", "Canal de pedidos finalizados",
     "Canal de pedidos finalizados"),
    ("definir_canal_regras", "Define o canal de regras", "canal_regras",
     _CANAL_TEXTO, "canal", "Canal de regras", "Canal de regras"),
    ("definir_canal_termos", "Define o canal de termos", "canal_termos",
     _CANAL_TEXTO, "canal", "Canal de termos", "Canal de termos"),
    ("definir_canal_ticket", "Define a categoria onde os tickets são abertos", "canal_ticket",
     _CATEGORIA, "categoria", "Categoria dos tickets", "Categoria dos tickets"),
    ("definir_canal_feedback", "Define o canal de feedback", "canal_feedback",
     _CANAL_TEXTO, "canal", "Canal de feedback", "Canal de feedback"),
    ("definir_canal_demanda", "Define o canal de voz que mostra a demanda", "canal_demanda",
     _CANAL_VOZ_OU_TEXTO, "canal", "Canal que mostra a demanda de tickets", "Canal de demanda"),
    ("definir_canal_servicos", "Define o canal de serviços (usado nas boas-vindas)", "canal_servicos",
     _CANAL_TEXTO, "canal", "Canal de serviços", "Canal de serviços"),
    ("definir_cargomanual", "Define o cargo dos farms Manual", "cargo_manual",
     discord.Role, "cargo", "Cargo marcado nos pedidos manuais", "Cargo Manual"),
    ("definir_cargoscript", "Define o cargo dos farms Script", "cargo_script",
     discord.Role, "cargo", "Cargo marcado nos pedidos script", "Cargo Script"),
    ("definir_categoria_finalizados", "Define a categoria dos tickets finalizados",
     "categoria_finalizados", _CATEGORIA, "categoria", "Categoria de finalizados",
     "Categoria de finalizados"),
):
    _fabricar_comando_config(*_args)


@bot.tree.command(
    name="definir_canal_boost",
    description="Define o canal onde sai a mensagem de agradecimento por boost",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(
    canal="Canal de boost",
    postar_vantagens="Também postar agora o painel com as vantagens de dar boost",
)
async def cmd_definir_canal_boost(
    interaction: discord.Interaction,
    canal: discord.TextChannel,
    postar_vantagens: bool = False,
):
    await _definir_config("canal_boost", canal.id)
    texto = f"✅ **Canal de boost** definido para {canal.mention}."
    if postar_vantagens:
        try:
            await canal.send(embed=montar_embed_seja_boost())
            texto += "\n-# Painel de vantagens postado."
        except discord.Forbidden:
            texto += "\n⚠️ Não tenho permissão para enviar mensagens nesse canal."
    await interaction.response.send_message(texto, ephemeral=True)


@bot.tree.command(
    name="definir_emoji_assumir_pedido",
    description="Define o emoji que os farms usam para assumir um pedido",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(emoji="Emoji (ex.: <a:nome:123456> ou um emoji comum)")
async def cmd_definir_emoji_assumir(interaction: discord.Interaction, emoji: str):
    emoji = emoji.strip()
    parcial = discord.PartialEmoji.from_str(emoji)
    if not emoji or (not parcial.id and len(emoji) > 8):
        await interaction.response.send_message(
            "❌ Emoji inválido. Envie um emoji do servidor (ex.: `<a:nome:123456>`) ou um emoji comum.",
            ephemeral=True,
        )
        return
    await _definir_config("emoji_assumir", emoji)
    await interaction.response.send_message(
        f"✅ Emoji de assumir pedido definido para {EMOJI_REACAO_PEDIDO}.\n"
        "-# Vale para os próximos pedidos postados.",
        ephemeral=True,
    )


@bot.tree.command(
    name="definir_categorias",
    description="Define as categorias contadas na demanda de tickets e nos pedidos pegos pelos farms",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(
    categoria1="Categoria 1",
    categoria2="Categoria 2 (opcional)",
    categoria3="Categoria 3 (opcional)",
    categoria4="Categoria 4 (opcional)",
    categoria5="Categoria 5 (opcional)",
)
async def cmd_definir_categorias(
    interaction: discord.Interaction,
    categoria1: discord.CategoryChannel,
    categoria2: discord.CategoryChannel | None = None,
    categoria3: discord.CategoryChannel | None = None,
    categoria4: discord.CategoryChannel | None = None,
    categoria5: discord.CategoryChannel | None = None,
):
    cats = [
        c
        for c in (categoria1, categoria2, categoria3, categoria4, categoria5)
        if c is not None
    ]
    ids = list(dict.fromkeys(c.id for c in cats))
    await _definir_config("categorias_demanda", json.dumps(ids))
    if interaction.guild:
        try:
            await atualizar_canal_voz_demanda(
                interaction.guild, obter_total_tickets_abertos(interaction.guild)
            )
        except Exception:
            pass
    nomes = ", ".join(f"**{c.name}**" for c in cats)
    await interaction.response.send_message(
        f"✅ Categorias da demanda definidas: {nomes}.", ephemeral=True
    )


@bot.tree.command(
    name="ver_configuracoes",
    description="Mostra tudo que já foi configurado com os comandos /definir_*",
)
@app_commands.default_permissions(administrator=True)
async def cmd_ver_configuracoes(interaction: discord.Interaction):
    def _linha(rotulo: str, valor: int, tipo: str) -> str:
        if not valor:
            return f"⪩⠀﹒⠀{rotulo}: ❌ não definido"
        prefixo = "<@&" if tipo == "cargo" else "<#"
        return f"⪩⠀﹒⠀{rotulo}: {prefixo}{valor}>"

    linhas = []
    for chave, rotulo in CONFIG_ROTULOS.items():
        var = CONFIG_ITENS[chave][0]
        tipo = "cargo" if chave.startswith("cargo_") else "canal"
        linhas.append(_linha(rotulo, globals().get(var, 0), tipo))
    cats = (
        ", ".join(f"<#{c}>" for c in CATEGORIAS_TICKET_DEMANDA)
        if CATEGORIAS_TICKET_DEMANDA
        else "❌ não definido"
    )
    linhas.append(f"⪩⠀﹒⠀Categorias da demanda: {cats}")
    linhas.append(f"⪩⠀﹒⠀Emoji de assumir pedido: {EMOJI_REACAO_PEDIDO}")
    sem_img = [r for _, (v, r) in IMAGENS_CONFIG.items() if not globals().get(v)]
    com_img = len(IMAGENS_CONFIG) - len(sem_img)
    linhas.append(f"⪩⠀﹒⠀Imagens definidas: {com_img}/{len(IMAGENS_CONFIG)}")
    if sem_img:
        linhas.append("-# Sem imagem: " + ", ".join(sem_img))
    embed = discord.Embed(
        title="Configurações do bot", description="\n".join(linhas)[:4096]
    )
    await interaction.response.send_message(embed=embed, ephemeral=True)


# ==============================================================================
# 🚀 BOOST (mensagem de agradecimento + painel de vantagens)
# ==============================================================================
def montar_embed_boost() -> discord.Embed:
    return discord.Embed(
        description=(
            "**✿ᰍ⠀﹒⠀<a:v_bow:1580280726841204846> ⠀﹒⠀`B` `O` `O` `S` `T`⠀﹒⠀⩇⩇\n"
            "𓄲⠀﹒⠀`🍄`१⠀﹒⠀REC__EBIDO__⠀﹒⠀❜୧\n"
            f"{SEP_TEXTO}\n"
            "### ✿꣑⠀﹒*❜*<a:hutao_bye_bye:1581120156568920186> ﹒Muito __obrigada__ pelo Boost﹒*!*!\n"
            "𓏵\u200e⠀﹒⠀*✿ᰍ*⠀﹒⠀Seu apoio deixou a Boo Tao Services ainda mais especial⠀﹒⠀⏒⏒\n"
            " <:HuTao_Adorable:1581129233139368117> ⠀﹒⠀❜`🍓`⠀﹒⠀Esperamos continuar contando com você por aqui.\n"
            "Obrigada por fazer parte da nossa comunidade﹒⠀*!*!⠀﹒⠀<:stardew_telefone:1581090438943871067> \n"
            f"{SEP_TEXTO}\n"
            "-# *!*!⠀﹒⠀\u034f𝜚⠀﹒⠀nf2u: damselette.y⠀﹒⠀\u034f✿१\n"
            f"{DECOR_FECHO_B}"
        )
    )


def montar_embed_seja_boost() -> discord.Embed:
    return discord.Embed(
        description=(
            "**✿ᰍ⠀﹒⠀<a:v_bow:1580280726841204846> ⠀﹒⠀RECO__MPENSAS __⠀﹒⠀⩇⩇\n"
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
            f"{DECOR_FECHO_B}"
        )
    )


_boost_recente: dict[tuple[int, int], float] = {}


async def _enviar_agradecimento_boost(member: discord.Member):
    if not ID_CANAL_BOOST:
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
            ("Termos", ID_CANAL_TERMOS),
            ("Serviços", ID_CANAL_SERVICOS),
        )
    )
    return discord.Embed(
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


@bot.listen("on_member_join")
async def _boas_vindas_membro(member: discord.Member):
    if member.bot:
        return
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


def _url_ok(texto: str) -> str:
    texto = (texto or "").strip()
    return texto if texto.startswith(("http://", "https://")) else ""


def montar_embed_painel(dados: dict) -> discord.Embed:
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
                "❌ Este botão não existe mais.", ephemeral=True
            )
            return

        acao = botao.get("acao")
        texto = botao.get("texto") or ""

        if acao == "mensagem_texto":
            await interaction.response.send_message(
                texto or "\u200b", ephemeral=True
            )
            return

        if acao == "mensagem_embed":
            embed = discord.Embed(
                title=(botao.get("titulo") or None),
                description=(texto or "\u200b")[:4096],
            )
            await interaction.response.send_message(embed=embed, ephemeral=True)
            return

        if acao in ("cargo_dar", "cargo_alternar"):
            await self._cargo(interaction, botao, acao)
            return

        await interaction.response.send_message(
            "❌ Este botão não tem uma ação configurada.", ephemeral=True
        )

    async def _cargo(self, interaction: discord.Interaction, botao: dict, acao: str):
        membro = interaction.user
        cargo = interaction.guild.get_role(int(botao.get("cargo_id") or 0))
        if not isinstance(membro, discord.Member) or cargo is None:
            await interaction.response.send_message(
                "❌ O cargo deste botão não foi encontrado.", ephemeral=True
            )
            return
        if cargo.permissions.administrator:
            await interaction.response.send_message(
                "❌ Por segurança, botões não podem entregar cargos de administrador.",
                ephemeral=True,
            )
            return

        confirmacao = botao.get("texto") or ""
        tem = cargo in membro.roles
        try:
            if tem and acao == "cargo_dar":
                await interaction.response.send_message(
                    f"✅ Você já tem o cargo {cargo.mention}.",
                    ephemeral=True,
                    allowed_mentions=discord.AllowedMentions.none(),
                )
                return
            if tem and acao == "cargo_alternar":
                await membro.remove_roles(cargo, reason="Botão de painel (alternar)")
                resposta = f"➖ Cargo {cargo.mention} removido."
            else:
                await membro.add_roles(cargo, reason="Botão de painel")
                resposta = confirmacao or f"✅ Você recebeu o cargo {cargo.mention}!"
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Não consigo mexer nesse cargo. Coloque o cargo do bot **acima** dele "
                "e dê a permissão *Gerenciar Cargos*.",
                ephemeral=True,
            )
            return
        except discord.HTTPException:
            await interaction.response.send_message(
                "❌ Não deu para atualizar seu cargo agora. Tente de novo.",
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
        f"**Embed**\n"
        f"⪩⠀Título: {dados.get('titulo') or '—'}\n"
        f"⪩⠀Descrição: {len(dados.get('descricao') or '')} caracteres\n"
        f"⪩⠀Imagem: {'sim' if dados.get('imagem') else 'não'} • "
        f"Thumbnail: {'sim' if dados.get('thumbnail') else 'não'}\n\n"
        f"**Botões ({len(dados['botoes'])}/{MAX_BOTOES_PAINEL})**\n{lista}\n\n"
        f"**Publicado em:** {publicado}"
    )
    if aviso:
        descricao = f"{aviso}\n\n{descricao}"
    return discord.Embed(title=f"Setup Tabelas {slot}", description=descricao[:4096])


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
                "❌ Este painel é de quem usou o comando.", ephemeral=True
            )
            return False
        return True


class ModalEmbedPainel(discord.ui.Modal, title="Editar embed"):
    def __init__(self, ctx: _CtxPainel, dados: dict):
        super().__init__()
        self.ctx = ctx
        self.titulo = discord.ui.TextInput(
            label="Título (opcional)",
            default=(dados.get("titulo") or "")[:256],
            required=False,
            max_length=256,
        )
        self.descricao = discord.ui.TextInput(
            label="Descrição (aceita a decoração/emojis)",
            style=discord.TextStyle.paragraph,
            default=(dados.get("descricao") or "")[:4000],
            required=True,
            max_length=4000,
        )
        self.imagem = discord.ui.TextInput(
            label="Imagem grande (link, opcional)",
            default=(dados.get("imagem") or "")[:400],
            required=False,
            max_length=400,
        )
        self.thumbnail = discord.ui.TextInput(
            label="Thumbnail (link, opcional)",
            default=(dados.get("thumbnail") or "")[:400],
            required=False,
            max_length=400,
        )
        self.rodape = discord.ui.TextInput(
            label="Rodapé (opcional)",
            default=(dados.get("rodape") or "")[:200],
            required=False,
            max_length=200,
        )
        for item in (self.titulo, self.descricao, self.imagem, self.thumbnail, self.rodape):
            self.add_item(item)

    async def on_submit(self, interaction: discord.Interaction):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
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
        super().__init__(title="Editar botão" if existente else "Novo botão")
        self.ctx = ctx
        self.acao = acao
        self.cargo_id = cargo_id
        self.existente = existente
        ex = existente or {}

        self.label = discord.ui.TextInput(
            label="Nome do botão",
            default=(ex.get("label") or "")[:80],
            required=False,
            max_length=80,
        )
        self.emoji = discord.ui.TextInput(
            label="Emoji do botão (opcional)",
            placeholder="Ex.: 🔥 ou <:nome:123456789>",
            default=(ex.get("emoji") or "")[:100],
            required=False,
            max_length=100,
        )
        self.estilo = discord.ui.TextInput(
            label="Cor: vermelho, cinza, azul ou verde",
            default=ex.get("estilo", "vermelho"),
            required=False,
            max_length=10,
        )
        eh_cargo = acao in ("cargo_dar", "cargo_alternar")
        self.texto = discord.ui.TextInput(
            label="Mensagem de confirmação (opcional)" if eh_cargo else "Mensagem que a pessoa vai ver",
            style=discord.TextStyle.paragraph,
            default=(ex.get("texto") or "")[:4000],
            required=not eh_cargo,
            max_length=4000 if acao == "mensagem_embed" else 2000,
        )
        itens = [self.label, self.emoji, self.estilo, self.texto]
        self.titulo_msg = None
        if acao == "mensagem_embed":
            self.titulo_msg = discord.ui.TextInput(
                label="Título da mensagem (opcional)",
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
                "❌ O botão precisa de um nome ou de um emoji.", ephemeral=True
            )
            return
        if emoji:
            parcial = discord.PartialEmoji.from_str(emoji)
            if not parcial.id and len(emoji) > 8:
                await interaction.response.send_message(
                    "❌ Emoji inválido. Use um emoji comum ou um do servidor "
                    "(ex.: `<:nome:123456789>`).",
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
                    f"❌ Limite de {MAX_BOTOES_PAINEL} botões por painel.", ephemeral=True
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
                    title="Escolha o cargo",
                    description="Selecione o cargo que o botão vai entregar.",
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
                "❌ Esse cargo não pode ser entregue por botão (@everyone ou cargo de bot/integração).",
                ephemeral=True,
            )
            return
        if cargo.permissions.administrator:
            await interaction.response.send_message(
                "❌ Por segurança, botões não entregam cargos de administrador.",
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
            await interaction.response.send_message("❌ Canal inválido.", ephemeral=True)
            return
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        if not dados["botoes"]:
            await interaction.response.send_message(
                "❌ Adicione pelo menos um botão antes de publicar.", ephemeral=True
            )
            return
        try:
            msg = await canal.send(
                embed=montar_embed_painel(dados),
                view=montar_view_painel(self.ctx.slot, dados),
            )
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Não tenho permissão para enviar mensagens nesse canal.", ephemeral=True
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
                f"❌ Limite de {MAX_BOTOES_PAINEL} botões por painel.", ephemeral=True
            )
            return
        await interaction.response.edit_message(
            embed=discord.Embed(
                title="Novo botão",
                description="Escolha o que o botão vai fazer quando alguém clicar.",
            ),
            view=EscolherAcaoView(self.ctx),
        )

    @discord.ui.button(label="Editar botão", emoji="🛠️", style=discord.ButtonStyle.secondary, row=0)
    async def editar_botao(self, interaction: discord.Interaction, button: discord.ui.Button):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        if not dados["botoes"]:
            await interaction.response.send_message("❌ Ainda não há botões.", ephemeral=True)
            return
        await interaction.response.edit_message(
            embed=discord.Embed(title="Editar botão", description="Escolha qual botão editar."),
            view=SelecionarBotaoView(self.ctx, dados, "editar"),
        )

    @discord.ui.button(label="Remover botão", emoji="🗑️", style=discord.ButtonStyle.secondary, row=0)
    async def remover(self, interaction: discord.Interaction, button: discord.ui.Button):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        if not dados["botoes"]:
            await interaction.response.send_message("❌ Ainda não há botões.", ephemeral=True)
            return
        await interaction.response.edit_message(
            embed=discord.Embed(title="Remover botão", description="Escolha qual botão remover."),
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
                title="Publicar painel",
                description="Escolha o canal onde o painel vai ser enviado.",
            ),
            view=PublicarCanalView(self.ctx),
        )

    @discord.ui.button(label="Atualizar publicada", emoji="🔄", style=discord.ButtonStyle.primary, row=1)
    async def atualizar(self, interaction: discord.Interaction, button: discord.ui.Button):
        dados = await carregar_painel(self.ctx.guild_id, self.ctx.slot)
        canal = interaction.guild.get_channel(dados.get("canal_id") or 0) if interaction.guild else None
        if not canal or not dados.get("mensagem_id"):
            await interaction.response.send_message(
                "❌ Este painel ainda não foi publicado. Use **Publicar**.", ephemeral=True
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
                "❌ A mensagem publicada foi apagada. Use **Publicar** de novo.",
                ephemeral=True,
            )
            return
        except discord.Forbidden:
            await interaction.response.send_message(
                "❌ Não tenho permissão para editar a mensagem.", ephemeral=True
            )
            return
        await _voltar_painel(interaction, self.ctx, "🔄 Mensagem do canal atualizada.")


async def _abrir_setup_painel(interaction: discord.Interaction, slot: int):
    if not interaction.guild:
        await interaction.response.send_message(
            "❌ Use este comando dentro do servidor.", ephemeral=True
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
# 🖼️ IMAGENS / BANNERS (/definir_imagem, /remover_imagem)
# ==============================================================================
IMAGENS_CONFIG: dict[str, tuple[str, str]] = {
    "painel_ticket": ("IMAGEM_BANNER_PAINEL", "Painel de ticket / tabela de valores"),
    "suporte": ("IMAGEM_BANNER_SUPORTE", "Painel de suporte"),
    "parceria": ("IMAGEM_BANNER_PARCERIA", "Parcerias"),
    "login": ("IMAGEM_BANNER_LOGIN", "Ficha de login"),
    "regras_farm": ("IMAGEM_BANNER_REGRAS", "/farm (regras do farm)"),
    "metodos": ("IMAGEM_BANNER_PADRAO", "/diferenca (manual x script)"),
    "pagamento": ("IMAGEM_BANNER_PAGAMENTO", "Pagamento confirmado (Pix)"),
    "exploracao": ("IMAGEM_BANNER_EXPLORACAO", "/exploracao"),
    "feedback": ("IMAGEM_BANNER_FEEDBACK", "Pedido finalizado / entrega"),
    "feedback_galeria": ("IMAGEM_BANNER_FEEDBACK_GALERIA", "Feedbacks (galeria e 5 estrelas)"),
    "pedido_script": ("IMAGEM_BANNER_PEDIDO_SCRIPT", "Pedido script"),
    "pedido_manual": ("IMAGEM_BANNER_PEDIDO_MANUAL", "Pedido manual"),
    "termos": ("IMAGEM_BANNER_TERMOS_FARM", "Termos"),
    "regras_servidor": ("IMAGEM_BANNER_REGRAS_SERVIDOR", "Regras do servidor"),
    "cupons": ("IMAGEM_BANNER_CUPONS", "Cupons"),
}

_OPCOES_IMAGEM = [
    app_commands.Choice(name=rotulo, value=chave)
    for chave, (_, rotulo) in IMAGENS_CONFIG.items()
]


@bot.tree.command(
    name="definir_imagem",
    description="Define o banner/imagem de uma mensagem do bot (use um link permanente)",
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(
    onde="Em qual mensagem a imagem aparece",
    link="Link direto da imagem (https://...png/.jpg/.gif)",
)
@app_commands.choices(onde=_OPCOES_IMAGEM)
async def cmd_definir_imagem(
    interaction: discord.Interaction, onde: app_commands.Choice[str], link: str
):
    link = link.strip()
    if not link.startswith(("http://", "https://")) or len(link) > 1500:
        await interaction.response.send_message(
            "❌ Envie um link direto que comece com `https://`.", ephemeral=True
        )
        return
    await _definir_config(f"img_{onde.value}", link)
    embed = discord.Embed(description=f"✅ Imagem de **{onde.name}** definida.")
    embed.set_image(url=link)
    await interaction.response.send_message(
        embed=embed, ephemeral=True
    )


@bot.tree.command(
    name="remover_imagem", description="Remove o banner/imagem de uma mensagem do bot"
)
@app_commands.default_permissions(administrator=True)
@app_commands.describe(onde="De qual mensagem remover a imagem")
@app_commands.choices(onde=_OPCOES_IMAGEM)
async def cmd_remover_imagem(
    interaction: discord.Interaction, onde: app_commands.Choice[str]
):
    await _definir_config(f"img_{onde.value}", "")
    await interaction.response.send_message(
        f"🗑️ Imagem de **{onde.name}** removida.", ephemeral=True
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
