"""Ядро лаунчера: работа с .env, проверки токена и LLM (без tkinter)."""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from config import _unescape_double_quoted

APP_TITLE = "Aero Launcher"
APP_VERSION = "1.0"

# Порядок и значения по умолчанию для .env
DEFAULTS: dict[str, str] = {
    "DISCORD_TOKEN": "",
    "SYNC_GUILD_ID": "",
    "LLM_API_KEY": "",
    "LLM_BASE_URL": "https://api.openai.com/v1",
    "LLM_MODEL": "gpt-4o-mini",
    "LLM_TIMEOUT": "120",
    "LLM_TEMPERATURE": "0.7",
    "LLM_MAX_TOKENS": "1200",
    "BOT_NAME": "Aero",
    "RESPOND_MODE": "auto",
    "AUTO_MODERATE": "false",
    "ENABLE_TOOLS": "true",
    "ENABLE_IMAGES": "true",
    "ALLOWED_CHANNELS": "",
    "IGNORED_CHANNELS": "",
    "HISTORY_LIMIT": "30",
    "MAX_TOOL_ROUNDS": "6",
    "SYSTEM_PROMPT_EXTRA": "",
    "WEB_ENABLED": "true",
    "WEB_HOST": "127.0.0.1",
    "WEB_PORT": "8080",
    "ADMIN_PASSWORD": "",
    "SESSION_DAYS": "7",
    "DB_PATH": "bot_memory.sqlite3",
    "HISTORY_KEEP": "300",
    "RULES_PATH": "rules.md",
    "LOG_LEVEL": "INFO",
}

PROVIDERS: list[dict[str, Any]] = [
    {
        "id": "openai",
        "label": "OpenAI",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-4o-mini",
        "key": "",
        "key_url": "https://platform.openai.com/api-keys",
        "note": "Ключ: platform.openai.com → API keys",
    },
    {
        "id": "openrouter",
        "label": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openai/gpt-4o-mini",
        "key": "",
        "key_url": "https://openrouter.ai/keys",
        "note": "Ключ: openrouter.ai → Keys",
    },
    {
        "id": "ollama",
        "label": "Ollama",
        "base_url": "http://127.0.0.1:11434/v1",
        "model": "qwen2.5:14b",
        "key": "ollama",
        "key_url": "",
        "note": "Локально: ollama serve; модель должна поддерживать tools",
    },
    {
        "id": "lmstudio",
        "label": "LM Studio",
        "base_url": "http://127.0.0.1:1234/v1",
        "model": "local-model",
        "key": "lm-studio",
        "key_url": "",
        "note": "Локально: LM Studio → Developer → Start Server",
    },
]


# --------------------------------------------------------------------------- .env


def parse_env_text(text: str) -> dict[str, str]:
    """Разбирает .env по тем же правилам, что и config.load_dotenv."""
    result: dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if not key:
            continue
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            quote = value[0]
            value = value[1:-1]
            if quote == '"':
                value = _unescape_double_quoted(value)
        result[key] = value
    return result


def read_env_file(path: Path) -> dict[str, str]:
    if not path.is_file():
        return {}
    try:
        return parse_env_text(path.read_text(encoding="utf-8-sig"))
    except OSError:
        return {}


def format_env_value(value: Any) -> str:
    text = "" if value is None else str(value)
    if text == "":
        return ""
    needs_quotes = (
        any(ch in text for ch in '\n\r\t"\\')
        or text != text.strip()
        or text.startswith("#")
        or text.startswith("'")
    )
    if not needs_quotes:
        return text
    escaped = (
        text.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\n", "\\n")
        .replace("\r", "\\r")
        .replace("\t", "\\t")
    )
    return f'"{escaped}"'


