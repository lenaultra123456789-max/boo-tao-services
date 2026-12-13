"""
transcript_html.py — gera o transcript de ticket em HTML (visual de Discord, tema vermelho e preto).

Uso no bot:
    from transcript_html import gerar_transcript_html
    conteudo_bytes = await gerar_transcript_html(canal, interaction.user)

Coloque o arquivo `transcript_banner.jpg` (opcional) na mesma pasta do bot
para aparecer a arte no topo do transcript.
"""
from __future__ import annotations

import asyncio
import base64
import html
import re
import io
import warnings
import zipfile
from datetime import timezone, timedelta
from pathlib import Path

# ----------------------------------------------------------------------------
# CONFIG
# ----------------------------------------------------------------------------
NOME_LOJA = "Boo Tao Services"
FUSO = timezone(timedelta(hours=-3))  # horário de Brasília
BANNER_PATH = Path(__file__).with_name("transcript_banner.jpg")

ORCAMENTO_IMAGENS = 5_500_000  # bytes de imagens embutidas no HTML (sobra p/ o limite de 10MB)
MAX_IMAGEM = 3_500_000  # imagens maiores que isso ficam só como link
MAX_IMAGENS = 150
LIMITE_HTML = 9_500_000  # se passar disso, refaz sem embutir imagens
COR_EMBED_PADRAO = 0xE62E2E

MESES = [
    "janeiro", "fevereiro", "março", "abril", "maio", "junho",
    "julho", "agosto", "setembro", "outubro", "novembro", "dezembro",
]

