"""Загрузка статических настроек из .env и изменяемых настроек с валидацией."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional

PROJECT_ROOT = Path(__file__).resolve().parent
log = logging.getLogger(__name__)


class ConfigError(Exception):
    """Ошибка статической конфигурации (env/.env)."""


def load_dotenv(path: Path) -> None:
    """Минимальный загрузчик .env: KEY=VALUE, комментарии, кавычки, \\n в двойных кавычках."""
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError as exc:
        raise ConfigError(f"Не удалось прочитать {path}: {exc}") from exc

    for raw in lines:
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
        if key not in os.environ:
            os.environ[key] = value


def _unescape_double_quoted(value: str) -> str:
    """Разворачивает \\n, \\r, \\t, \\" и \\\\ внутри значения в двойных кавычках."""
    if "\\" not in value:
        return value
    mapping = {"n": "\n", "r": "\r", "t": "\t", '"': '"', "\\": "\\"}
    out: list[str] = []
    i = 0
    while i < len(value):
        ch = value[i]
        if ch == "\\" and i + 1 < len(value):
            nxt = value[i + 1]
            if nxt in mapping:
                out.append(mapping[nxt])
                i += 2
                continue
            out.append(ch)
            out.append(nxt)
            i += 2
            continue
        out.append(ch)
        i += 1
    return "".join(out)


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in ("1", "true", "yes", "on", "да", "вкл")


def _env_int(name: str, default: int, minimum: Optional[int] = None, maximum: Optional[int] = None) -> int:
    raw = (os.getenv(name) or "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} должно быть целым числом, получено: {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ConfigError(f"{name} должно быть >= {minimum}, получено: {value}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{name} должно быть <= {maximum}, получено: {value}")
    return value


def _env_float(name: str, default: float, minimum: Optional[float] = None, maximum: Optional[float] = None) -> float:
    raw = (os.getenv(name) or "").strip().replace(",", ".")
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} должно быть числом, получено: {raw!r}") from exc
    if minimum is not None and value < minimum:
        raise ConfigError(f"{name} должно быть >= {minimum}, получено: {value}")
    if maximum is not None and value > maximum:
        raise ConfigError(f"{name} должно быть <= {maximum}, получено: {value}")
    return value


def _resolve_path(raw: str, default_name: str) -> Path:
    value = (raw or "").strip() or default_name
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = PROJECT_ROOT / path
    return path


def normalize_channel_list(value: Any) -> list[str]:
    """Приводит список каналов к нижнему регистру; принимает строку через запятую/переносы или список."""
    if value is None:
        return []
    if isinstance(value, str):
        parts = re.split(r"[,\n;]+", value)
    elif isinstance(value, (list, tuple, set)):
        parts = [str(item) for item in value]
    else:
        parts = [str(value)]

    result: list[str] = []
    for part in parts:
        item = part.strip().lstrip("#").strip().lower()
        if item and item not in result:
            result.append(item)
    return result


@dataclass(frozen=True)
class Settings:
    """Статические настройки, читаются один раз при запуске."""

    discord_token: str
    llm_api_key: str
    llm_base_url: str
    llm_timeout: float
    db_path: Path
    history_keep: int
    admin_password: str
    web_enabled: bool
    web_host: str
    web_port: int
    sync_guild_id: Optional[int]
    log_level: str
    rules_path: Path
    session_days: int


@dataclass
class RuntimeSettings:
    """Настройки, которые можно менять на лету из веб-панели."""

    bot_name: str = "Aero"
    respond_mode: str = "auto"
    auto_moderate: bool = False
    enable_tools: bool = True
    enable_images: bool = True
    allowed_channels: list[str] = field(default_factory=list)
    ignored_channels: list[str] = field(default_factory=list)
    system_prompt_extra: str = ""
    rules_text: str = ""
    llm_model: str = "gpt-4o-mini"
    llm_temperature: float = 0.7
    llm_max_tokens: int = 1200
    history_limit: int = 30
    max_tool_rounds: int = 6

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _as_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in ("1", "true", "yes", "on", "да", "вкл")


