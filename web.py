"""Веб-панель администратора: aiohttp-сервер, сессии, HTML-интерфейс."""

from __future__ import annotations

import asyncio
import hmac
import html
import json
import logging
import secrets
import time
from datetime import datetime
from typing import TYPE_CHECKING, Any, Optional

from aiohttp import web

from config import RuntimeSettings, Settings
from text_utils import split_text

if TYPE_CHECKING:
    from bot import DiscordAgentBot

log = logging.getLogger(__name__)

COOKIE_NAME = "aero_session"

FLASH_MESSAGES = {
    "saved": ("ok", "Настройки сохранены и применены сразу."),
    "reset": ("ok", "Настройки сброшены к значениям из .env и файла правил."),
    "cleared": ("ok", "Память канала очищена."),
    "sent": ("ok", "Сообщение отправлено в канал."),
    "send_failed": ("err", "Не удалось отправить сообщение. Проверь права бота и лог."),
}

CSS = """
:root{--bg:#0b0f17;--panel:#121826;--panel2:#182033;--border:#25304a;--text:#e6edf7;--muted:#8b9bb4;--accent:#5865f2;--accent2:#8c9bff;--green:#3ba55d;--red:#ed4245;--radius:14px}
*{box-sizing:border-box}
body{margin:0;font-family:system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:radial-gradient(1200px 600px at 80% -10%,#1b2547 0,transparent 60%),var(--bg);color:var(--text);min-height:100vh}
a{color:var(--accent2)}
.layout{display:flex;min-height:100vh}
.sidebar{width:230px;flex:0 0 230px;background:rgba(13,18,30,.92);border-right:1px solid var(--border);padding:22px 14px;display:flex;flex-direction:column;gap:8px;position:sticky;top:0;height:100vh}
.brand{font-weight:800;font-size:20px;letter-spacing:.3px;padding:4px 10px 16px;display:flex;align-items:center;gap:10px}
.brand-dot{width:10px;height:10px;border-radius:50%;background:var(--green);box-shadow:0 0 12px var(--green)}
.nav-link{display:flex;gap:10px;align-items:center;padding:10px 12px;border-radius:10px;color:var(--muted);text-decoration:none;font-size:14px;font-weight:600}
.nav-link:hover{background:var(--panel2);color:var(--text)}
.nav-link.active{background:linear-gradient(90deg,rgba(88,101,242,.28),rgba(88,101,242,.06));color:#fff}
.nav-btn{background:none;border:0;cursor:pointer;width:100%;text-align:left;font:inherit}
.nav-form{margin:0}
.nav-spacer{flex:1}
.main{flex:1;padding:28px 34px;max-width:1180px;min-width:0}
h1{font-size:24px;margin:0 0 6px}
h2{font-size:16px;margin:0 0 14px}
.sub{color:var(--muted);font-size:14px;margin:0 0 22px}
.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:14px;margin-bottom:22px}
.card{background:linear-gradient(180deg,var(--panel),var(--panel2));border:1px solid var(--border);border-radius:var(--radius);padding:16px 18px}
.card .label{color:var(--muted);font-size:11px;text-transform:uppercase;letter-spacing:.08em;font-weight:700}
.card .value{font-size:23px;font-weight:800;margin-top:6px;word-break:break-word}
.card .hint{color:var(--muted);font-size:12px;margin-top:4px}
.panel{background:var(--panel);border:1px solid var(--border);border-radius:var(--radius);padding:20px 22px;margin-bottom:18px}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(260px,1fr));gap:0 18px}
.field{display:flex;flex-direction:column;gap:6px;margin-bottom:14px}
.field label{font-size:13px;color:var(--muted);font-weight:600}
input[type=text],input[type=password],input[type=number],select,textarea{width:100%;background:#0c1220;border:1px solid var(--border);color:var(--text);border-radius:10px;padding:10px 12px;font-size:14px;font-family:inherit;outline:none}
input:focus,select:focus,textarea:focus{border-color:var(--accent);box-shadow:0 0 0 3px rgba(88,101,242,.2)}
textarea{resize:vertical;min-height:110px;line-height:1.45}
.mono{font-family:ui-monospace,Consolas,"Courier New",monospace;font-size:13px}
.check{display:flex;align-items:center;gap:10px;padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:#0c1220;margin-bottom:10px;font-size:14px;cursor:pointer}
.check input{width:18px;height:18px;accent-color:var(--accent)}
.help{color:var(--muted);font-size:12px;line-height:1.5;margin-top:4px}
.btn{display:inline-flex;align-items:center;gap:8px;background:var(--accent);color:#fff;border:none;border-radius:10px;padding:10px 18px;font-size:14px;font-weight:700;cursor:pointer;text-decoration:none;font-family:inherit}
.btn:hover{background:#4752d6}
.btn.secondary{background:var(--panel2);border:1px solid var(--border);color:var(--text)}
.btn.secondary:hover{background:#1f2940}
.btn.danger{background:#8f2a2d}
.btn.danger:hover{background:#a83236}
.btn.small{padding:6px 12px;font-size:12px}
.row{display:flex;gap:10px;flex-wrap:wrap;align-items:center}
.flash{border-radius:10px;padding:11px 14px;margin-bottom:18px;font-size:14px;border:1px solid}
.flash.ok{background:rgba(59,165,93,.12);border-color:rgba(59,165,93,.5);color:#8ee6a8}
.flash.err{background:rgba(237,66,69,.12);border-color:rgba(237,66,69,.5);color:#ff9c9e}
table{width:100%;border-collapse:collapse;font-size:13px}
th{text-align:left;color:var(--muted);font-weight:700;padding:8px 10px;border-bottom:1px solid var(--border);font-size:11px;text-transform:uppercase;letter-spacing:.06em}
td{padding:9px 10px;border-bottom:1px solid rgba(37,48,74,.6);vertical-align:top}
tr:last-child td{border-bottom:none}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;font-weight:700;border:1px solid var(--border);background:var(--panel2);color:var(--muted);white-space:nowrap}
.badge.user{color:#9ec1ff;border-color:rgba(88,101,242,.5)}
.badge.assistant{color:#8ee6a8;border-color:rgba(59,165,93,.5)}
.badge.err{color:#ff9c9e;border-color:rgba(237,66,69,.5)}
.badge.ok{color:#8ee6a8;border-color:rgba(59,165,93,.5)}
pre.msg{white-space:pre-wrap;word-break:break-word;margin:0;font-family:inherit;font-size:13px;line-height:1.45}
pre.code{white-space:pre-wrap;word-break:break-word;margin:0;font-family:ui-monospace,Consolas,monospace;font-size:12px;color:#c7d2e8;max-height:220px;overflow:auto}
details{margin-top:12px;background:#0c1220;border:1px solid var(--border);border-radius:10px;padding:10px 14px}
summary{cursor:pointer;font-weight:700;font-size:14px}
.msg-row{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin-bottom:4px;color:var(--muted);font-size:12px}
.msg-block{padding:10px 12px;border:1px solid var(--border);border-radius:10px;background:#0c1220;margin-bottom:8px}
.login-wrap{min-height:100vh;display:flex;align-items:center;justify-content:center;padding:20px}
.login-card{width:100%;max-width:380px;background:var(--panel);border:1px solid var(--border);border-radius:18px;padding:28px;box-shadow:0 24px 80px rgba(0,0,0,.45)}
.login-card h1{font-size:22px;margin-bottom:6px}
@media(max-width:860px){.layout{flex-direction:column}.sidebar{width:100%;height:auto;position:static;flex-direction:row;flex-wrap:wrap;align-items:center;padding:12px}.nav-spacer{display:none}.brand{padding:0 10px 0 4px}.nav-btn{width:auto}.nav-form{width:auto}.main{padding:20px 16px}}
"""