CSS = """
:root{
  --bg:#0a0000; --painel:#140606; --painel2:#1e0a0a; --borda:#3d1010;
  --roxo:#d41f1f; --magenta:#ff3b3b; --rosa:#ff6b6b; --lilas:#e8a8a8;
  --texto:#f5eaea; --mudo:#a88a8a; --link:#ff7a7a;
}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--texto);
  font-family:"gg sans","Segoe UI",Roboto,"Helvetica Neue",Arial,sans-serif;font-size:15px;line-height:1.4;
  background-image:radial-gradient(900px 500px at 85% -10%,rgba(230,46,46,.20),transparent 60%),
                   radial-gradient(700px 500px at -10% 30%,rgba(160,0,0,.20),transparent 60%);
  background-attachment:fixed}
a{color:var(--link);text-decoration:none}a:hover{text-decoration:underline}
.pagina{max-width:1000px;margin:0 auto;padding:14px}

/* topo */
.topo{overflow:hidden;border-radius:18px;border:1px solid var(--borda);
  background:linear-gradient(120deg,#120000 0%,#5c0a0a 55%,#e62e2e 120%)}
.topo .faixa{display:block;width:100%;height:auto}
.topo .info{padding:22px 24px 24px}
.loja{display:inline-block;font-size:12px;font-weight:700;letter-spacing:.12em;text-transform:uppercase;
  background:rgba(0,0,0,.35);border:1px solid rgba(255,255,255,.25);padding:3px 10px;border-radius:999px}
.topo h1{margin:10px 0 4px;font-size:28px;line-height:1.15;word-break:break-word;text-shadow:0 2px 12px rgba(0,0,0,.45)}
.topo .sub{color:#ffd6d6;font-size:14px}
.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:16px}
.chip{background:rgba(10,0,0,.62);border:1px solid rgba(255,255,255,.18);border-radius:12px;padding:6px 12px;font-size:13px;backdrop-filter:blur(4px)}
.chip b{display:block;font-size:11px;font-weight:600;color:var(--lilas);text-transform:uppercase;letter-spacing:.06em}
.parts{display:flex;flex-wrap:wrap;gap:8px;margin:14px 2px 6px}
.part{display:flex;align-items:center;gap:7px;background:var(--painel);border:1px solid var(--borda);border-radius:999px;padding:4px 12px 4px 4px;font-size:13px}
.part img{width:24px;height:24px;border-radius:50%}

/* conversa */
.chat{margin-top:12px;background:var(--painel);border:1px solid var(--borda);border-radius:18px;padding:10px 0 14px;overflow:hidden}
.dia{display:flex;align-items:center;gap:12px;margin:18px 16px 8px;color:var(--lilas);font-size:12px;font-weight:700}
.dia:before,.dia:after{content:"";flex:1;height:1px;background:linear-gradient(90deg,transparent,var(--roxo),transparent)}
.msg{display:flex;gap:14px;padding:2px 16px 2px 16px;position:relative}
.msg:hover{background:rgba(230,46,46,.09)}
.msg.nova{margin-top:14px}
.gutter{width:42px;flex:none;padding-top:2px}
.gutter img.av{width:42px;height:42px;border-radius:50%;display:block;background:var(--painel2)}
.gutter .h{display:none;font-size:10px;color:var(--mudo);text-align:right;padding-top:4px}
.msg.cont:hover .gutter .h{display:block}
.corpo{min-width:0;flex:1}
.cab{display:flex;align-items:baseline;flex-wrap:wrap;gap:6px;line-height:1.25}
.nome{font-weight:600;font-size:15.5px}
.tag{font-size:10px;font-weight:700;background:linear-gradient(90deg,var(--roxo),var(--magenta));color:#fff;border-radius:5px;padding:1px 5px;position:relative;top:-1px}
.hora{font-size:12px;color:var(--mudo)}
.txt{word-wrap:break-word;overflow-wrap:anywhere}
.txt.jumbo .emoji{width:48px;height:48px}
.emoji{width:22px;height:22px;vertical-align:-5px;object-fit:contain}
.men{background:rgba(230,46,46,.28);color:#ffd6d6;border-radius:4px;padding:0 3px;font-weight:500}
.cit{border-left:4px solid var(--roxo);padding:0 0 0 10px;margin:2px 0;color:#f0d6d6}
.h1{font-size:22px;font-weight:800;margin:6px 0 2px}.h2{font-size:19px;font-weight:800;margin:6px 0 2px}.h3{font-size:16.5px;font-weight:800;margin:4px 0 2px}
.sub-t{font-size:12px;color:var(--mudo)}
.li:before{content:"•";margin-right:8px;color:var(--rosa)}
code{background:#0d0303;border:1px solid var(--borda);border-radius:4px;padding:1px 5px;font-family:Consolas,"Courier New",monospace;font-size:13.5px}
pre.bloco{background:#0d0303;border:1px solid var(--borda);border-radius:8px;padding:10px 12px;margin:4px 0;overflow-x:auto;max-width:100%}
pre.bloco code{background:none;border:0;padding:0}
.spoiler{background:#4a1212;color:transparent;border-radius:4px;cursor:pointer;padding:0 2px;user-select:none}
.spoiler.on{background:rgba(255,255,255,.1);color:inherit;user-select:auto}
.editada{font-size:11px;color:var(--mudo)}

/* resposta */
.resp{display:flex;align-items:center;gap:6px;font-size:13px;color:var(--mudo);margin:0 0 3px;position:relative;max-width:100%;white-space:nowrap;min-width:0}
.resp:before{content:"";flex:none;width:28px;height:10px;margin:8px 0 0 -2px;align-self:flex-start;border-left:2px solid #8a2a2a;border-top:2px solid #8a2a2a;border-top-left-radius:7px}
.resp img{width:16px;height:16px;border-radius:50%}
.resp .rn{font-weight:600;flex:none}.resp .rt{overflow:hidden;text-overflow:ellipsis;color:#c9a3a3;min-width:0}
.sist{display:flex;align-items:center;gap:10px;padding:4px 16px;color:var(--lilas);font-size:14px}
.sist .ic{width:42px;text-align:right;flex:none;color:var(--rosa)}
.inter{font-size:13px;color:var(--mudo);margin-bottom:2px}
.inter b{color:var(--lilas)}

/* midia */
.midia img,.midia video{max-width:min(100%,460px);max-height:420px;border-radius:10px;display:block;margin:4px 0;cursor:zoom-in;background:var(--painel2)}
.midia video{cursor:default}
.midia audio{margin:4px 0;max-width:100%}
.figurinha img{width:160px;height:160px;object-fit:contain;display:block;margin:4px 0}
.figurinha .fn{font-size:12px;color:var(--mudo)}
.arq{display:flex;align-items:center;gap:12px;background:var(--painel2);border:1px solid var(--borda);border-radius:10px;padding:10px 14px;max-width:420px;margin:4px 0}
.arq .ico{font-size:26px}.arq .nm{font-weight:600;word-break:break-all}.arq .tm{font-size:12px;color:var(--mudo)}

/* embed */
.embed{display:flow-root;max-width:520px;margin:4px 0;background:#1a0808;border:1px solid var(--borda);border-left:4px solid var(--roxo);border-radius:8px;padding:10px 14px 12px}
.embed .ea{display:flex;align-items:center;gap:8px;font-size:13.5px;font-weight:600;margin-bottom:6px}
.embed .ea img{width:24px;height:24px;border-radius:50%}
.embed .et{font-size:16px;font-weight:700;margin-bottom:4px;word-break:break-word}
.embed .ed{font-size:14px;color:#f3dede}
.embed .ef{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px 14px;margin-top:8px}
.embed .ef .full{grid-column:1/-1}
.embed .fn{font-weight:700;font-size:13px;color:#fff;margin-bottom:1px}
.embed .fv{font-size:13.5px;color:#f3dede}
.embed .ei img.big{max-width:100%;max-height:360px;border-radius:8px;margin-top:10px;cursor:zoom-in;display:block}
.embed .th{float:right;margin:0 0 8px 12px}
.embed .th img{width:80px;height:80px;border-radius:8px;object-fit:cover;cursor:zoom-in}
.embed .ft{display:flex;align-items:center;gap:6px;font-size:12px;color:var(--mudo);margin-top:10px}
.embed .ft img{width:18px;height:18px;border-radius:50%}

/* botoes e reacoes */
.botoes{display:flex;flex-wrap:wrap;gap:6px;margin:6px 0 2px}
.btn{background:linear-gradient(90deg,var(--roxo),var(--magenta));color:#fff;font-weight:600;font-size:13.5px;border-radius:8px;padding:6px 14px;opacity:.95}
.btn.sec{background:#3d1010;border:1px solid #5c1f1f}
.btn.off{opacity:.45}
.sel{background:#0d0303;border:1px solid var(--borda);border-radius:8px;padding:7px 12px;font-size:13.5px;color:var(--mudo);min-width:220px}
.reacoes{display:flex;flex-wrap:wrap;gap:6px;margin-top:5px}
.reacao{display:flex;align-items:center;gap:6px;background:rgba(230,46,46,.22);border:1px solid #962a2a;border-radius:8px;padding:2px 8px;font-size:14px}
.reacao img{width:18px;height:18px}.reacao span{color:var(--lilas);font-weight:600;font-size:13px}

.rodape{text-align:center;color:var(--mudo);font-size:12px;padding:18px 8px 26px}
.rodape b{color:var(--lilas)}
#zoom{position:fixed;inset:0;background:rgba(10,0,0,.88);display:none;align-items:center;justify-content:center;z-index:9;cursor:zoom-out;padding:12px}
#zoom img{max-width:100%;max-height:100%;border-radius:10px}
@media (max-width:600px){
  .topo .info{padding:16px 16px 18px}.topo h1{font-size:23px}
  .msg{padding:2px 10px;gap:10px}.gutter{width:36px}.gutter img.av{width:36px;height:36px}
  .embed .ef{grid-template-columns:repeat(2,minmax(0,1fr))}
}
"""