def validate_runtime(data: dict[str, Any]) -> RuntimeSettings:
    """Собирает RuntimeSettings из словаря, проверяя диапазоны. Бросает ValueError со списком ошибок."""
    errors: list[str] = []

    def text(key: str, default: str, max_len: int) -> str:
        raw = data.get(key, default)
        if raw is None:
            raw = default
        value = str(raw).strip()
        if len(value) > max_len:
            errors.append(f"Поле «{key}» длиннее {max_len} символов.")
            value = value[:max_len]
        return value

    def integer(key: str, default: int, lo: int, hi: int) -> int:
        raw = data.get(key, default)
        try:
            value = int(str(raw).strip())
        except (TypeError, ValueError):
            errors.append(f"Поле «{key}» должно быть целым числом.")
            return default
        if not lo <= value <= hi:
            errors.append(f"Поле «{key}» должно быть в диапазоне {lo}…{hi}.")
            return max(lo, min(hi, value))
        return value

    def number(key: str, default: float, lo: float, hi: float) -> float:
        raw = data.get(key, default)
        try:
            value = float(str(raw).strip().replace(",", "."))
        except (TypeError, ValueError):
            errors.append(f"Поле «{key}» должно быть числом.")
            return default
        if not lo <= value <= hi:
            errors.append(f"Поле «{key}» должно быть в диапазоне {lo}…{hi}.")
            return max(lo, min(hi, value))
        return value

    bot_name = text("bot_name", "Aero", 40) or "Aero"
    respond_mode = str(data.get("respond_mode", "auto")).strip().lower()
    if respond_mode not in ("auto", "mention"):
        errors.append("Режим ответов должен быть «auto» или «mention».")
        respond_mode = "auto"

    llm_model = text("llm_model", "gpt-4o-mini", 200)
    if not llm_model:
        errors.append("Модель LLM не может быть пустой.")
        llm_model = "gpt-4o-mini"

    cfg = RuntimeSettings(
        bot_name=bot_name,
        respond_mode=respond_mode,
        auto_moderate=_as_bool(data.get("auto_moderate"), False),
        enable_tools=_as_bool(data.get("enable_tools"), True),
        enable_images=_as_bool(data.get("enable_images"), True),
        allowed_channels=normalize_channel_list(data.get("allowed_channels")),
        ignored_channels=normalize_channel_list(data.get("ignored_channels")),
        system_prompt_extra=text("system_prompt_extra", "", 6000),
        rules_text=text("rules_text", "", 12000),
        llm_model=llm_model,
        llm_temperature=number("llm_temperature", 0.7, 0.0, 2.0),
        llm_max_tokens=integer("llm_max_tokens", 1200, 64, 32768),
        history_limit=integer("history_limit", 30, 4, 200),
        max_tool_rounds=integer("max_tool_rounds", 6, 1, 12),
    )
    if errors:
        raise ValueError(" ".join(errors))
    return cfg