# --------------------------------------------------------------------------- formatting helpers


def e(value: Any) -> str:
    return html.escape("" if value is None else str(value), quote=True)


def fmt_iso(value: Optional[str]) -> str:
    if not value:
        return "—"
    try:
        dt = datetime.fromisoformat(value)
        if dt.tzinfo is not None:
            dt = dt.astimezone()
        return dt.strftime("%d.%m.%Y %H:%M:%S")
    except (TypeError, ValueError):
        return str(value)


def fmt_uptime(seconds: float) -> str:
    total = int(max(0, seconds))
    days, rem = divmod(total, 86400)
    hours, rem = divmod(rem, 3600)
    minutes, secs = divmod(rem, 60)
    if days:
        return f"{days} д {hours} ч {minutes} мин"
    if hours:
        return f"{hours} ч {minutes} мин"
    return f"{minutes} мин {secs} сек"


def flash_from_query(request: web.Request) -> str:
    code = request.query.get("msg", "")
    item = FLASH_MESSAGES.get(code)
    if not item:
        return ""
    kind, text = item
    return f'<div class="flash {kind}">{e(text)}</div>'


def _channel_name(bot: "DiscordAgentBot", channel_id: Any) -> str:
    try:
        cid = int(channel_id)
    except (TypeError, ValueError):
        return str(channel_id)
    channel = bot.get_channel(cid)
    if channel is not None:
        guild = getattr(channel, "guild", None)
        name = getattr(channel, "name", str(cid))
        return f"#{name} ({guild.name})" if guild is not None else f"#{name}"
    return f"ID {cid} (канал не в кэше)"


def _fmt_tags(items: list[str]) -> str:
    if not items:
        return "все каналы"
    return ", ".join(items)


# --------------------------------------------------------------------------- layout


NAV_ITEMS = [
    ("overview", "/", "Обзор"),
    ("settings", "/settings", "Настройки"),
    ("memory", "/memory", "Память"),
    ("audit", "/audit", "Журнал действий"),
    ("send", "/send", "Рассылка"),
]