JS = """
document.addEventListener('click',function(e){
  var s=e.target.closest('.spoiler'); if(s){s.classList.toggle('on');return;}
  var i=e.target.closest('.midia img, .embed img.big, .embed .th img');
  if(i){var z=document.getElementById('zoom');z.querySelector('img').src=i.src;z.style.display='flex';return;}
  if(e.target.closest('#zoom')){document.getElementById('zoom').style.display='none';}
});
"""


# ----------------------------------------------------------------------------
# UTILIDADES
# ----------------------------------------------------------------------------
def _e(s) -> str:
    return html.escape(str(s) if s is not None else "", quote=True)


def _local(dt):
    if dt is None:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(FUSO)


def _fmt_dh(dt) -> str:
    d = _local(dt)
    return d.strftime("%d/%m/%Y %H:%M") if d else ""


def _fmt_dia(dt) -> str:
    d = _local(dt)
    return f"{d.day} de {MESES[d.month - 1]} de {d.year}" if d else ""


def _tam(n) -> str:
    n = float(n or 0)
    for un in ("B", "KB", "MB", "GB"):
        if n < 1024 or un == "GB":
            return f"{n:.0f} {un}" if un == "B" else f"{n:.2f} {un}"
        n /= 1024
    return ""


def _cor_hex(v) -> str:
    return f"#{int(v):06x}"


class Ctx:
    """Dados compartilhados durante a renderização."""

    def __init__(self, guild, nomes, cache_img, cache_av):
        self.guild = guild
        self.nomes = nomes  # id -> nome (menções)
        self.img = cache_img  # url -> data URI
        self.av = cache_av  # url -> data URI

    def src(self, url):
        return self.img.get(url, url)

    def avatar(self, user) -> str:
        url = _url_avatar(user)
        return self.av.get(url, url)


def _url_avatar(user) -> str:
    try:
        return user.display_avatar.replace(size=64, format="png").url
    except Exception:
        try:
            return str(user.display_avatar.url)
        except Exception:
            return ""


# ----------------------------------------------------------------------------
# MARKDOWN DO DISCORD -> HTML
# ----------------------------------------------------------------------------
_FMT_TS = {"t": "%H:%M", "T": "%H:%M:%S", "d": "%d/%m/%Y", "D": "%d/%m/%Y", "f": "%d/%m/%Y %H:%M",
           "F": "%d/%m/%Y %H:%M", "R": "%d/%m/%Y %H:%M"}


def _emoji_img(nome, eid, animado) -> str:
    ext = "gif" if animado else "png"
    return (f'<img class="emoji" alt=":{_e(nome)}:" title=":{_e(nome)}:" '
            f'src="https://cdn.discordapp.com/emojis/{eid}.{ext}?size=64">')