def load_settings() -> tuple[Settings, RuntimeSettings]:
    """Читает .env и окружение, возвращает статические настройки и дефолты изменяемых."""
    load_dotenv(PROJECT_ROOT / ".env")

    token = (os.getenv("DISCORD_TOKEN") or "").strip()
    if not token:
        raise ConfigError(
            "DISCORD_TOKEN не задан. Скопируй .env.example в .env и укажи токен бота."
        )

    base_url = (os.getenv("LLM_BASE_URL") or "https://api.openai.com/v1").strip().rstrip("/")
    if not base_url:
        base_url = "https://api.openai.com/v1"

    sync_raw = (os.getenv("SYNC_GUILD_ID") or "").strip()
    sync_guild_id: Optional[int] = None
    if sync_raw:
        try:
            sync_guild_id = int(sync_raw)
        except ValueError as exc:
            raise ConfigError("SYNC_GUILD_ID должен быть числом (ID сервера) или пустым.") from exc

    rules_path = _resolve_path(os.getenv("RULES_PATH", ""), "rules.md")
    rules_text = ""
    if rules_path.is_file():
        try:
            rules_text = rules_path.read_text(encoding="utf-8").strip()
        except OSError as exc:
            log.warning("Не удалось прочитать %s: %s", rules_path, exc)

    settings = Settings(
        discord_token=token,
        llm_api_key=(os.getenv("LLM_API_KEY") or "").strip(),
        llm_base_url=base_url,
        llm_timeout=_env_float("LLM_TIMEOUT", 120.0, 5.0, 600.0),
        db_path=_resolve_path(os.getenv("DB_PATH", ""), "bot_memory.sqlite3"),
        history_keep=_env_int("HISTORY_KEEP", 300, 50, 5000),
        admin_password=(os.getenv("ADMIN_PASSWORD") or "").strip(),
        web_enabled=_env_bool("WEB_ENABLED", True),
        web_host=(os.getenv("WEB_HOST") or "127.0.0.1").strip() or "127.0.0.1",
        web_port=_env_int("WEB_PORT", 8080, 1, 65535),
        sync_guild_id=sync_guild_id,
        log_level=(os.getenv("LOG_LEVEL") or "INFO").strip().upper() or "INFO",
        rules_path=rules_path,
        session_days=_env_int("SESSION_DAYS", 7, 1, 90),
    )

    runtime = validate_runtime(
        {
            "bot_name": os.getenv("BOT_NAME", "Aero"),
            "respond_mode": os.getenv("RESPOND_MODE", "auto"),
            "auto_moderate": _env_bool("AUTO_MODERATE", False),
            "enable_tools": _env_bool("ENABLE_TOOLS", True),
            "enable_images": _env_bool("ENABLE_IMAGES", True),
            "allowed_channels": os.getenv("ALLOWED_CHANNELS", ""),
            "ignored_channels": os.getenv("IGNORED_CHANNELS", ""),
            "system_prompt_extra": os.getenv("SYSTEM_PROMPT_EXTRA", ""),
            "rules_text": rules_text,
            "llm_model": os.getenv("LLM_MODEL", "gpt-4o-mini"),
            "llm_temperature": _env_float("LLM_TEMPERATURE", 0.7, 0.0, 2.0),
            "llm_max_tokens": _env_int("LLM_MAX_TOKENS", 1200, 64, 32768),
            "history_limit": _env_int("HISTORY_LIMIT", 30, 4, 200),
            "max_tool_rounds": _env_int("MAX_TOOL_ROUNDS", 6, 1, 12),
        }
    )
    return settings, runtime


class SettingsStore:
    """Хранит изменяемые настройки в SQLite (kv) поверх дефолтов из окружения."""

    KV_KEY = "runtime_settings"

    def __init__(self, memory: Any, defaults: RuntimeSettings):
        self._memory = memory
        self._defaults = defaults
        self._current = defaults
        saved = memory.get_kv(self.KV_KEY)
        if isinstance(saved, dict):
            merged = defaults.to_dict()
            merged.update({k: v for k, v in saved.items() if k in merged})
            try:
                self._current = validate_runtime(merged)
            except ValueError as exc:
                log.warning("Сохранённые настройки некорректны (%s), использую значения по умолчанию.", exc)

    def get(self) -> RuntimeSettings:
        return self._current

    @property
    def defaults(self) -> RuntimeSettings:
        return self._defaults

    def save(self, patch: dict[str, Any]) -> RuntimeSettings:
        merged = self._current.to_dict()
        merged.update({k: v for k, v in patch.items() if k in merged})
        cfg = validate_runtime(merged)
        self._memory.set_kv(self.KV_KEY, cfg.to_dict())
        self._current = cfg
        return cfg

    def reset(self) -> RuntimeSettings:
        self._memory.delete_kv(self.KV_KEY)
        self._current = self._defaults
        return self._current