def layout(*, title: str, body: str, active: str = "", csrf: str = "", bot_name: str = "Aero", flash: str = "") -> str:
    nav_links = "".join(
        f'<a class="nav-link{" active" if key == active else ""}" href="{href}">{e(label)}</a>'
        for key, href, label in NAV_ITEMS
    )
    logout = ""
    if csrf:
        logout = (
            '<form class="nav-form" method="post" action="/logout">'
            f'<input type="hidden" name="csrf" value="{e(csrf)}">'
            '<button class="nav-link nav-btn" type="submit">Выйти</button></form>'
        )
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>{e(title)} — {e(bot_name)}</title><style>{CSS}</style></head>
<body><div class="layout">
<aside class="sidebar">
  <div class="brand"><span class="brand-dot"></span>{e(bot_name)} panel</div>
  {nav_links}
  <div class="nav-spacer"></div>
  {logout}
</aside>
<main class="main">
{flash}
{body}
</main></div></body></html>"""


def login_page(error: str = "") -> str:
    flash = f'<div class="flash err">{e(error)}</div>' if error else ""
    return f"""<!doctype html>
<html lang="ru"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Вход — панель управления</title><style>{CSS}</style></head>
<body><div class="login-wrap"><div class="login-card">
<h1>Панель управления</h1>
<p class="sub">Введите пароль администратора из <span class="mono">ADMIN_PASSWORD</span>.</p>
{flash}
<form method="post" action="/login">
  <div class="field"><label for="password">Пароль</label>
  <input id="password" type="password" name="password" autocomplete="current-password" autofocus required></div>
  <button class="btn" type="submit">Войти</button>
</form>
</div></div></body></html>"""


# --------------------------------------------------------------------------- auth


@web.middleware
async def auth_middleware(request: web.Request, handler):
    path = request.path
    if path == "/login" or path.startswith("/static/"):
        return await handler(request)
    token = request.cookies.get(COOKIE_NAME)
    sessions: dict[str, dict[str, Any]] = request.app["sessions"]
    session = sessions.get(token) if token else None
    if session is not None and session["expires"] > time.time():
        request["session"] = session
        request["session_token"] = token
        return await handler(request)
    if token:
        sessions.pop(token, None)
    if path.startswith("/api/"):
        return web.json_response({"error": "unauthorized"}, status=401)
    raise web.HTTPFound("/login")


def _check_csrf(request: web.Request, post: Any) -> None:
    supplied = str(post.get("csrf") or request.headers.get("X-CSRF-Token") or "")
    expected = str(request["session"]["csrf"])
    if not supplied or not hmac.compare_digest(supplied, expected):
        raise web.HTTPForbidden(text="Неверный CSRF-токен. Обнови страницу и попробуй снова.")


async def login_get(request: web.Request) -> web.StreamResponse:
    token = request.cookies.get(COOKIE_NAME)
    sessions = request.app["sessions"]
    session = sessions.get(token) if token else None
    if session is not None and session["expires"] > time.time():
        raise web.HTTPFound("/")
    return web.Response(text=login_page(), content_type="text/html")


async def login_post(request: web.Request) -> web.StreamResponse:
    bot: "DiscordAgentBot" = request.app["bot"]
    post = await request.post()
    password = str(post.get("password") or "")
    expected = bot.settings.admin_password
    if not expected or not hmac.compare_digest(password.encode("utf-8"), expected.encode("utf-8")):
        await asyncio.sleep(0.6)
        return web.Response(text=login_page("Неверный пароль."), content_type="text/html", status=401)
    sessions: dict[str, dict[str, Any]] = request.app["sessions"]
    if len(sessions) > 30:
        oldest = sorted(sessions.items(), key=lambda item: item[1]["created"])[: len(sessions) - 30]
        for key, _ in oldest:
            sessions.pop(key, None)
    token = secrets.token_urlsafe(32)
    sessions[token] = {
        "csrf": secrets.token_urlsafe(24),
        "created": time.time(),
        "expires": time.time() + bot.settings.session_days * 86400,
    }
    response = web.HTTPFound("/")
    response.set_cookie(
        COOKIE_NAME,
        token,
        max_age=bot.settings.session_days * 86400,
        httponly=True,
        samesite="Lax",
        path="/",
    )
    raise response


async def logout_post(request: web.Request) -> web.StreamResponse:
    post = await request.post()
    _check_csrf(request, post)
    request.app["sessions"].pop(request["session_token"], None)
    response = web.HTTPFound("/login")
    response.del_cookie(COOKIE_NAME, path="/")
    raise response


# --------------------------------------------------------------------------- overview


async def overview_page(request: web.Request) -> web.StreamResponse:
    bot: "DiscordAgentBot" = request.app["bot"]
    cfg = bot.store.get()
    guilds = list(bot.guilds)
    members = sum(g.member_count or 0 for g in guilds)
    mode_text = "auto — отвечает на все сообщения" if cfg.respond_mode == "auto" else "mention — только упоминания и реплаи"
    flash = flash_from_query(request)

    cards = [
        ("Статус", "Онлайн" if bot.is_ready() else "Запуск…", f"@{bot.user}" if bot.user else ""),
        ("Задержка", f"{round(bot.latency * 1000)} мс", "WebSocket"),
        ("Серверов", str(len(guilds)), f"участников: {members}"),
        ("Модель", cfg.llm_model, f"temperature {cfg.llm_temperature:g}"),
        ("Память", str(bot.memory.total_messages()), "сообщений в истории"),
        ("Журнал", str(bot.memory.count_audit()), "действий инструментов"),
        ("Аптайм", fmt_uptime(time.time() - bot.started_at), "с момента запуска"),
        ("Авто-модерация", "вкл" if cfg.auto_moderate else "выкл", "автономные санкции"),
    ]
    cards_html = "".join(
        f'<div class="card"><div class="label">{e(label)}</div>'
        f'<div class="value">{e(value)}</div><div class="hint">{e(hint)}</div></div>'
        for label, value, hint in cards
    )

    states = [
        ("Режим ответов", mode_text),
        ("Автономная модерация", "включена" if cfg.auto_moderate else "выключена"),
        ("Инструменты", "включены" if cfg.enable_tools else "выключены (только чат)"),
        ("Картинки", "принимаются" if cfg.enable_images else "отключены"),
        ("Разрешённые каналы", _fmt_tags(cfg.allowed_channels)),
        ("Игнорируемые каналы", ", ".join(cfg.ignored_channels) if cfg.ignored_channels else "нет"),
        ("История в промпте", f"{cfg.history_limit} сообщений"),
        ("Раундов инструментов", str(cfg.max_tool_rounds)),
        ("Имя бота", cfg.bot_name),
    ]
    states_html = "".join(
        f'<div class="field"><label>{e(k)}</label><div>{e(v)}</div></div>' for k, v in states
    )

    guild_rows = []
    for guild in guilds:
        owner = guild.owner.display_name if guild.owner is not None else f"ID {guild.owner_id}"
        guild_rows.append(
            f"<tr><td><b>{e(guild.name)}</b></td><td class=\"mono\">{guild.id}</td>"
            f"<td>{guild.member_count}</td><td>{len(guild.text_channels)}</td>"
            f"<td>{len(guild.roles)}</td><td>{e(owner)}</td></tr>"
        )
    guilds_html = (
        "<table><thead><tr><th>Сервер</th><th>ID</th><th>Участники</th><th>Текст. каналы</th>"
        "<th>Роли</th><th>Владелец</th></tr></thead><tbody>"
        + ("".join(guild_rows) or '<tr><td colspan="6">Бот пока не подключён ни к одному серверу.</td></tr>')
        + "</tbody></table>"
    )

    body = f"""