def _md(texto: str, ctx: Ctx) -> str:
    if not texto:
        return ""
    guard: list[str] = []

    def g(h: str) -> str:
        guard.append(h)
        return f"\x00{len(guard) - 1}\x00"

    # blocos e código inline
    texto = re.sub(r"```(?:[\w+-]+\n)?(.*?)```",
                   lambda m: g(f'<pre class="bloco"><code>{_e(m.group(1).strip(chr(10)))}</code></pre>'),
                   texto, flags=re.S)
    texto = re.sub(r"`([^`\n]+)`", lambda m: g(f"<code>{_e(m.group(1))}</code>"), texto)

    # menções / emojis / timestamps / comandos
    def m_user(m):
        return g(f'<span class="men">@{_e(ctx.nomes.get(int(m.group(1)), "usuário"))}</span>')

    def m_role(m):
        r = ctx.guild.get_role(int(m.group(1))) if ctx.guild else None
        nome = r.name if r else "cargo"
        cor = f' style="color:{_cor_hex(r.color.value)}"' if r and r.color.value else ""
        return g(f'<span class="men"{cor}>@{_e(nome)}</span>')

    def m_chan(m):
        c = ctx.guild.get_channel(int(m.group(1))) if ctx.guild else None
        return g(f'<span class="men">#{_e(c.name if c else "canal")}</span>')

    def m_ts(m):
        from datetime import datetime
        d = datetime.fromtimestamp(int(m.group(1)), tz=timezone.utc)
        fmt = _FMT_TS.get(m.group(2) or "f", "%d/%m/%Y %H:%M")
        return g(f'<span class="men">{_local(d).strftime(fmt)}</span>')

    texto = re.sub(r"<@!?(\d+)>", m_user, texto)
    texto = re.sub(r"<@&(\d+)>", m_role, texto)
    texto = re.sub(r"<#(\d+)>", m_chan, texto)
    texto = re.sub(r"<(a?):(\w+):(\d+)>", lambda m: g(_emoji_img(m.group(2), m.group(3), bool(m.group(1)))), texto)
    texto = re.sub(r"<t:(\d+)(?::([a-zA-Z]))?>", m_ts, texto)
    texto = re.sub(r"</([\w -]+):\d+>", lambda m: g(f'<span class="men">/{_e(m.group(1))}</span>'), texto)

    # links
    texto = re.sub(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)",
                   lambda m: g(f'<a href="{_e(m.group(2))}" target="_blank" rel="noopener">{_e(m.group(1))}</a>'), texto)
    texto = re.sub(r"<(https?://[^>\s]+)>",
                   lambda m: g(f'<a href="{_e(m.group(1))}" target="_blank" rel="noopener">{_e(m.group(1))}</a>'), texto)

    def m_url(m):
        url = m.group(0)
        resto = ""
        while url and url[-1] in ".,;:!?)":
            resto = url[-1] + resto
            url = url[:-1]
        return g(f'<a href="{_e(url)}" target="_blank" rel="noopener">{_e(url)}</a>') + resto

    texto = re.sub(r"https?://[^\s<>]+", m_url, texto)

    # escapa o resto e aplica formatação
    t = html.escape(texto, quote=False)
    t = t.replace("@everyone", '<span class="men">@everyone</span>').replace("@here", '<span class="men">@here</span>')
    t = re.sub(r"\*\*\*(.+?)\*\*\*", r"<b><i>\1</i></b>", t, flags=re.S)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t, flags=re.S)
    t = re.sub(r"__(.+?)__", r"<u>\1</u>", t, flags=re.S)
    t = re.sub(r"\*(?!\s)(.+?)(?<!\s)\*", r"<i>\1</i>", t, flags=re.S)
    t = re.sub(r"(?<![\w])_(?!\s)(.+?)(?<!\s)_(?![\w])", r"<i>\1</i>", t, flags=re.S)
    t = re.sub(r"~~(.+?)~~", r"<s>\1</s>", t, flags=re.S)
    t = re.sub(r"\|\|(.+?)\|\|", r'<span class="spoiler">\1</span>', t, flags=re.S)

    # linhas: citação, títulos, subtexto, listas
    itens: list[tuple[bool, str]] = []
    for ln in t.split("\n"):
        if (m := re.match(r"^&gt; ?(.*)$", ln)):
            itens.append((True, f'<div class="cit">{m.group(1)}</div>'))
        elif (m := re.match(r"^(#{1,3}) (.+)$", ln)):
            itens.append((True, f'<div class="h{len(m.group(1))}">{m.group(2)}</div>'))
        elif (m := re.match(r"^-# (.+)$", ln)):
            itens.append((True, f'<div class="sub-t">{m.group(1)}</div>'))
        elif (m := re.match(r"^\s*[-*] (.+)$", ln)):
            itens.append((True, f'<div class="li">{m.group(1)}</div>'))
        else:
            itens.append((False, ln))
    saida = []
    for i, (bloco, h) in enumerate(itens):
        saida.append(h)
        if not bloco and i + 1 < len(itens) and not itens[i + 1][0]:
            saida.append("<br>")
    t = "".join(saida)

    return re.sub(r"\x00(\d+)\x00", lambda m: guard[int(m.group(1))], t)