def build_env_text(values: dict[str, str]) -> str:
    """Собирает красивый .env со всеми ключами; незнакомые ключи сохраняет в конце."""
    data = dict(DEFAULTS)
    data.update({key: str(val) for key, val in values.items()})
    out: list[str] = []

    def section(title: str) -> None:
        out.append("")
        out.append(f"# ── {title} " + "─" * max(4, 66 - len(title)))

    def add(key: str, comment: str = "") -> None:
        if comment:
            out.append(f"# {comment}")
        out.append(f"{key}={format_env_value(data.get(key, ''))}")

    out.append("# Создано Aero Launcher. Файл читает bot.py через config.load_dotenv().")
    out.append("# Настройки также можно менять на лету в веб-панели администратора.")

    section("Discord")
    add("DISCORD_TOKEN", "Токен бота: Developer Portal → Bot → Reset Token")
    add("SYNC_GUILD_ID", "ID сервера для мгновенной синхронизации slash-команд (пусто — глобально)")

    section("LLM (OpenAI-совместимый /chat/completions)")
    add("LLM_API_KEY", "Ключ API; для Ollama / LM Studio можно ollama / lm-studio или пусто")
    add("LLM_BASE_URL")
    add("LLM_MODEL")
    add("LLM_TIMEOUT")
    add("LLM_TEMPERATURE")
    add("LLM_MAX_TOKENS")

    section("Поведение")
    add("BOT_NAME")
    add("RESPOND_MODE", "auto — все сообщения в разрешённых каналах; mention — только упоминания/реплаи")
    add("AUTO_MODERATE", "Автономная модерация автора сообщения за нарушение правил")
    add("ENABLE_TOOLS", "Инструменты: модерация, каналы, роли (нужен function calling)")
    add("ENABLE_IMAGES", "Передавать изображения из вложений (нужна vision-модель)")
    add("ALLOWED_CHANNELS", "Через запятую: ID, название канала или категории; пусто — все каналы")
    add("IGNORED_CHANNELS")
    add("HISTORY_LIMIT")
    add("MAX_TOOL_ROUNDS")
    add("SYSTEM_PROMPT_EXTRA", "Доп. инструкции для ИИ; переносы строк хранятся как \\n")

    section("Веб-панель администратора")
    add("WEB_ENABLED")
    add("WEB_HOST")
    add("WEB_PORT")
    add("ADMIN_PASSWORD", "Пароль входа в веб-панель; при пустом пароле панель не запускается")
    add("SESSION_DAYS")

    section("Хранилище")
    add("DB_PATH")
    add("HISTORY_KEEP")
    add("RULES_PATH")
    add("LOG_LEVEL")

    extras = {k: v for k, v in values.items() if k not in DEFAULTS}
    if extras:
        section("Дополнительные параметры из прежнего .env")
        for key, val in extras.items():
            out.append(f"{key}={format_env_value(val)}")

    return "\n".join(out).strip() + "\n"


# --------------------------------------------------------------------------- HTTP-проверки


def _http_request(
    url: str,
    *,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    payload: dict[str, Any] | None = None,
    timeout: float = 15.0,
) -> tuple[int, str]:
    req_headers = {"User-Agent": f"AeroLauncher/{APP_VERSION}", "Accept": "application/json"}
    if headers:
        req_headers.update(headers)
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        req_headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, headers=req_headers, method=method)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        try:
            body = exc.read().decode("utf-8", "replace")
        except Exception:  # noqa: BLE001
            body = ""
        return int(exc.code), body


def _error_detail(body: str, limit: int = 180) -> str:
    try:
        parsed = json.loads(body)
        if isinstance(parsed, dict):
            err = parsed.get("error")
            if isinstance(err, dict) and err.get("message"):
                return str(err["message"])[:limit]
            if isinstance(err, str):
                return err[:limit]
            if parsed.get("message"):
                return str(parsed["message"])[:limit]
    except (ValueError, TypeError):
        pass
    return " ".join(body.split())[:limit]