<h1>Обзор</h1>
<p class="sub">Состояние бота и текущие настройки. Всё меняется на лету в разделе «Настройки».</p>
<div class="cards">{cards_html}</div>
<div class="panel"><h2>Текущая конфигурация</h2><div class="grid2">{states_html}</div>
<div class="row"><a class="btn" href="/settings">Открыть настройки</a>
<a class="btn secondary" href="/audit">Журнал действий</a>
<a class="btn secondary" href="/send">Написать в канал</a></div></div>
<div class="panel"><h2>Серверы</h2>{guilds_html}</div>
"""
    return web.Response(
        text=layout(
            title="Обзор",
            body=body,
            active="overview",
            csrf=request["session"]["csrf"],
            bot_name=cfg.bot_name,
            flash=flash,
        ),
        content_type="text/html",
    )


# --------------------------------------------------------------------------- settings


def _form_values_from_cfg(cfg: RuntimeSettings) -> dict[str, Any]:
    return {
        "bot_name": cfg.bot_name,
        "respond_mode": cfg.respond_mode,
        "auto_moderate": cfg.auto_moderate,
        "enable_tools": cfg.enable_tools,
        "enable_images": cfg.enable_images,
        "llm_model": cfg.llm_model,
        "llm_temperature": f"{cfg.llm_temperature:g}",
        "llm_max_tokens": str(cfg.llm_max_tokens),
        "history_limit": str(cfg.history_limit),
        "max_tool_rounds": str(cfg.max_tool_rounds),
        "allowed_channels": ", ".join(cfg.allowed_channels),
        "ignored_channels": ", ".join(cfg.ignored_channels),
        "system_prompt_extra": cfg.system_prompt_extra,
        "rules_text": cfg.rules_text,
    }


def _form_values_from_post(post: Any) -> dict[str, Any]:
    return {
        "bot_name": str(post.get("bot_name") or ""),
        "respond_mode": str(post.get("respond_mode") or "auto"),
        "auto_moderate": "auto_moderate" in post,
        "enable_tools": "enable_tools" in post,
        "enable_images": "enable_images" in post,
        "llm_model": str(post.get("llm_model") or ""),
        "llm_temperature": str(post.get("llm_temperature") or ""),
        "llm_max_tokens": str(post.get("llm_max_tokens") or ""),
        "history_limit": str(post.get("history_limit") or ""),
        "max_tool_rounds": str(post.get("max_tool_rounds") or ""),
        "allowed_channels": str(post.get("allowed_channels") or ""),
        "ignored_channels": str(post.get("ignored_channels") or ""),
        "system_prompt_extra": str(post.get("system_prompt_extra") or ""),
        "rules_text": str(post.get("rules_text") or ""),
    }


def _channels_reference(bot: "DiscordAgentBot") -> str:
    if not bot.guilds:
        return '<p class="help">Бот пока не подключён к серверам.</p>'
    blocks: list[str] = []
    for guild in bot.guilds:
        rows = []
        for channel in sorted(guild.text_channels, key=lambda c: (c.position, c.name)):
            category = channel.category.name if channel.category is not None else "—"
            rows.append(
                f"<tr><td>#{e(channel.name)}</td><td class=\"mono\">{channel.id}</td><td>{e(category)}</td></tr>"
            )
        free = [c for c in guild.text_channels if c.category is None]
        if free:
            extra = ", ".join(f"#{e(c.name)} ({c.id})" for c in free)
            rows.append(f'<tr><td colspan="3" class="help">Без категории: {extra}</td></tr>')
        blocks.append(
            f"<details><summary>{e(guild.name)} — каналы и ID</summary>"
            "<table><thead><tr><th>Канал</th><th>ID</th><th>Категория</th></tr></thead><tbody>"
            + ("".join(rows) or '<tr><td colspan="3">Нет текстовых каналов.</td></tr>')
            + "</tbody></table></details>"
        )
    return "".join(blocks)


def _render_settings(request: web.Request, values: dict[str, Any], error: str = "", flash: str = "") -> web.Response:
    bot: "DiscordAgentBot" = request.app["bot"]
    cfg = bot.store.get()
    csrf = request["session"]["csrf"]

    if error:
        flash = f'<div class="flash err">{e(error)}</div>' + flash

    mode_auto = " selected" if values.get("respond_mode") == "auto" else ""
    mode_mention = " selected" if values.get("respond_mode") == "mention" else ""

    def checked(key: str) -> str:
        return " checked" if values.get(key) else ""

    channels_ref = _channels_reference(bot)
    body = f"""