# ----------------------------------------------------------------------------
# RENDER DE PARTES DA MENSAGEM
# ----------------------------------------------------------------------------
def _cor_autor(autor) -> str:
    try:
        v = autor.color.value
        if v:
            return _cor_hex(v)
    except Exception:
        pass
    return "#f5eaea"


def _anexos(msg, ctx: Ctx) -> str:
    out = []
    for a in getattr(msg, "attachments", []) or []:
        tipo = (a.content_type or "").lower()
        nome = a.filename.lower()
        if tipo.startswith("image/") or nome.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
            out.append(f'<div class="midia"><img src="{_e(ctx.src(a.url))}" alt="{_e(a.filename)}" loading="lazy"></div>')
        elif tipo.startswith("video/") or nome.endswith((".mp4", ".mov", ".webm")):
            out.append(f'<div class="midia"><video controls preload="none" src="{_e(a.url)}"></video></div>')
        elif tipo.startswith("audio/") or nome.endswith((".mp3", ".ogg", ".wav", ".m4a")):
            out.append(f'<div class="midia"><audio controls preload="none" src="{_e(a.url)}"></audio></div>')
        else:
            out.append(f'<div class="arq"><div class="ico">📄</div><div><a class="nm" href="{_e(a.url)}" '
                       f'target="_blank" rel="noopener">{_e(a.filename)}</a><div class="tm">{_tam(a.size)}</div></div></div>')
    return "".join(out)


def _figurinhas(msg, ctx: Ctx) -> str:
    out = []
    for s in getattr(msg, "stickers", []) or []:
        fmt = str(getattr(getattr(s, "format", None), "name", "")).lower()
        if fmt == "lottie":
            out.append(f'<div class="figurinha"><div class="fn">🏷️ Figurinha: {_e(s.name)}</div></div>')
        else:
            out.append(f'<div class="figurinha"><img src="{_e(ctx.src(s.url))}" alt="{_e(s.name)}" title="{_e(s.name)}" loading="lazy"></div>')
    return "".join(out)


def _url_embed_img(obj):
    if not obj:
        return None
    return getattr(obj, "proxy_url", None) or getattr(obj, "url", None)


def _embed(e, ctx: Ctx) -> str:
    tipo = getattr(e, "type", "rich")
    thumb = _url_embed_img(e.thumbnail)
    img = _url_embed_img(e.image)

    # link de imagem / gif (preview automático)
    if tipo in ("image", "gifv") and (thumb or img) and not e.title and not e.description:
        u = img or thumb
        return f'<div class="midia"><img src="{_e(ctx.src(u))}" loading="lazy"></div>'

    cor = _cor_hex(e.color.value) if e.color and e.color.value is not None else _cor_hex(COR_EMBED_PADRAO)
    p = [f'<div class="embed" style="border-left-color:{cor}">']
    if e.author and e.author.name:
        ic = f'<img src="{_e(e.author.icon_url)}" alt="">' if e.author.icon_url else ""
        nome = _e(e.author.name)
        nome = f'<a href="{_e(e.author.url)}" target="_blank" rel="noopener">{nome}</a>' if e.author.url else nome
        p.append(f'<div class="ea">{ic}<span>{nome}</span></div>')
    if thumb:
        p.append(f'<div class="th"><img src="{_e(ctx.src(thumb))}" alt="" loading="lazy"></div>')
    if e.title:
        t = _md(e.title, ctx)
        t = f'<a href="{_e(e.url)}" target="_blank" rel="noopener">{t}</a>' if e.url else t
        p.append(f'<div class="et">{t}</div>')
    if e.description:
        p.append(f'<div class="ed">{_md(e.description, ctx)}</div>')
    if e.fields:
        p.append('<div class="ef">')
        for f in e.fields:
            cls = "" if f.inline else ' class="full"'
            p.append(f'<div{cls}><div class="fn">{_md(f.name, ctx)}</div><div class="fv">{_md(f.value, ctx)}</div></div>')
        p.append("</div>")
    if img:
        p.append(f'<div class="ei"><img class="big" src="{_e(ctx.src(img))}" alt="" loading="lazy"></div>')
    rodape = []
    if e.footer and e.footer.text:
        ic = f'<img src="{_e(e.footer.icon_url)}" alt="">' if e.footer.icon_url else ""
        rodape.append(f"{ic}<span>{_e(e.footer.text)}</span>")
    if e.timestamp:
        rodape.append(f"<span>{_fmt_dh(e.timestamp)}</span>")
    if rodape:
        p.append(f'<div class="ft">{" • ".join(rodape)}</div>')
    p.append("</div>")
    return "".join(p)