def check_discord_token(token: str) -> tuple[str, str]:
    """Проверяет токен через GET /users/@me. Возвращает (state, message)."""
    token = (token or "").strip()
    if token.lower().startswith("bot "):
        token = token[4:].strip()
    if not token:
        return "error", "Токен не указан."
    try:
        status, body = _http_request(
            "https://discord.com/api/v10/users/@me",
            headers={"Authorization": f"Bot {token}"},
            timeout=12.0,
        )
    except urllib.error.URLError as exc:
        return "error", f"Нет связи с Discord: {getattr(exc, 'reason', exc)}"
    except Exception as exc:  # noqa: BLE001
        return "error", f"Ошибка проверки: {exc}"
    if status == 200:
        try:
            data = json.loads(body)
        except ValueError:
            return "ok", "Токен принят Discord."
        username = data.get("global_name") or data.get("username") or "бот"
        uid = data.get("id", "?")
        return "ok", f"Токен рабочий: {username} (id {uid})."
    if status == 401:
        return "error", "Discord отклонил токен (401 Unauthorized). Скопируй токен заново."
    detail = _error_detail(body)
    return "error", f"Discord вернул {status}: {detail or 'без описания'}"


def _extract_model_ids(body: str) -> list[str]:
    try:
        data = json.loads(body)
    except ValueError:
        return []
    items = data.get("data") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    ids: list[str] = []
    for item in items:
        if isinstance(item, dict) and item.get("id"):
            ids.append(str(item["id"]))
        elif isinstance(item, str):
            ids.append(item)
    return ids


def check_llm(base_url: str, api_key: str, model: str) -> tuple[str, str]:
    """Проверяет доступность LLM API и наличие модели. Возвращает (state, message)."""
    base = (base_url or "").strip().rstrip("/")
    key = (api_key or "").strip()
    model = (model or "").strip()
    if not base:
        return "error", "Не указан Base URL."
    if not base.lower().startswith(("http://", "https://")):
        return "error", "Base URL должен начинаться с http:// или https://."
    if not model:
        return "error", "Не указана модель."
    headers = {"Authorization": f"Bearer {key}"} if key else {}

    # 1) Список моделей — самый дешёвый и безопасный способ проверить ключ и адрес.
    try:
        status, body = _http_request(f"{base}/models", headers=headers, timeout=15.0)
    except urllib.error.URLError as exc:
        return "error", f"Не удалось подключиться к {base}: {getattr(exc, 'reason', exc)}"
    except Exception as exc:  # noqa: BLE001
        return "error", f"Ошибка подключения: {exc}"

    if status == 200:
        ids = _extract_model_ids(body)
        if not ids:
            return "ok", "API доступен, ключ принят."
        if model in ids:
            return "ok", f"Модель «{model}» доступна (всего моделей: {len(ids)})."
        sample = ", ".join(ids[:4])
        return "warn", f"API доступен, но модели «{model}» нет в списке ({len(ids)} шт., например: {sample})."
    if status in (401, 403):
        return "error", f"API отклонил ключ ({status}). Проверь LLM_API_KEY."
    if status not in (404, 405):
        if status == 429:
            return "warn", "API ответил 429 (слишком много запросов), но соединение и ключ выглядят рабочими."
        detail = _error_detail(body)
        return "error", f"API вернул {status}: {detail or 'без описания'}"

    # 2) Провайдер не отдаёт /models — проверяем минимальным запросом к чату.
    payload = {"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 5}
    try:
        status, body = _http_request(
            f"{base}/chat/completions", method="POST", headers=headers, payload=payload, timeout=30.0
        )
    except urllib.error.URLError as exc:
        return "error", f"Не удалось подключиться к {base}: {getattr(exc, 'reason', exc)}"
    except Exception as exc:  # noqa: BLE001
        return "error", f"Ошибка подключения: {exc}"
    if status == 200:
        return "ok", f"Модель «{model}» ответила на тестовый запрос."
    if status in (401, 403):
        return "error", f"API отклонил ключ ({status})."
    if status == 429:
        return "warn", "API ответил 429 (лимит запросов); ключ и адрес выглядят рабочими."
    detail = _error_detail(body)
    return "error", f"API вернул {status}: {detail or 'без описания'}"