<h1>Настройки</h1>
<p class="sub">Изменения сохраняются в SQLite и применяются к следующим сообщениям без перезапуска.</p>
<form method="post" action="/settings">
<input type="hidden" name="csrf" value="{e(csrf)}">
<div class="panel"><h2>Поведение</h2>
<div class="grid2">
  <div class="field"><label for="bot_name">Имя бота в промпте</label>
  <input id="bot_name" type="text" name="bot_name" maxlength="40" value="{e(values.get('bot_name', ''))}"></div>
  <div class="field"><label for="respond_mode">Режим ответов</label>
  <select id="respond_mode" name="respond_mode">
    <option value="auto"{mode_auto}>auto — отвечать на все сообщения в выбранных каналах</option>
    <option value="mention"{mode_mention}>mention — только упоминания и реплаи</option>
  </select></div>
</div>
<label class="check"><input type="checkbox" name="auto_moderate"{checked('auto_moderate')}>
  <span>Автономная модерация — бот сам наказывает автора сообщения за нарушения правил</span></label>
<label class="check"><input type="checkbox" name="enable_tools"{checked('enable_tools')}>
  <span>Инструменты — модерация, каналы, роли (без них бот только отвечает текстом)</span></label>
<label class="check"><input type="checkbox" name="enable_images"{checked('enable_images')}>
  <span>Принимать изображения из вложений (нужна vision-модель)</span></label>
</div>

<div class="panel"><h2>LLM и память</h2>
<div class="grid2">
  <div class="field"><label for="llm_model">Модель</label>
  <input id="llm_model" type="text" name="llm_model" class="mono" value="{e(values.get('llm_model', ''))}"></div>
  <div class="field"><label for="llm_temperature">Temperature (0–2)</label>
  <input id="llm_temperature" type="number" name="llm_temperature" step="0.05" min="0" max="2" value="{e(values.get('llm_temperature', ''))}"></div>
  <div class="field"><label for="llm_max_tokens">Max tokens (64–32768)</label>
  <input id="llm_max_tokens" type="number" name="llm_max_tokens" min="64" max="32768" value="{e(values.get('llm_max_tokens', ''))}"></div>
  <div class="field"><label for="history_limit">Сообщений истории в промпте (4–200)</label>
  <input id="history_limit" type="number" name="history_limit" min="4" max="200" value="{e(values.get('history_limit', ''))}"></div>
  <div class="field"><label for="max_tool_rounds">Раундов вызова инструментов (1–12)</label>
  <input id="max_tool_rounds" type="number" name="max_tool_rounds" min="1" max="12" value="{e(values.get('max_tool_rounds', ''))}"></div>
</div>
<p class="help">API-ключ, base URL, таймаут и путь к базе задаются в <span class="mono">.env</span>. Для работы инструментов модель должна поддерживать function calling.</p>
</div>

<div class="panel"><h2>Каналы</h2>
<div class="grid2">
  <div class="field"><label for="allowed_channels">Разрешённые каналы</label>
  <input id="allowed_channels" type="text" name="allowed_channels" value="{e(values.get('allowed_channels', ''))}" placeholder="например: 123456789012345678, general, правила">
  <p class="help">Через запятую: ID, название канала или категории. Пусто — все каналы сервера.</p></div>
  <div class="field"><label for="ignored_channels">Игнорируемые каналы</label>
  <input id="ignored_channels" type="text" name="ignored_channels" value="{e(values.get('ignored_channels', ''))}" placeholder="например: admin-chat, 987654321098765432">
  <p class="help">Через запятую: ID, название канала или категории. Игнорирование важнее разрешения.</p></div>