def _componentes(msg) -> str:
    out = []
    try:
        linhas = list(getattr(msg, "components", []) or [])
    except Exception:
        return ""
    for row in linhas:
        filhos = getattr(row, "children", None) or []
        bts, sels = [], []
        for c in filhos:
            tn = str(getattr(getattr(c, "type", None), "name", "")).lower()
            if tn == "button":
                emoji = f"{c.emoji} " if getattr(c, "emoji", None) and not getattr(c.emoji, "id", None) else ""
                label = _e(getattr(c, "label", "") or "")
                estilo = str(getattr(getattr(c, "style", None), "name", "")).lower()
                cls = "btn" + (" sec" if estilo in ("secondary", "link") else "") + (" off" if getattr(c, "disabled", False) else "")
                if getattr(c, "url", None):
                    bts.append(f'<a class="{cls}" href="{_e(c.url)}" target="_blank" rel="noopener">{emoji}{label} ↗</a>')
                else:
                    bts.append(f'<span class="{cls}">{emoji}{label}</span>')
            elif "select" in tn:
                sels.append(f'<div class="sel">{_e(getattr(c, "placeholder", None) or "Selecione uma opção")} ▾</div>')
        if bts:
            out.append(f'<div class="botoes">{"".join(bts)}</div>')
        for s in sels:
            out.append(f'<div class="botoes">{s}</div>')
    return "".join(out)


def _reacoes(msg) -> str:
    out = []
    for r in getattr(msg, "reactions", []) or []:
        em = r.emoji
        if getattr(em, "id", None):
            ic = _emoji_img(getattr(em, "name", "emoji"), em.id, getattr(em, "animated", False))
        else:
            ic = _e(str(em))
        out.append(f'<div class="reacao">{ic}<span>{r.count}</span></div>')
    return f'<div class="reacoes">{"".join(out)}</div>' if out else ""


def _resposta(msg, ctx: Ctx) -> str:
    ref = getattr(msg, "reference", None)
    if not ref:
        return ""
    r = getattr(ref, "resolved", None)
    if r is None or not hasattr(r, "author"):
        return '<div class="resp"><span class="rt">Mensagem original indisponível</span></div>'
    cont = (r.content or "").replace("\n", " ")
    cont = re.sub(r"<@!?(\d+)>", lambda m: "@" + ctx.nomes.get(int(m.group(1)), "usuário"), cont)
    cont = re.sub(r"<a?:(\w+):\d+>", r":\1:", cont)
    if len(cont) > 90:
        cont = cont[:90] + "…"
    if not cont:
        cont = "Clique para ver o anexo 🖼️" if getattr(r, "attachments", None) else ("Clique para ver o embed" if getattr(r, "embeds", None) else "…")
    return (f'<div class="resp"><img src="{_e(ctx.avatar(r.author))}" alt="">'
            f'<span class="rn" style="color:{_cor_autor(r.author)}">{_e(r.author.display_name)}</span>'
            f'<span class="rt">{_e(cont)}</span></div>')


def _interacao(msg) -> str:
    """Linha 'fulano usou /comando' acima de respostas de slash commands (sem avisos de deprecated)."""
    try:
        it = getattr(msg, "_interaction", None)  # evita o aviso do atributo antigo `interaction`
        meta = getattr(msg, "interaction_metadata", None)
        nome = getattr(it, "name", None)
        quem = getattr(it, "user", None) or getattr(meta, "user", None)
        if not nome and quem is None:
            return ""
        quem_nome = _e(getattr(quem, "display_name", "alguém"))
        acao = f"<b>/{_e(nome)}</b>" if nome else "um comando"
        return f'<div class="inter">↪ <b>{quem_nome}</b> usou {acao}</div>'
    except Exception:
        return ""


_SIS_PT = {
    "pins_add": "{n} fixou uma mensagem neste canal.",
    "new_member": "{n} entrou no servidor.",
    "channel_name_change": "{n} alterou o nome do canal.",
    "channel_icon_change": "{n} alterou o ícone do canal.",
    "thread_created": "{n} criou uma thread.",
    "recipient_add": "{n} adicionou alguém à conversa.",
    "recipient_remove": "{n} removeu alguém da conversa.",
}
_TIPOS_NORMAIS = {"default", "reply", "chat_input_command", "context_menu_command"}


def _tipo_nome(msg) -> str:
    return str(getattr(getattr(msg, "type", None), "name", "default"))


def _mensagem_sistema(msg) -> str:
    tn = _tipo_nome(msg)
    n = f"<b>{_e(msg.author.display_name)}</b>"
    if tn in _SIS_PT:
        txt = _SIS_PT[tn].format(n=n)
    else:
        txt = _e(getattr(msg, "system_content", "") or f"Mensagem do sistema ({tn})")
    return f'<div class="sist" id="m{msg.id}"><div class="ic">➜</div><div>{txt} <span class="hora">{_fmt_dh(msg.created_at)}</span></div></div>'


def _so_emojis(texto: str) -> bool:
    return bool(texto) and bool(re.fullmatch(r"(?:\s*<a?:\w+:\d+>\s*){1,27}", texto))


# ----------------------------------------------------------------------------
# DOWNLOAD DE MÍDIAS (para o transcript continuar bonito depois que o canal for deletado)
# ----------------------------------------------------------------------------
def _eh_img_anexo(a) -> bool:
    tipo = (a.content_type or "").lower()
    return tipo.startswith("image/") or a.filename.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp"))


def _urls_imagens(msgs) -> list[str]:
    urls: list[str] = []
    for m in msgs:
        for a in getattr(m, "attachments", []) or []:
            if _eh_img_anexo(a) and a.size <= MAX_IMAGEM:
                urls.append(a.url)
        for s in getattr(m, "stickers", []) or []:
            if str(getattr(getattr(s, "format", None), "name", "")).lower() != "lottie":
                urls.append(s.url)
        for e in getattr(m, "embeds", []) or []:
            for o in (e.image, e.thumbnail):
                u = _url_embed_img(o)
                if u:
                    urls.append(u)
    return list(dict.fromkeys(urls))[:MAX_IMAGENS]


async def _baixar(sessao, sem, url, limite):
    import aiohttp
    async with sem:
        try:
            async with sessao.get(url, timeout=aiohttp.ClientTimeout(total=20)) as r:
                if r.status != 200 or (r.content_length and r.content_length > limite):
                    return None
                dados = await r.read()
                if len(dados) > limite:
                    return None
                tipo = (r.headers.get("Content-Type") or "image/png").split(";")[0]
                if not tipo.startswith("image/"):
                    return None
                return f"data:{tipo};base64,{base64.b64encode(dados).decode()}", len(dados)
        except Exception:
            return None


async def _baixar_lote(sessao, urls, limite_cada, orcamento) -> dict[str, str]:
    if not urls or orcamento <= 0:
        return {}
    sem = asyncio.Semaphore(6)
    res = await asyncio.gather(*[_baixar(sessao, sem, u, limite_cada) for u in urls])
    cache, usado = {}, 0
    for u, r in zip(urls, res):
        if r and usado + r[1] <= orcamento:
            cache[u] = r[0]
            usado += r[1]
    return cache