</div>
<p class="help">В режиме <b>mention</b> бот всё равно отвечает только когда его упомянули или ответили на его сообщение. Список каналов ниже поможет скопировать ID.</p>
{channels_ref}
</div>

<div class="panel"><h2>Правила сервера</h2>
<div class="field"><label for="rules_text">Текст правил, который видит ИИ (используется для ответов и автономной модерации)</label>
<textarea id="rules_text" name="rules_text" rows="12">{e(values.get('rules_text', ''))}</textarea></div>
<p class="help">Файл <span class="mono">rules.md</span> задаёт начальный текст; дальше правила хранятся в базе.</p>
</div>

<div class="panel"><h2>Дополнительные инструкции</h2>
<div class="field"><label for="system_prompt_extra">Стиль, характер, особые указания</label>
<textarea id="system_prompt_extra" name="system_prompt_extra" rows="5">{e(values.get('system_prompt_extra', ''))}</textarea></div>
<div class="row"><button class="btn" type="submit">Сохранить настройки</button></div>
</div>
</form>

<div class="panel"><h2>Сброс</h2>
<p class="help">Вернуть все настройки выше к значениям из <span class="mono">.env</span> и <span class="mono">rules.md</span> (сохранённые изменения в базе будут удалены).</p>
<form method="post" action="/settings/reset" onsubmit="return confirm('Сбросить настройки к значениям из .env?');">
<input type="hidden" name="csrf" value="{e(csrf)}">
<button class="btn danger" type="submit">Сбросить к .env</button>
</form></div>
"""
    return web.Response(
        text=layout(
            title="Настройки",
            body=body,
            active="settings",
            csrf=csrf,
            bot_name=cfg.bot_name,
            flash=flash,
        ),
        content_type="text/html",
        status=400 if error else 200,
    )


async def settings_page(request: web.Request) -> web.StreamResponse:
    bot: "DiscordAgentBot" = request.app["bot"]
    return _render_settings(
        request,
        _form_values_from_cfg(bot.store.get()),
        flash=flash_from_query(request),
    )


async def settings_save(request: web.Request) -> web.StreamResponse:
    bot: "DiscordAgentBot" = request.app["bot"]
    post = await request.post()
    _check_csrf(request, post)
    patch = {
        "bot_name": post.get("bot_name", ""),
        "respond_mode": post.get("respond_mode", "auto"),
        "auto_moderate": "auto_moderate" in post,
        "enable_tools": "enable_tools" in post,
        "enable_images": "enable_images" in post,
        "llm_model": post.get("llm_model", ""),
        "llm_temperature": post.get("llm_temperature", ""),
        "llm_max_tokens": post.get("llm_max_tokens", ""),
        "history_limit": post.get("history_limit", ""),
        "max_tool_rounds": post.get("max_tool_rounds", ""),
        "allowed_channels": post.get("allowed_channels", ""),
        "ignored_channels": post.get("ignored_channels", ""),
        "system_prompt_extra": post.get("system_prompt_extra", ""),
        "rules_text": post.get("rules_text", ""),
    }
    try:
        cfg = bot.store.save(patch)
    except ValueError as exc:
        return _render_settings(request, _form_values_from_post(post), error=str(exc))
    log.info("Настройки изменены через панель (режим=%s, automod=%s).", cfg.respond_mode, cfg.auto_moderate)
    raise web.HTTPFound("/settings?msg=saved")


async def settings_reset(request: web.Request) -> web.StreamResponse:
    bot: "DiscordAgentBot" = request.app["bot"]
    post = await request.post()
    _check_csrf(request, post)
    bot.store.reset()
    log.info("Настройки сброшены к значениям из .env.")
    raise web.HTTPFound("/settings?msg=reset")


# --------------------------------------------------------------------------- memory


async def memory_page(request: web.Request) -> web.StreamResponse:
    bot: "DiscordAgentBot" = request.app["bot"]
    cfg = bot.store.get()
    csrf = request["session"]["csrf"]
    flash = flash_from_query(request)
    stats = bot.memory.channel_stats()

    selected_raw = request.query.get("channel_id", "").strip()
    selected: Optional[int] = int(selected_raw) if selected_raw.isdigit() else None

    rows = []
    for item in stats:
        cid = int(item["channel_id"])
        clear_form = (
            '<form method="post" action="/memory/clear" onsubmit="return confirm(\'Очистить память этого канала?\');">'
            f'<input type="hidden" name="csrf" value="{e(csrf)}">'
            f'<input type="hidden" name="channel_id" value="{cid}">'
            '<button class="btn danger small" type="submit">Очистить</button></form>'
        )
        rows.append(
            f'<tr><td>{e(_channel_name(bot, cid))}<div class="help mono">{cid}</div></td>'
            f'<td>{item["messages"]}</td><td>{e(fmt_iso(item["first_at"]))}</td>'
            f'<td>{e(fmt_iso(item["last_at"]))}</td>'
            f'<td><div class="row"><a class="btn secondary small" href="/memory?channel_id={cid}">Открыть</a>{clear_form}</div></td></tr>'
        )
    stats_html = (
        "<table><thead><tr><th>Канал</th><th>Сообщений</th><th>Первое</th><th>Последнее</th><th></th></tr></thead><tbody>"
        + ("".join(rows) or '<tr><td colspan="5">Память пуста — бот ещё не отвечал.</td></tr>')
        + "</tbody></table>"
    )

    detail_html = ""
    if selected is not None:
        messages = bot.memory.recent_messages(selected, 80)
        blocks = []
        for msg in messages:
            role = msg.get("role", "user")
            badge_cls = "user" if role == "user" else "assistant"
            badge_text = "пользователь" if role == "user" else "бот"
            author = msg.get("author_name") or ("—" if role != "user" else "Пользователь")
            blocks.append(
                '<div class="msg-block">'
                f'<div class="msg-row"><span class="badge {badge_cls}">{badge_text}</span>'
                f'<b>{e(author)}</b><span>{e(fmt_iso(msg.get("created_at")))}</span>'
                f'<span class="mono">#{msg.get("id")}</span></div>'
                f'<pre class="msg">{e(msg.get("content", ""))}</pre></div>'
            )
        clear_selected = (
            '<form method="post" action="/memory/clear" onsubmit="return confirm(\'Очистить память этого канала?\');">'
            f'<input type="hidden" name="csrf" value="{e(csrf)}">'
            f'<input type="hidden" name="channel_id" value="{selected}">'
            '<button class="btn danger small" type="submit">Очистить память канала</button></form>'
        )
        detail_html = (
            f'<div class="panel"><div class="row" style="justify-content:space-between">'
            f'<h2 style="margin:0">Последние сообщения: {e(_channel_name(bot, selected))}</h2>{clear_selected}</div>'
            f'<p class="help">Показаны последние {len(messages)} сообщений (не более 80). В промпт попадает до {cfg.history_limit}.</p>'
            + ("".join(blocks) or '<p class="help">В этом канале нет сохранённых сообщений.</p>')
            + "</div>"
        )

    body = f"""