# ----------------------------------------------------------------------------
# MONTAGEM DO HTML
# ----------------------------------------------------------------------------
def _montar(canal, fechado_por, msgs, ctx: Ctx) -> str:
    guild = getattr(canal, "guild", None)
    nome_servidor = guild.name if guild else NOME_LOJA

    # participantes
    vistos: dict[int, object] = {}
    for m in msgs:
        vistos.setdefault(m.author.id, m.author)
    humanos = [a for a in vistos.values() if not getattr(a, "bot", False)]

    primeira = msgs[0].created_at if msgs else None
    ultima = msgs[-1].created_at if msgs else None

    banner = ""
    if BANNER_PATH.exists():
        b64 = base64.b64encode(BANNER_PATH.read_bytes()).decode()
        banner = f'<img class="faixa" alt="{_e(NOME_LOJA)}" src="data:image/jpeg;base64,{b64}">'

    chips = [
        ("Mensagens", str(len(msgs))),
        ("Participantes", str(len(vistos))),
        ("Aberto em", _fmt_dh(primeira) or "—"),
        ("Fechado em", _fmt_dh(ultima) or "—"),
        ("Fechado por", _e(getattr(fechado_por, "display_name", str(fechado_por)))),
    ]
    chips_html = "".join(f'<div class="chip"><b>{k}</b>{v}</div>' for k, v in chips)
    parts_html = "".join(
        f'<div class="part"><img src="{_e(ctx.avatar(a))}" alt=""><span style="color:{_cor_autor(a)}">{_e(a.display_name)}</span></div>'
        for a in humanos
    )

    corpo: list[str] = []
    dia_atual = None
    ant = None  # mensagem anterior (para agrupar)
    for m in msgs:
        dia = _local(m.created_at).date()
        if dia != dia_atual:
            corpo.append(f'<div class="dia">{_fmt_dia(m.created_at)}</div>')
            dia_atual, ant = dia, None

        tn = _tipo_nome(m)
        if tn not in _TIPOS_NORMAIS:
            corpo.append(_mensagem_sistema(m))
            ant = None
            continue

        tem_resp = bool(getattr(m, "reference", None)) and tn == "reply"
        tem_inter = tn in ("chat_input_command", "context_menu_command")
        agrupar = (
            ant is not None and ant.author.id == m.author.id and not tem_resp and not tem_inter
            and (m.created_at - ant.created_at).total_seconds() < 420
        )
        ant = m

        txt = ""
        if m.content:
            jumbo = " jumbo" if _so_emojis(m.content) else ""
            editada = ' <span class="editada">(editada)</span>' if getattr(m, "edited_at", None) else ""
            txt = f'<div class="txt{jumbo}">{_md(m.content, ctx)}{editada}</div>'

        extras = (
            _anexos(m, ctx) + _figurinhas(m, ctx)
            + "".join(_embed(e, ctx) for e in (getattr(m, "embeds", []) or []))
            + _componentes(m) + _reacoes(m)
        )
        if not txt and not extras:
            txt = '<div class="txt"><i style="color:var(--mudo)">[mensagem sem conteúdo]</i></div>'

        if agrupar:
            hora = _local(m.created_at).strftime("%H:%M")
            corpo.append(
                f'<div class="msg cont" id="m{m.id}"><div class="gutter"><div class="h">{hora}</div></div>'
                f'<div class="corpo">{txt}{extras}</div></div>'
            )
        else:
            bot = '<span class="tag">APP</span>' if getattr(m.author, "bot", False) else ""
            corpo.append(
                f'<div class="msg nova" id="m{m.id}">'
                f'<div class="gutter"><img class="av" src="{_e(ctx.avatar(m.author))}" alt=""></div>'
                f'<div class="corpo">{_interacao(m)}{_resposta(m, ctx) if tem_resp else ""}'
                f'<div class="cab"><span class="nome" style="color:{_cor_autor(m.author)}">{_e(m.author.display_name)}</span>'
                f'{bot}<span class="hora">{_fmt_dh(m.created_at)}</span></div>{txt}{extras}</div></div>'
            )

    return (
        '<!DOCTYPE html><html lang="pt-BR"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>Transcript #{_e(canal.name)} — {_e(NOME_LOJA)}</title><style>{CSS}</style></head><body>"
        '<div class="pagina">'
        f'<div class="topo">{banner}<div class="info"><span class="loja">✦ {_e(NOME_LOJA)}</span>'
        f'<h1>Histórico do atendimento</h1><div class="sub">#{_e(canal.name)} • {_e(nome_servidor)}</div>'
        f'<div class="chips">{chips_html}</div></div></div>'
        f'<div class="parts">{parts_html}</div>'
        f'<div class="chat">{"".join(corpo)}</div>'
        f'<div class="rodape">Obrigada por comprar com a <b>{_e(NOME_LOJA)}</b> ❤️<br>'
        "Imagens e figurinhas ficam salvas dentro deste arquivo.</div></div>"
        '<div id="zoom"><img alt=""></div>'
        f"<script>{JS}</script></body></html>"
    )


async def gerar_transcript_html(canal, fechado_por) -> bytes:
    """Lê o histórico do canal e devolve o transcript em HTML (bytes UTF-8)."""
    import aiohttp

    msgs = [m async for m in canal.history(limit=None, oldest_first=True)]

    # nomes para menções
    nomes: dict[int, str] = {}
    for m in msgs:
        nomes[m.author.id] = m.author.display_name
        for u in getattr(m, "mentions", []) or []:
            nomes[u.id] = u.display_name
        ref = getattr(getattr(m, "reference", None), "resolved", None)
        if ref is not None and hasattr(ref, "author"):
            nomes.setdefault(ref.author.id, ref.author.display_name)

    # autores (avatares) — pequenos, sempre embutidos
    autores = {m.author.id: m.author for m in msgs}
    for m in msgs:
        ref = getattr(getattr(m, "reference", None), "resolved", None)
        if ref is not None and hasattr(ref, "author"):
            autores.setdefault(ref.author.id, ref.author)

    async with aiohttp.ClientSession() as sessao:
        urls_av = list(dict.fromkeys(_url_avatar(a) for a in autores.values() if _url_avatar(a)))
        cache_av = await _baixar_lote(sessao, urls_av, 400_000, 3_000_000)
        guild = getattr(canal, "guild", None)

        doc = b""
        for orcamento in (ORCAMENTO_IMAGENS, 0):
            cache_img = await _baixar_lote(sessao, _urls_imagens(msgs), MAX_IMAGEM, orcamento)
            ctx = Ctx(guild, nomes, cache_img, cache_av)
            doc = _montar(canal, fechado_por, msgs, ctx).encode("utf-8")
            if len(doc) <= LIMITE_HTML:
                break
    return doc


async def gerar_transcript_zip(canal, fechado_por, nome_html: str) -> bytes:
    """Mesmo transcript, mas dentro de um .zip (o Discord não mostra prévia de código de zip)."""
    doc = await gerar_transcript_html(canal, fechado_por)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr(nome_html, doc)
    return buf.getvalue()