<h1>Память</h1>
<p class="sub">История диалогов по каналам. Бот помнит последние сообщения и использует их как контекст.</p>
<div class="panel"><h2>Каналы с историей</h2>{stats_html}</div>
{detail_html}
"""
    return web.Response(
        text=layout(title="Память", body=body, active="memory", csrf=csrf, bot_name=cfg.bot_name, flash=flash),
        content_type="text/html",
    )


async def memory_clear(request: web.Request) -> web.StreamResponse:
    bot: "DiscordAgentBot" = request.app["bot"]
    post = await request.post()
    _check_csrf(request, post)
    raw = str(post.get("channel_id") or "").strip()
    if not raw.isdigit():
        raise web.HTTPFound("/memory?msg=send_failed")
    cid = int(raw)
    deleted = bot.memory.clear_channel(cid)
    log.info("Очищена память канала %s (%d сообщений) через панель.", cid, deleted)
    raise web.HTTPFound(f"/memory?msg=cleared&channel_id={cid}")


# --------------------------------------------------------------------------- audit


async def audit_page(request: web.Request) -> web.StreamResponse:
    bot: "DiscordAgentBot" = request.app["bot"]
    cfg = bot.store.get()
    flash = flash_from_query(request)
    items = bot.memory.list_audit(200)
    rows = []
    for item in items:
        is_error = str(item.get("result", "")).startswith("Ошибка")
        badge = '<span class="badge err">ошибка</span>' if is_error else '<span class="badge ok">выполнено</span>'
        try:
            args_pretty = json.dumps(json.loads(item.get("args") or "{}"), ensure_ascii=False, indent=1)
        except (TypeError, ValueError):
            args_pretty = str(item.get("args") or "")
        where = f'{item.get("guild_name") or "—"} / {_channel_name(bot, item.get("channel_id"))}'
        rows.append(
            "<tr>"
            f'<td class="mono">{e(fmt_iso(item.get("created_at")))}</td>'
            f'<td>{e(item.get("actor_name") or "—")}<div class="help">{e(where)}</div></td>'
            f'<td><span class="badge">{e(item.get("tool") or "—")}</span> {badge}</td>'
            f'<td><pre class="code">{e(args_pretty)}</pre><pre class="code" style="margin-top:6px;color:#e6edf7">{e(item.get("result") or "")}</pre></td>'
            "</tr>"
        )
    table = (
        "<table><thead><tr><th>Время</th><th>Кто / где</th><th>Инструмент</th><th>Аргументы и результат</th></tr></thead><tbody>"
        + ("".join(rows) or '<tr><td colspan="4">Журнал пуст — ИИ ещё не вызывал инструменты.</td></tr>')
        + "</tbody></table>"
    )
    body = f"""
<h1>Журнал действий</h1>
<p class="sub">Последние 200 вызовов инструментов (включая ошибки прав и API). Всего записей: {bot.memory.count_audit()}.</p>
<div class="panel">{table}</div>
"""
    return web.Response(
        text=layout(title="Журнал действий", body=body, active="audit", csrf=request["session"]["csrf"], bot_name=cfg.bot_name, flash=flash),
        content_type="text/html",
    )


# --------------------------------------------------------------------------- send message


def _send_page(request: web.Request, error: str = "", values: Optional[dict[str, str]] = None) -> web.Response:
    bot: "DiscordAgentBot" = request.app["bot"]
    cfg = bot.store.get()
    csrf = request["session"]["csrf"]
    values = values or {}
    flash = flash_from_query(request)
    if error:
        flash = f'<div class="flash err">{e(error)}</div>' + flash

    groups: list[str] = []
    for guild in bot.guilds:
        options = []
        for channel in sorted(guild.text_channels, key=lambda c: (c.position, c.name)):
            selected = " selected" if str(channel.id) == values.get("channel_id") else ""
            options.append(f'<option value="{channel.id}"{selected}>#{e(channel.name)} — {e(guild.name)}</option>')
        for thread in sorted(guild.threads, key=lambda t: t.name):
            selected = " selected" if str(thread.id) == values.get("channel_id") else ""
            options.append(f'<option value="{thread.id}"{selected}>#{e(thread.name)} (ветка) — {e(guild.name)}</option>')
        if options:
            groups.append(f'<optgroup label="{e(guild.name)}">' + "".join(options) + "</optgroup>")

    body = f"""
<h1>Рассылка</h1>
<p class="sub">Отправить сообщение в канал от имени бота. Упоминания @everyone и ролей отключены.</p>
<div class="panel">
<form method="post" action="/send">
<input type="hidden" name="csrf" value="{e(csrf)}">
<div class="field"><label for="channel_id">Канал</label>
<select id="channel_id" name="channel_id" required>
{''.join(groups) or '<option value="">Нет доступных текстовых каналов</option>'}
</select></div>
<div class="field"><label for="text">Сообщение (до 4000 символов, длинное будет разбито на части)</label>
<textarea id="text" name="text" rows="7" maxlength="4000" required placeholder="Текст сообщения...">{e(values.get('text', ''))}</textarea></div>
<button class="btn" type="submit">Отправить</button>
</form></div>
"""
    return web.Response(
        text=layout(title="Рассылка", body=body, active="send", csrf=csrf, bot_name=cfg.bot_name, flash=flash),
        content_type="text/html",
        status=400 if error else 200,
    )


async def send_page(request: web.Request) -> web.StreamResponse:
    return _send_page(request)


async def send_submit(request: web.Request) -> web.StreamResponse:
    bot: "DiscordAgentBot" = request.app["bot"]
    post = await request.post()
    _check_csrf(request, post)
    raw_channel = str(post.get("channel_id") or "").strip()
    text = str(post.get("text") or "").strip()
    values = {"channel_id": raw_channel, "text": text}
    if not raw_channel.isdigit():
        return _send_page(request, "Выбери канал.", values)
    if not text:
        return _send_page(request, "Текст сообщения пуст.", values)
    if len(text) > 4000:
        return _send_page(request, "Слишком длинный текст (максимум 4000 символов).", values)

    channel = bot.get_channel(int(raw_channel))
    if channel is None:
        try:
            channel = await bot.fetch_channel(int(raw_channel))
        except Exception:  # noqa: BLE001
            channel = None
    if channel is None or not hasattr(channel, "send"):
        return _send_page(request, "Канал не найден или недоступен боту.", values)

    import discord  # локальный импорт, чтобы web.py не тянул discord при изолированных тестах

    allowed = discord.AllowedMentions(everyone=False, roles=False, users=True)
    try:
        for chunk in split_text(text, 1990):
            await channel.send(chunk, allowed_mentions=allowed)
    except Exception:  # noqa: BLE001
        log.exception("Не удалось отправить сообщение из панели в канал %s", raw_channel)
        raise web.HTTPFound("/send?msg=send_failed")

    log.info("Сообщение из панели отправлено в канал %s.", raw_channel)
    raise web.HTTPFound("/send?msg=sent")


# --------------------------------------------------------------------------- app factory


def create_web_app(bot: "DiscordAgentBot") -> web.Application:
    app = web.Application(middlewares=[auth_middleware], client_max_size=256 * 1024)
    app["bot"] = bot
    app["sessions"] = {}
    app.add_routes(
        [
            web.get("/login", login_get),
            web.post("/login", login_post),
            web.post("/logout", logout_post),
            web.get("/", overview_page),
            web.get("/settings", settings_page),
            web.post("/settings", settings_save),
            web.post("/settings/reset", settings_reset),
            web.get("/memory", memory_page),
            web.post("/memory/clear", memory_clear),
            web.get("/audit", audit_page),
            web.get("/send", send_page),
            web.post("/send", send_submit),
        ]
    )
    return app


async def start_web_server(bot: "DiscordAgentBot", settings: Settings) -> web.AppRunner:
    app = create_web_app(bot)
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    try:
        site = web.TCPSite(runner, settings.web_host, settings.web_port)
        await site.start()
    except Exception:
        await runner.cleanup()
        raise
    log.info("Веб-панель запущена: http://%s:%s", settings.web_host, settings.web_port)
    return runner
