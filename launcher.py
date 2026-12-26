"""Aero Launcher: графический установщик и панель запуска ИИ-бота для Discord (tkinter)."""

from __future__ import annotations

import os
import queue
import subprocess
import sys
import threading
import time
import traceback
import webbrowser
from pathlib import Path
from typing import Any, Optional

import tkinter as tk
from tkinter import filedialog, messagebox

from launcher_core import (
    APP_TITLE,
    APP_VERSION,
    DEFAULTS,
    PROVIDERS,
    build_env_text,
    check_discord_token,
    check_llm,
    read_env_file,
)
from launcher_ui import (
    ACCENT,
    ACCENT_2,
    ACCENT_HOVER,
    AMBER,
    BG,
    BORDER,
    CYAN,
    FIELD,
    FONT,
    FONT_MONO,
    FONT_SEMI,
    GREEN,
    GREEN_BRIGHT,
    MUTED,
    MUTED_DIM,
    ROSE,
    ROSE_BRIGHT,
    SIDEBAR,
    SURFACE,
    SURFACE_2,
    SURFACE_3,
    TEXT,
    Card,
    GradientHeader,
    NavButton,
    PillButton,
    RoundedEntry,
    RoundedText,
    ScrollFrame,
    Segmented,
    SlimScrollbar,
    Stepper,
    Toggle,
    draw_gradient_rect,
    field_label,
    hint_label,
    mask_corner,
    mix,
    section_title,
)

WRAP = 640

SECTION_META: dict[str, tuple[str, str]] = {
    "connection": ("Подключение", "Токен Discord-бота и доступ к веб-панели администратора."),
    "model": ("ИИ-модель", "Провайдер, ключ API и параметры генерации ответов."),
    "behavior": ("Поведение", "Режим ответов, автономная модерация, каналы и память."),
    "install": ("Установка", "Проверка окружения, установка зависимостей и тесты ключей."),
    "log": ("Журнал", "Вывод бота, установка зависимостей и результаты проверок."),
}

NAV_ITEMS = [
    ("01", "Подключение", "connection"),
    ("02", "ИИ-модель", "model"),
    ("03", "Поведение", "behavior"),
    ("04", "Установка", "install"),
    ("05", "Журнал", "log"),
]

CHECK_ICONS = {"ok": "✓", "warn": "!", "error": "✕", "pending": "…", "idle": "○", "muted": "·"}
STATE_COLORS = {
    "ok": GREEN_BRIGHT,
    "warn": AMBER,
    "error": ROSE_BRIGHT,
    "pending": CYAN,
    "idle": MUTED_DIM,
    "muted": MUTED,
}


class ValidationError(Exception):
    def __init__(self, section: str, message: str):
        super().__init__(message)
        self.section = section
        self.message = message


def _to_bool(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on", "да", "вкл")


class AeroLauncher(tk.Tk):
    # ------------------------------------------------------------------ init

    def __init__(self, base_dir: Optional[Path] = None):
        super().__init__()
        self.base_dir = Path(base_dir).resolve() if base_dir is not None else Path(__file__).resolve().parent
        self.env_path = self.base_dir / ".env"
        self.venv_dir = self.base_dir / ".venv"

        self.events: queue.Queue = queue.Queue()
        self.proc: Optional[subprocess.Popen] = None
        self._checking_deps = False
        self._installing = False
        self._stopping = False
        self._closing = False
        self._running = False
        self._deps_state: Optional[bool] = None
        self._after_poll: Optional[str] = None
        self._after_env: Optional[str] = None
        self._loading = False
        self._dirty = False
        self._active = "connection"
        self._env_existing: dict[str, str] = {}

        self.vars: dict[str, tk.Variable] = {}
        self._sections: dict[str, tk.Frame] = {}
        self._nav_buttons: dict[str, NavButton] = {}
        self._provider_buttons: dict[str, PillButton] = {}
        self._check_labels: dict[str, list[tk.Label]] = {"token": [], "llm": []}
        self._check_buttons: dict[str, list[PillButton]] = {"token": [], "llm": []}
        self._check_state: dict[str, tuple[str, str]] = {
            "token": ("idle", "Проверка ещё не выполнялась."),
            "llm": ("idle", "Проверка ещё не выполнялась."),
        }

        self._setup_window()
        self._create_vars()
        self._build_ui()
        self._bind_tracking()
        self._load_env()
        self._show_section("connection")
        self._set_check_status("token", "idle", self._check_state["token"][1])
        self._set_check_status("llm", "idle", self._check_state["llm"][1])
        self._set_running(False)
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._after_poll = self.after(100, self._poll_events)
        self._after_env = self.after(450, self._check_environment)
        self._refresh_env_status()

    def _setup_window(self) -> None:
        self.title(f"{APP_TITLE} — ИИ-бот для Discord")
        self.configure(bg=BG)
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        width = min(1150, max(940, sw - 60))
        height = min(800, max(620, sh - 110))
        x = max(20, (sw - width) // 2)
        y = max(20, (sh - height) // 2 - 20)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.minsize(min(1000, width), min(660, height))
        self.grid_columnconfigure(0, minsize=236, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

    def _create_vars(self) -> None:
        def sv(key: str) -> tk.StringVar:
            return tk.StringVar(value=DEFAULTS[key])

        def bv(key: str) -> tk.BooleanVar:
            return tk.BooleanVar(value=_to_bool(DEFAULTS[key]))

        self.vars = {
            "DISCORD_TOKEN": sv("DISCORD_TOKEN"),
            "SYNC_GUILD_ID": sv("SYNC_GUILD_ID"),
            "LLM_API_KEY": sv("LLM_API_KEY"),
            "LLM_BASE_URL": sv("LLM_BASE_URL"),
            "LLM_MODEL": sv("LLM_MODEL"),
            "LLM_TIMEOUT": sv("LLM_TIMEOUT"),
            "LLM_TEMPERATURE": sv("LLM_TEMPERATURE"),
            "LLM_MAX_TOKENS": sv("LLM_MAX_TOKENS"),
            "BOT_NAME": sv("BOT_NAME"),
            "RESPOND_MODE": sv("RESPOND_MODE"),
            "AUTO_MODERATE": bv("AUTO_MODERATE"),
            "ENABLE_TOOLS": bv("ENABLE_TOOLS"),
            "ENABLE_IMAGES": bv("ENABLE_IMAGES"),
            "ALLOWED_CHANNELS": sv("ALLOWED_CHANNELS"),
            "IGNORED_CHANNELS": sv("IGNORED_CHANNELS"),
            "HISTORY_LIMIT": sv("HISTORY_LIMIT"),
            "MAX_TOOL_ROUNDS": sv("MAX_TOOL_ROUNDS"),
            "SYSTEM_PROMPT_EXTRA": sv("SYSTEM_PROMPT_EXTRA"),
            "WEB_ENABLED": bv("WEB_ENABLED"),
            "WEB_HOST": sv("WEB_HOST"),
            "WEB_PORT": sv("WEB_PORT"),
            "ADMIN_PASSWORD": sv("ADMIN_PASSWORD"),
            "SESSION_DAYS": sv("SESSION_DAYS"),
        }

    # ------------------------------------------------------------------ UI: каркас

    def _build_ui(self) -> None:
        self._build_sidebar()
        self._build_main()

    def _build_sidebar(self) -> None:
        side = tk.Frame(self, bg=SIDEBAR, width=236)
        side.grid(row=0, column=0, sticky="nsew")
        side.pack_propagate(False)
        side.grid_propagate(False)

        brand = tk.Frame(side, bg=SIDEBAR)
        brand.pack(fill="x", padx=18, pady=(24, 18))
        logo = tk.Canvas(brand, width=50, height=50, bg=SIDEBAR, highlightthickness=0, bd=0)
        logo.pack(side="left")
        self._draw_logo(logo)
        brand_text = tk.Frame(brand, bg=SIDEBAR)
        brand_text.pack(side="left", padx=(12, 0))
        tk.Label(brand_text, text="Aero", bg=SIDEBAR, fg="#ffffff", font=(FONT_SEMI, 17)).pack(anchor="w")
        tk.Label(brand_text, text="launcher · control deck", bg=SIDEBAR, fg=MUTED_DIM, font=(FONT, 8)).pack(anchor="w")

        tk.Label(
            side, text="НАВИГАЦИЯ", bg=SIDEBAR, fg=MUTED_DIM, font=(FONT_SEMI, 8), anchor="w"
        ).pack(fill="x", padx=24, pady=(6, 8))

        for number, label, key in NAV_ITEMS:
            btn = NavButton(side, number=number, text=label, command=lambda k=key: self._show_section(k), bg=SIDEBAR)
            btn.pack(fill="x", padx=12, pady=2)
            self._nav_buttons[key] = btn

        bottom = tk.Frame(side, bg=SIDEBAR)
        bottom.pack(side="bottom", fill="x", padx=22, pady=20)
        self.save_state_label = tk.Label(
            bottom, text="● Сохранено", bg=SIDEBAR, fg=GREEN_BRIGHT, font=(FONT_SEMI, 9), anchor="w"
        )
        self.save_state_label.pack(fill="x")
        tk.Label(
            bottom, text=f"версия {APP_VERSION} · локальный запуск", bg=SIDEBAR, fg=MUTED_DIM, font=(FONT, 8), anchor="w"
        ).pack(fill="x", pady=(4, 0))

    @staticmethod
    def _draw_logo(canvas: tk.Canvas) -> None:
        w = h = 50
        r = 14
        # вертикальный градиент
        for y in range(h):
            color = mix(ACCENT, ACCENT_2, y / (h - 1))
            canvas.create_line(0, y, w, y, fill=color)
        mask_corner(canvas, "nw", w, h, r, SIDEBAR)
        mask_corner(canvas, "ne", w, h, r, SIDEBAR)
        mask_corner(canvas, "sw", w, h, r, SIDEBAR)
        mask_corner(canvas, "se", w, h, r, SIDEBAR)
        canvas.create_text(w / 2, h / 2 - 1, text="✦", fill="#ffffff", font=(FONT_SEMI, 19))

    def _build_main(self) -> None:
        main = tk.Frame(self, bg=BG)
        main.grid(row=0, column=1, sticky="nsew")

        self.header = GradientHeader(
            main, height=108, title=APP_TITLE, subtitle="Настройка, установка и запуск ИИ-бота для Discord"
        )
        self.header.pack(fill="x", padx=28, pady=(24, 12))

        titles = tk.Frame(main, bg=BG)
        titles.pack(fill="x", padx=32, pady=(2, 12))
        self.section_title = tk.Label(titles, text="", bg=BG, fg="#ffffff", font=(FONT_SEMI, 16), anchor="w")
        self.section_title.pack(fill="x")
        self.section_sub = tk.Label(titles, text="", bg=BG, fg=MUTED, font=(FONT, 9), anchor="w")
        self.section_sub.pack(fill="x", pady=(2, 0))

        self._build_dock(main)

        self.content = tk.Frame(main, bg=BG)
        self.content.pack(fill="both", expand=True)
        self._build_sections()

    def _build_dock(self, parent: tk.Frame) -> None:
        card = Card(parent, bg=BG, padding=14)
        card.pack(side="bottom", fill="x", padx=28, pady=(10, 22))
        body = card.body

        self.dock_link = tk.Label(body, text="", bg=SURFACE, fg=MUTED_DIM, font=(FONT_MONO, 8), anchor="e")
        self.dock_link.pack(side="right", padx=(8, 2))

        self.btn_save = PillButton(
            body, "Сохранить", self._save, bg=SURFACE, fill=SURFACE_2, hover=SURFACE_3,
            fg=TEXT, outline=BORDER, height=44, width=118,
        )
        self.btn_save.pack(side="left")
        self.btn_start = PillButton(
            body, "Запустить бота", self._start_bot, bg=SURFACE, fill=GREEN, hover=GREEN_BRIGHT,
            fg="#042416", height=44, width=186, icon="▶", font=(FONT_SEMI, 11),
        )
        self.btn_start.pack(side="left", padx=(10, 0))
        self.btn_stop = PillButton(
            body, "Остановить", self._stop_bot, bg=SURFACE, fill=ROSE, hover=ROSE_BRIGHT,
            fg="#ffffff", height=44, width=148, icon="■",
        )
        self.btn_stop.pack(side="left", padx=(10, 0))
        self.btn_open = PillButton(
            body, "Открыть панель", self._open_panel, bg=SURFACE, fill=ACCENT, hover=ACCENT_HOVER,
            fg="#ffffff", height=44, width=152, font=(FONT_SEMI, 9),
        )
        self.btn_open.pack(side="left", padx=(10, 0))

    def _build_sections(self) -> None:
        for key in ("connection", "model", "behavior", "install"):
            scroll = ScrollFrame(self.content, bg=BG)
            self._sections[key] = scroll
            builder = getattr(self, f"_build_{key}")
            builder(scroll.inner)

        log_frame = tk.Frame(self.content, bg=BG)
        self._sections["log"] = log_frame
        self._build_log(log_frame)

    def _new_card(self, parent: tk.Frame, *, card_bg: str = SURFACE, pady: tuple[int, int] = (0, 14)) -> tk.Frame:
        card = Card(parent, bg=BG, card_bg=card_bg, padding=20)
        card.pack(fill="x", padx=(30, 16), pady=pady)
        return card.body

    def _toggle_row(self, parent: tk.Frame, title: str, description: str, variable: tk.BooleanVar) -> tk.Frame:
        row = tk.Frame(parent, bg=SURFACE)
        left = tk.Frame(row, bg=SURFACE)
        left.pack(side="left", fill="x", expand=True)
        tk.Label(left, text=title, bg=SURFACE, fg=TEXT, font=(FONT_SEMI, 10), anchor="w").pack(fill="x")
        tk.Label(
            left, text=description, bg=SURFACE, fg=MUTED, font=(FONT, 9), anchor="w", justify="left", wraplength=WRAP
        ).pack(fill="x", pady=(2, 0))
        Toggle(row, bg=SURFACE, variable=variable).pack(side="right", padx=(14, 0))
        return row

    def _make_secret_button(self, parent: tk.Frame, entry: RoundedEntry) -> PillButton:
        def toggle() -> None:
            hidden = bool(entry.entry.cget("show"))
            entry.entry.configure(show="" if hidden else "•")
            btn.set_text("Скрыть" if hidden else "Показать")

        btn = PillButton(
            parent, "Показать", toggle, bg=SURFACE, fill=SURFACE_2, hover=SURFACE_3,
            fg="#c7d2ea", outline=BORDER, width=96, height=42, radius=12, font=(FONT_SEMI, 9), padx=0,
        )
        return btn

    def _make_status_label(self, parent: tk.Frame, kind: str) -> tk.Label:
        lbl = tk.Label(parent, text="", bg=SURFACE, fg=MUTED, font=(FONT, 9), anchor="w", justify="left", wraplength=WRAP)
        self._check_labels[kind].append(lbl)
        return lbl

    def _secondary_button(
        self, parent: tk.Misc, text: str, command, *, height: int = 38, width: Optional[int] = None, font_size: int = 9
    ) -> PillButton:
        return PillButton(
            parent, text, command, bg=SURFACE, fill=SURFACE_2, hover=SURFACE_3,
            fg=TEXT, outline=BORDER, height=height, width=width, font=(FONT_SEMI, font_size),
        )

    # ------------------------------------------------------------------ вкладка: подключение

    def _build_connection(self, parent: tk.Frame) -> None:
        body = self._new_card(parent)
        section_title(body, "01", "Discord", hint="developer portal").pack(fill="x", pady=(0, 14))
        field_label(body, "Токен бота  ·  DISCORD_TOKEN").pack(fill="x", pady=(0, 6))
        row = tk.Frame(body, bg=SURFACE)
        row.pack(fill="x")
        self.token_entry = RoundedEntry(
            row, bg=SURFACE, textvariable=self.vars["DISCORD_TOKEN"], show="•", mono=True
        )
        self.token_entry.pack(side="left", fill="x", expand=True)
        self._make_secret_button(row, self.token_entry).pack(side="left", padx=(8, 0))
        hint_label(
            body,
            "Developer Portal → приложение → Bot → Reset Token. Токен сохраняется только в локальный .env.",
        ).pack(fill="x", pady=(6, 12))

        buttons = tk.Frame(body, bg=SURFACE)
        buttons.pack(fill="x", pady=(0, 6))
        btn_check = self._secondary_button(buttons, "Проверить токен", self._run_token_check)
        btn_check.pack(side="left")
        self._check_buttons["token"].append(btn_check)
        self._secondary_button(
            buttons, "Открыть Developer Portal", lambda: webbrowser.open("https://discord.com/developers/applications")
        ).pack(side="left", padx=(8, 0))
        self._make_status_label(body, "token").pack(fill="x", pady=(4, 14))

        field_label(body, "ID сервера для slash-команд  ·  SYNC_GUILD_ID").pack(fill="x", pady=(0, 6))
        RoundedEntry(body, bg=SURFACE, textvariable=self.vars["SYNC_GUILD_ID"], mono=True).pack(fill="x")
        hint_label(
            body,
            "Необязательно. С ID сервера команды /ask, /reset и /status появятся сразу, без него — в течение часа.",
        ).pack(fill="x", pady=(6, 0))

        body = self._new_card(parent)
        section_title(body, "02", "Веб-панель администратора", hint="localhost").pack(fill="x", pady=(0, 12))
        self._toggle_row(
            body, "Включить веб-панель",
            "Локальный веб-интерфейс: настройки на лету, память каналов, журнал действий и рассылка.",
            self.vars["WEB_ENABLED"],
        ).pack(fill="x", pady=(0, 14))

        grid = tk.Frame(body, bg=SURFACE)
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=3)
        col0 = tk.Frame(grid, bg=SURFACE)
        col0.grid(row=0, column=0, sticky="ew", padx=(0, 14))
        field_label(col0, "Адрес  ·  WEB_HOST").pack(fill="x", pady=(0, 6))
        RoundedEntry(col0, bg=SURFACE, textvariable=self.vars["WEB_HOST"], mono=True).pack(fill="x")
        col1 = tk.Frame(grid, bg=SURFACE)
        col1.grid(row=0, column=1, sticky="w", padx=(0, 14))
        field_label(col1, "Порт  ·  WEB_PORT").pack(fill="x", pady=(0, 6))
        Stepper(col1, bg=SURFACE, variable=self.vars["WEB_PORT"], minimum=1, maximum=65535, step=1, width=78).pack(anchor="w")
        col2 = tk.Frame(grid, bg=SURFACE)
        col2.grid(row=0, column=2, sticky="w")
        field_label(col2, "Сессия, дней").pack(fill="x", pady=(0, 6))
        Stepper(col2, bg=SURFACE, variable=self.vars["SESSION_DAYS"], minimum=1, maximum=90, step=1, width=62).pack(anchor="w")

        field_label(body, "Пароль администратора  ·  ADMIN_PASSWORD").pack(fill="x", pady=(16, 6))
        row = tk.Frame(body, bg=SURFACE)
        row.pack(fill="x")
        self.admin_entry = RoundedEntry(row, bg=SURFACE, textvariable=self.vars["ADMIN_PASSWORD"], show="•")
        self.admin_entry.pack(side="left", fill="x", expand=True)
        self._make_secret_button(row, self.admin_entry).pack(side="left", padx=(8, 0))
        hint_label(
            body,
            "Нужен для входа в веб-панель. Если панель включена, без пароля бот не запустится; "
            "адрес панели — http://WEB_HOST:WEB_PORT.",
        ).pack(fill="x", pady=(6, 0))

    # ------------------------------------------------------------------ вкладка: ИИ-модель

    def _build_model(self, parent: tk.Frame) -> None:
        body = self._new_card(parent)
        section_title(body, "01", "Провайдер", hint="OpenAI-совместимый API").pack(fill="x", pady=(0, 12))
        chips = tk.Frame(body, bg=SURFACE)
        chips.pack(fill="x", pady=(0, 14))
        for preset in PROVIDERS:
            btn = PillButton(
                chips, preset["label"], lambda pid=preset["id"]: self._apply_provider(pid), bg=SURFACE,
                fill=SURFACE_2, hover=SURFACE_3, fg="#a9b6d3", outline=BORDER,
                height=36, radius=10, font=(FONT_SEMI, 9), padx=14,
            )
            btn.pack(side="left", padx=(0, 8))
            self._provider_buttons[preset["id"]] = btn

        field_label(body, "API-ключ  ·  LLM_API_KEY").pack(fill="x", pady=(0, 6))
        row = tk.Frame(body, bg=SURFACE)
        row.pack(fill="x")
        self.llm_key_entry = RoundedEntry(row, bg=SURFACE, textvariable=self.vars["LLM_API_KEY"], show="•", mono=True)
        self.llm_key_entry.pack(side="left", fill="x", expand=True)
        self._make_secret_button(row, self.llm_key_entry).pack(side="left", padx=(8, 0))
        hint_label(
            body,
            "Для Ollama и LM Studio подойдёт ключ «ollama» / «lm-studio» или пустое значение. "
            "Ключ хранится только в локальном .env.",
        ).pack(fill="x", pady=(6, 12))

        field_label(body, "Base URL  ·  LLM_BASE_URL").pack(fill="x", pady=(0, 6))
        RoundedEntry(body, bg=SURFACE, textvariable=self.vars["LLM_BASE_URL"], mono=True).pack(fill="x")
        hint_label(body, "Например: https://api.openai.com/v1 или http://127.0.0.1:11434/v1 для Ollama.").pack(
            fill="x", pady=(6, 12)
        )

        field_label(body, "Модель  ·  LLM_MODEL").pack(fill="x", pady=(0, 6))
        RoundedEntry(body, bg=SURFACE, textvariable=self.vars["LLM_MODEL"], mono=True).pack(fill="x")
        hint_label(
            body,
            "Если включены инструменты, модель должна поддерживать function calling (tools). "
            "Точное имя модели смотри у провайдера.",
        ).pack(fill="x", pady=(6, 12))

        buttons = tk.Frame(body, bg=SURFACE)
        buttons.pack(fill="x", pady=(0, 6))
        btn_check = self._secondary_button(buttons, "Проверить подключение", self._run_llm_check)
        btn_check.pack(side="left")
        self._check_buttons["llm"].append(btn_check)
        self._secondary_button(buttons, "Получить API-ключ", self._open_key_url).pack(side="left", padx=(8, 0))
        self._make_status_label(body, "llm").pack(fill="x", pady=(4, 0))

        body = self._new_card(parent)
        section_title(body, "02", "Параметры генерации").pack(fill="x", pady=(0, 14))
        grid = tk.Frame(body, bg=SURFACE)
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=1, uniform="params")
        grid.grid_columnconfigure(1, weight=1, uniform="params")
        left = tk.Frame(grid, bg=SURFACE)
        left.grid(row=0, column=0, sticky="nw", padx=(0, 14))
        field_label(left, "Температура  ·  0–2").pack(fill="x", pady=(0, 6))
        Stepper(left, bg=SURFACE, variable=self.vars["LLM_TEMPERATURE"], minimum=0, maximum=2, step=0.1, decimals=1, width=84).pack(anchor="w")
        hint_label(left, "Меньше — строже и стабильнее, больше — свободнее и креативнее.").pack(fill="x", pady=(6, 0))
        right = tk.Frame(grid, bg=SURFACE)
        right.grid(row=0, column=1, sticky="nw")
        field_label(right, "Лимит ответа, токенов  ·  64–32768").pack(fill="x", pady=(0, 6))
        Stepper(right, bg=SURFACE, variable=self.vars["LLM_MAX_TOKENS"], minimum=64, maximum=32768, step=100, width=92).pack(anchor="w")
        hint_label(right, "Для чата обычно достаточно 1200–2000 токенов.").pack(fill="x", pady=(6, 0))

        row = tk.Frame(body, bg=SURFACE)
        row.pack(fill="x", pady=(14, 0))
        field_label(row, "Таймаут запроса, сек  ·  5–600").pack(fill="x", pady=(0, 6))
        Stepper(row, bg=SURFACE, variable=self.vars["LLM_TIMEOUT"], minimum=5, maximum=600, step=5, width=84).pack(anchor="w")
        hint_label(row, "Для локальных моделей на своём ПК ставь 180–300 секунд.").pack(fill="x", pady=(6, 0))

        body = self._new_card(parent)
        section_title(body, "03", "Возможности модели").pack(fill="x", pady=(0, 14))
        self._toggle_row(
            body, "Инструменты (function calling)",
            "Бот сможет выполнять действия: модерация, каналы, роли. Нужна модель с поддержкой tools; "
            "если её нет — выключи, и останется обычный чат.",
            self.vars["ENABLE_TOOLS"],
        ).pack(fill="x", pady=(0, 10))
        self._toggle_row(
            body, "Анализ изображений",
            "Картинки из вложений пользователей передаются в модель. Нужна vision-модель.",
            self.vars["ENABLE_IMAGES"],
        ).pack(fill="x")

    # ------------------------------------------------------------------ вкладка: поведение

    def _build_behavior(self, parent: tk.Frame) -> None:
        body = self._new_card(parent)
        section_title(body, "01", "Характер и стиль").pack(fill="x", pady=(0, 14))
        grid = tk.Frame(body, bg=SURFACE)
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=1, uniform="beh")
        grid.grid_columnconfigure(1, weight=1, uniform="beh")
        left = tk.Frame(grid, bg=SURFACE)
        left.grid(row=0, column=0, sticky="nw", padx=(0, 14))
        field_label(left, "Имя бота  ·  BOT_NAME").pack(fill="x", pady=(0, 6))
        RoundedEntry(left, bg=SURFACE, textvariable=self.vars["BOT_NAME"]).pack(fill="x")
        right = tk.Frame(grid, bg=SURFACE)
        right.grid(row=0, column=1, sticky="nw")
        field_label(right, "Режим ответов  ·  RESPOND_MODE").pack(fill="x", pady=(0, 6))
        Segmented(
            right, bg=SURFACE, variable=self.vars["RESPOND_MODE"],
            options=[("auto", "Авто — все сообщения"), ("mention", "По упоминанию")],
        ).pack(anchor="w")
        hint_label(
            body,
            "Авто — отвечает на каждое сообщение в разрешённых каналах. По упоминанию — только когда бота "
            "упомянули через @ или ответили на его сообщение.",
        ).pack(fill="x", pady=(8, 14))

        self._toggle_row(
            body, "Автономная модерация",
            "ИИ сам наказывает автора сообщения за нарушение правил сервера: удаляет сообщение, выдаёт "
            "тайм-аут, кикает или банит. Действует только против автора текущего сообщения.",
            self.vars["AUTO_MODERATE"],
        ).pack(fill="x", pady=(0, 14))

        field_label(body, "Дополнительные инструкции для ИИ  ·  SYSTEM_PROMPT_EXTRA").pack(fill="x", pady=(0, 6))
        self.prompt_editor = RoundedText(body, bg=SURFACE, height=104)
        self.prompt_editor.pack(fill="x")
        hint_label(
            body,
            "Характер, стиль общения, особые запреты. Правила сервера и остальные настройки меняются "
            "в веб-панели администратора.",
        ).pack(fill="x", pady=(6, 0))

        body = self._new_card(parent)
        section_title(body, "02", "Каналы").pack(fill="x", pady=(0, 14))
        field_label(body, "Разрешённые каналы  ·  ALLOWED_CHANNELS").pack(fill="x", pady=(0, 6))
        RoundedEntry(body, bg=SURFACE, textvariable=self.vars["ALLOWED_CHANNELS"]).pack(fill="x")
        hint_label(
            body, "ID или названия каналов/категорий через запятую. Пусто — все каналы, куда есть доступ у бота."
        ).pack(fill="x", pady=(6, 14))
        field_label(body, "Игнорируемые каналы  ·  IGNORED_CHANNELS").pack(fill="x", pady=(0, 6))
        RoundedEntry(body, bg=SURFACE, textvariable=self.vars["IGNORED_CHANNELS"]).pack(fill="x")
        hint_label(body, "ID или названия через запятую. Игнорирование важнее разрешения.").pack(fill="x", pady=(6, 0))

        body = self._new_card(parent)
        section_title(body, "03", "Память и лимиты").pack(fill="x", pady=(0, 14))
        grid = tk.Frame(body, bg=SURFACE)
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=1, uniform="lim")
        grid.grid_columnconfigure(1, weight=1, uniform="lim")
        left = tk.Frame(grid, bg=SURFACE)
        left.grid(row=0, column=0, sticky="nw", padx=(0, 14))
        field_label(left, "История в промпте, сообщений  ·  4–200").pack(fill="x", pady=(0, 6))
        Stepper(left, bg=SURFACE, variable=self.vars["HISTORY_LIMIT"], minimum=4, maximum=200, step=1, width=78).pack(anchor="w")
        hint_label(left, "Сколько последних сообщений канала видит модель.").pack(fill="x", pady=(6, 0))
        right = tk.Frame(grid, bg=SURFACE)
        right.grid(row=0, column=1, sticky="nw")
        field_label(right, "Раундов инструментов  ·  1–12").pack(fill="x", pady=(0, 6))
        Stepper(right, bg=SURFACE, variable=self.vars["MAX_TOOL_ROUNDS"], minimum=1, maximum=12, step=1, width=78).pack(anchor="w")
        hint_label(right, "Максимум цепочек «вызов → результат» за один ответ.").pack(fill="x", pady=(6, 0))

    # ------------------------------------------------------------------ вкладка: установка

    def _build_install(self, parent: tk.Frame) -> None:
        body = self._new_card(parent)
        section_title(body, "01", "Окружение", hint="Python · pip · зависимости").pack(fill="x", pady=(0, 12))
        grid = tk.Frame(body, bg=SURFACE)
        grid.pack(fill="x")
        grid.grid_columnconfigure(0, weight=1, minsize=270)
        self.env_labels: dict[str, tk.Label] = {}
        rows = [
            ("python", "Python", "…"),
            ("pip", "pip", "…"),
            ("venv", "Виртуальное окружение .venv", "…"),
            ("deps", "Библиотеки discord.py и aiohttp", "…"),
        ]
        for index, (key, title, initial) in enumerate(rows):
            tk.Label(grid, text=title, bg=SURFACE, fg="#c7d2ea", font=(FONT, 10), anchor="w").grid(
                row=index, column=0, sticky="w", pady=5
            )
            label = tk.Label(grid, text=initial, bg=SURFACE, fg=MUTED, font=(FONT_SEMI, 9), anchor="e")
            label.grid(row=index, column=1, sticky="e", pady=5)
            self.env_labels[key] = label

        buttons = tk.Frame(body, bg=SURFACE)
        buttons.pack(fill="x", pady=(14, 8))
        self.btn_check_env = self._secondary_button(buttons, "Проверить окружение", self._check_environment)
        self.btn_check_env.pack(side="left")
        self.btn_install = PillButton(
            buttons, "Установить зависимости", self._install_deps, bg=SURFACE, fill=ACCENT,
            hover=ACCENT_HOVER, fg="#ffffff", height=38, width=214, radius=12, font=(FONT_SEMI, 9),
        )
        self.btn_install.pack(side="left", padx=(8, 0))
        hint_label(
            body,
            "Установка создаёт локальное окружение .venv в папке бота и ставит туда discord.py и aiohttp. "
            "Системный Python при этом не меняется.",
        ).pack(fill="x")

        body = self._new_card(parent)
        section_title(body, "02", "Проверка ключей", hint="Discord · LLM API").pack(fill="x", pady=(0, 10))
        token_row = tk.Frame(body, bg=SURFACE)
        token_row.pack(fill="x", pady=(0, 6))
        tk.Label(token_row, text="Токен Discord", bg=SURFACE, fg=TEXT, font=(FONT_SEMI, 10), anchor="w").pack(
            side="left"
        )
        self.check_token_button = self._secondary_button(token_row, "Проверить", self._run_token_check, height=34)
        self.check_token_button.pack(side="right")
        self.token_status_label = self._make_status_label(body, "token")
        self.token_status_label.pack(fill="x", pady=(0, 12))

        llm_row = tk.Frame(body, bg=SURFACE)
        llm_row.pack(fill="x", pady=(0, 6))
        tk.Label(llm_row, text="Подключение к ИИ", bg=SURFACE, fg=TEXT, font=(FONT_SEMI, 10), anchor="w").pack(
            side="left"
        )
        self.check_llm_button = self._secondary_button(llm_row, "Проверить", self._run_llm_check, height=34)
        self.check_llm_button.pack(side="right")
        self.llm_status_label = self._make_status_label(body, "llm")
        self.llm_status_label.pack(fill="x", pady=(0, 12))

        actions = tk.Frame(body, bg=SURFACE)
        actions.pack(fill="x")
        self.btn_check_all = PillButton(
            actions, "Проверить всё", self._run_all_checks, bg=SURFACE, fill=SURFACE_2, hover=SURFACE_3,
            fg=TEXT, outline=BORDER, height=38, width=160, radius=12, font=(FONT_SEMI, 9),
        )
        self.btn_check_all.pack(side="left")
        self._secondary_button(actions, "Сохранить .env", lambda: self._save(show_message=True)).pack(
            side="left", padx=(8, 0)
        )

        body = self._new_card(parent)
        section_title(body, "03", "Готовность к запуску", hint="чек-лист").pack(fill="x", pady=(0, 10))
        self.readiness_label = tk.Label(
            body, text="", bg=SURFACE, fg="#b9c5e0", font=(FONT, 9), anchor="w", justify="left", wraplength=WRAP
        )
        self.readiness_label.pack(fill="x")
        hint_label(
            body,
            "После сохранения настроек нажми «Запустить бота» в нижней панели. Пока бот работает, "
            "его вывод и ошибки идут во вкладку «Журнал».",
        ).pack(fill="x", pady=(10, 0))

    # ------------------------------------------------------------------ вкладка: журнал

    def _build_log(self, parent: tk.Frame) -> None:
        card = Card(parent, bg=BG, padding=16)
        card.pack(fill="both", expand=True, padx=(30, 16), pady=(0, 14))
        body = card.body

        bar = tk.Frame(body, bg=SURFACE)
        bar.pack(fill="x", pady=(0, 10))
        tk.Label(bar, text="Поток запуска", bg=SURFACE, fg=TEXT, font=(FONT_SEMI, 11), anchor="w").pack(side="left")
        self._secondary_button(bar, "Копировать", self._copy_log, height=34).pack(side="right")
        self._secondary_button(bar, "Очистить", self._clear_log, height=34).pack(side="right", padx=(0, 8))

        area = tk.Frame(body, bg=FIELD)
        area.pack(fill="both", expand=True)
        self.log_text = tk.Text(
            area,
            bg=FIELD,
            fg="#cdd8f2",
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            wrap="word",
            font=(FONT_MONO, 9),
            padx=12,
            pady=10,
            height=24,
            state="disabled",
            selectbackground=ACCENT,
            selectforeground="#ffffff",
        )
        self.log_scroll = SlimScrollbar(area, command=self.log_text.yview, bg=FIELD, thumb="#2c3c62")
        self.log_text.configure(yscrollcommand=self.log_scroll.set)
        self.log_scroll.pack(side="right", fill="y", padx=(4, 2), pady=4)
        self.log_text.pack(side="left", fill="both", expand=True)

    # ------------------------------------------------------------------ навигация и состояние

    def _show_section(self, key: str) -> None:
        self._active = key
        for name, frame in self._sections.items():
            if name == key:
                frame.pack(fill="both", expand=True, padx=(30, 16), pady=(0, 2))
            else:
                frame.pack_forget()
        for name, button in self._nav_buttons.items():
            button.set_active(name == key)
        title, subtitle = SECTION_META[key]
        self.section_title.configure(text=title)
        self.section_sub.configure(text=subtitle)
        if key == "install":
            self._refresh_readiness()
        elif key == "log":
            self.log_text.see("end")

    def _bind_tracking(self) -> None:
        for name, variable in self.vars.items():
            variable.trace_add("write", lambda *_a, n=name: self._on_var_change(n))
        self.prompt_editor.text.bind("<<Modified>>", self._on_prompt_change, add="+")
        self.bind_all("<Control-s>", lambda _e: self._save(show_message=True))

    def _on_var_change(self, name: str) -> None:
        if name in ("DISCORD_TOKEN",):
            self._set_check_status("token", "idle", "Токен изменён — проверь его заново.")
        if name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
            if name == "LLM_BASE_URL":
                self._refresh_provider_buttons()
            self._set_check_status("llm", "idle", "Параметры ИИ изменены — проверь подключение заново.")
        self._mark_dirty()
        if hasattr(self, "readiness_label"):
            self._refresh_readiness()

    def _on_prompt_change(self, _event=None) -> None:
        if self.prompt_editor.text.edit_modified():
            self.prompt_editor.text.edit_modified(False)
            if not self._loading:
                self._mark_dirty()

    def _mark_dirty(self) -> None:
        if self._loading:
            return
        if not self._dirty:
            self._dirty = True
        self._refresh_env_status()

    def _refresh_env_status(self) -> None:
        if not hasattr(self, "save_state_label"):
            return
        if not self.env_path.is_file():
            self.save_state_label.configure(text="● .env ещё не создан", fg=AMBER)
        elif self._dirty:
            self.save_state_label.configure(text="● Есть несохранённые изменения", fg=AMBER)
        else:
            self.save_state_label.configure(text="● Сохранено в .env", fg=GREEN_BRIGHT)

    def _set_var(self, key: str, value: Any) -> None:
        variable = self.vars.get(key)
        if variable is None:
            return
        if isinstance(variable, tk.BooleanVar):
            variable.set(_to_bool(value))
        else:
            variable.set("" if value is None else str(value))

    def _load_env(self) -> None:
        self._loading = True
        try:
            values: dict[str, str] = {}
            if self.env_path.is_file():
                values = read_env_file(self.env_path)
            self._env_existing = dict(values)
            for key in self.vars:
                if key in values:
                    self._set_var(key, values[key])
            self.prompt_editor.set_text(values.get("SYSTEM_PROMPT_EXTRA", DEFAULTS["SYSTEM_PROMPT_EXTRA"]))
            self.prompt_editor.text.edit_modified(False)
            self._dirty = False
        finally:
            self._loading = False
        self._refresh_provider_buttons()
        self._refresh_env_status()

    def _collect_values(self) -> dict[str, str]:
        values: dict[str, str] = {}
        for key, variable in self.vars.items():
            if isinstance(variable, tk.BooleanVar):
                values[key] = "true" if variable.get() else "false"
            else:
                values[key] = str(variable.get()).strip()
        values["SYSTEM_PROMPT_EXTRA"] = self.prompt_editor.get_text().strip()
        return values

    # ------------------------------------------------------------------ валидация и сохранение

    def _validate(self, values: dict[str, str], *, require_ready: bool) -> None:
        if require_ready and not values.get("DISCORD_TOKEN"):
            raise ValidationError("connection", "Не указан токен Discord-бота (DISCORD_TOKEN).")
        if values.get("SYNC_GUILD_ID") and not values["SYNC_GUILD_ID"].isdigit():
            raise ValidationError("connection", "ID сервера (SYNC_GUILD_ID) должен состоять только из цифр или быть пустым.")

        web_enabled = values.get("WEB_ENABLED") == "true"
        if not values.get("WEB_HOST"):
            raise ValidationError("connection", "Адрес веб-панели (WEB_HOST) не может быть пустым.")
        if not self._is_int(values.get("SESSION_DAYS"), 1, 90):
            raise ValidationError("connection", "Сессия веб-панели должна быть целым числом от 1 до 90 дней.")
        if not self._is_int(values.get("WEB_PORT"), 1, 65535):
            raise ValidationError("connection", "Порт веб-панели должен быть целым числом от 1 до 65535.")
        if web_enabled and require_ready and not values.get("ADMIN_PASSWORD"):
            raise ValidationError(
                "connection", "Веб-панель включена, но не задан пароль администратора (ADMIN_PASSWORD)."
            )

        base_url = values.get("LLM_BASE_URL", "")
        if require_ready and not base_url:
            raise ValidationError("model", "Не указан Base URL провайдера ИИ (LLM_BASE_URL).")
        if base_url and not base_url.lower().startswith(("http://", "https://")):
            raise ValidationError("model", "Base URL должен начинаться с http:// или https://.")
        if require_ready and not values.get("LLM_MODEL"):
            raise ValidationError("model", "Не указана модель ИИ (LLM_MODEL).")
        if len(values.get("LLM_MODEL", "")) > 200:
            raise ValidationError("model", "Название модели длиннее 200 символов.")
        try:
            temperature = float(values.get("LLM_TEMPERATURE", "0.7").replace(",", "."))
        except ValueError:
            raise ValidationError("model", "Температура должна быть числом от 0 до 2.") from None
        if not 0.0 <= temperature <= 2.0:
            raise ValidationError("model", "Температура должна быть в диапазоне от 0 до 2.")
        if not self._is_int(values.get("LLM_MAX_TOKENS"), 64, 32768):
            raise ValidationError("model", "Лимит ответа должен быть целым числом от 64 до 32768 токенов.")
        if not self._is_int(values.get("LLM_TIMEOUT"), 5, 600):
            raise ValidationError("model", "Таймаут запроса должен быть целым числом от 5 до 600 секунд.")

        if not values.get("BOT_NAME"):
            raise ValidationError("behavior", "Имя бота не может быть пустым.")
        if len(values["BOT_NAME"]) > 40:
            raise ValidationError("behavior", "Имя бота длиннее 40 символов.")
        if values.get("RESPOND_MODE") not in ("auto", "mention"):
            raise ValidationError("behavior", "Режим ответов должен быть «auto» или «mention».")
        if len(values.get("SYSTEM_PROMPT_EXTRA", "")) > 6000:
            raise ValidationError("behavior", "Дополнительные инструкции длиннее 6000 символов.")
        if not self._is_int(values.get("HISTORY_LIMIT"), 4, 200):
            raise ValidationError("behavior", "История в промпте должна быть целым числом от 4 до 200 сообщений.")
        if not self._is_int(values.get("MAX_TOOL_ROUNDS"), 1, 12):
            raise ValidationError("behavior", "Число раундов инструментов должно быть от 1 до 12.")

    @staticmethod
    def _is_int(value: Any, lo: int, hi: int) -> bool:
        try:
            number = int(str(value).strip())
        except (TypeError, ValueError):
            return False
        return lo <= number <= hi

    def _show_validation_error(self, title: str, error: ValidationError) -> None:
        self._show_section(error.section)
        messagebox.showwarning(title, error.message, parent=self)

    def _save(self, show_message: bool = True) -> bool:
        values = self._collect_values()
        try:
            self._validate(values, require_ready=False)
        except ValidationError as exc:
            self._show_validation_error("Проверь настройки", exc)
            return False
        merged = dict(self._env_existing)
        merged.update(values)
        text = build_env_text(merged)
        try:
            self.base_dir.mkdir(parents=True, exist_ok=True)
            temp_path = self.env_path.with_suffix(".env.tmp")
            temp_path.write_text(text, encoding="utf-8")
            os.replace(temp_path, self.env_path)
        except OSError as exc:
            messagebox.showerror("Не удалось сохранить", f"Ошибка записи {self.env_path}:\n{exc}", parent=self)
            return False
        self._env_existing = merged
        self._dirty = False
        self._refresh_env_status()
        self._refresh_readiness()
        if show_message:
            messagebox.showinfo(
                "Сохранено",
                f"Настройки записаны в:\n{self.env_path}\n\nИзменения вступят в силу после запуска или перезапуска бота.",
                parent=self,
            )
        return True

    # ------------------------------------------------------------------ проверки ключей и окружения

    def _set_check_status(self, kind: str, state: str, message: str) -> None:
        self._check_state[kind] = (state, message)
        icon = CHECK_ICONS.get(state, "•")
        color = STATE_COLORS.get(state, MUTED)
        for label in self._check_labels[kind]:
            try:
                label.configure(text=f"{icon}  {message}", fg=color)
            except tk.TclError:
                pass
        pending = state == "pending"
        for button in self._check_buttons[kind]:
            try:
                button.set_enabled(not pending)
            except tk.TclError:
                pass
        if hasattr(self, "readiness_label"):
            self._refresh_readiness()

    def _run_token_check(self) -> None:
        token = str(self.vars["DISCORD_TOKEN"].get()).strip()
        if not token:
            self._set_check_status("token", "error", "Сначала вставь токен Discord-бота.")
            self._show_section("connection")
            return
        self._set_check_status("token", "pending", "Проверяю токен через Discord API…")

        def worker() -> None:
            state, message = check_discord_token(token)
            self.events.put(("check", "token", state, message))

        threading.Thread(target=worker, daemon=True).start()

    def _run_llm_check(self) -> None:
        values = self._collect_values()
        if not values["LLM_BASE_URL"] or not values["LLM_MODEL"]:
            self._set_check_status("llm", "error", "Заполни Base URL и модель, затем повтори проверку.")
            self._show_section("model")
            return
        self._set_check_status("llm", "pending", "Проверяю подключение к провайдеру ИИ…")

        def worker() -> None:
            state, message = check_llm(values["LLM_BASE_URL"], values["LLM_API_KEY"], values["LLM_MODEL"])
            self.events.put(("check", "llm", state, message))

        threading.Thread(target=worker, daemon=True).start()

    def _run_all_checks(self) -> None:
        self._run_token_check()
        self._run_llm_check()
        self._check_environment()

    def _python_executable(self) -> Path:
        candidate = self.venv_dir / "Scripts" / "python.exe"
        if candidate.is_file():
            return candidate
        return Path(sys.executable)

    @staticmethod
    def _subprocess_flags() -> int:
        return getattr(subprocess, "CREATE_NO_WINDOW", 0)

    def _check_environment(self) -> None:
        if self._checking_deps:
            return
        self._checking_deps = True
        if hasattr(self, "env_labels"):
            for key in ("python", "pip", "deps"):
                self.env_labels[key].configure(text="…", fg=CYAN)
            venv_exists = (self.venv_dir / "Scripts" / "python.exe").is_file()
            self.env_labels["venv"].configure(
                text="создано" if venv_exists else "будет создано при установке",
                fg=GREEN_BRIGHT if venv_exists else MUTED,
            )
        if hasattr(self, "btn_check_env"):
            self.btn_check_env.set_enabled(False)

        def run(args: list[str], timeout: float = 25.0) -> tuple[int, str]:
            try:
                completed = subprocess.run(
                    args, cwd=str(self.base_dir), capture_output=True, text=True, encoding="utf-8",
                    errors="replace", timeout=timeout, creationflags=self._subprocess_flags(),
                )
                output = (completed.stdout or "") + (completed.stderr or "")
                return completed.returncode, output.strip()
            except Exception as exc:  # noqa: BLE001
                return 1, str(exc)

        def worker() -> None:
            python_exe = self._python_executable()
            py_code, py_out = run([str(python_exe), "--version"])
            python_version = py_out.splitlines()[0] if py_out else "неизвестно"
            pip_code, pip_out = run([str(python_exe), "-m", "pip", "--version"])
            pip_version = " ".join(pip_out.split()[:2]) if pip_code == 0 and pip_out else "pip недоступен"
            deps_code, deps_out = run(
                [
                    str(python_exe), "-c",
                    "import discord, aiohttp; print(f'discord.py {discord.__version__} · aiohttp {aiohttp.__version__}')",
                ]
            )
            info = {
                "python_ok": py_code == 0,
                "python_text": python_version if py_code == 0 else f"не найден ({py_out[:120]})",
                "pip_ok": pip_code == 0,
                "pip_text": pip_version if pip_code == 0 else "не найден",
                "deps_ok": deps_code == 0,
                "deps_text": deps_out.splitlines()[-1] if deps_code == 0 and deps_out else "не установлены",
                "deps_error": deps_out[:300],
            }
            self.events.put(("env_check", info))

        threading.Thread(target=worker, daemon=True).start()

    def _on_env_check(self, info: dict[str, Any]) -> None:
        self._checking_deps = False
        if hasattr(self, "btn_check_env"):
            self.btn_check_env.set_enabled(True)
        self._deps_state = bool(info.get("deps_ok"))
        if not hasattr(self, "env_labels"):
            return
        self.env_labels["python"].configure(
            text=("✓ " if info.get("python_ok") else "✕ ") + str(info.get("python_text", "")),
            fg=GREEN_BRIGHT if info.get("python_ok") else ROSE_BRIGHT,
        )
        self.env_labels["pip"].configure(
            text=("✓ " if info.get("pip_ok") else "✕ ") + str(info.get("pip_text", "")),
            fg=GREEN_BRIGHT if info.get("pip_ok") else ROSE_BRIGHT,
        )
        self.env_labels["deps"].configure(
            text=("✓ " if info.get("deps_ok") else "✕ ") + str(info.get("deps_text", "не установлены")),
            fg=GREEN_BRIGHT if info.get("deps_ok") else ROSE_BRIGHT,
        )
        self._refresh_readiness()

    def _quick_deps_ok(self) -> bool:
        python_exe = self._python_executable()
        flags = self._subprocess_flags()
        try:
            completed = subprocess.run(
                [str(python_exe), "-c", "import discord, aiohttp"],
                cwd=str(self.base_dir), capture_output=True, timeout=20, creationflags=flags,
            )
            return completed.returncode == 0
        except Exception:  # noqa: BLE001
            return False

    def _install_deps(self, start_after: bool = False) -> None:
        if self._installing:
            return
        self._installing = True
        self._update_dock_buttons()
        if hasattr(self, "btn_install"):
            self.btn_install.set_enabled(False)
        if hasattr(self, "env_labels"):
            self.env_labels["venv"].configure(text="готовится…", fg=CYAN)
            self.env_labels["deps"].configure(text="устанавливаются…", fg=CYAN)
        self._show_section("log")
        self._append_log("=== Установка зависимостей ===")

        def worker() -> None:
            flags = self._subprocess_flags()
            try:
                venv_python = self.venv_dir / "Scripts" / "python.exe"
                if not venv_python.is_file():
                    self.events.put(("log", f"Создаю виртуальное окружение: {self.venv_dir}"))
                    creation = subprocess.run(
                        [sys.executable, "-m", "venv", str(self.venv_dir)],
                        cwd=str(self.base_dir), capture_output=True, text=True, encoding="utf-8",
                        errors="replace", timeout=300, creationflags=flags,
                    )
                    if creation.returncode != 0:
                        detail = ((creation.stdout or "") + (creation.stderr or "")).strip()
                        self.events.put(("deps_installed", False, start_after, f"Не удалось создать .venv:\n{detail[-800:]}"))
                        return
                if not venv_python.is_file():
                    self.events.put(("deps_installed", False, start_after, "В .venv не найден python.exe."))
                    return
                self.events.put(("log", "pip install -r requirements.txt"))
                proc = subprocess.Popen(
                    [str(venv_python), "-m", "pip", "install", "-r", "requirements.txt"],
                    cwd=str(self.base_dir), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    text=True, encoding="utf-8", errors="replace", bufsize=1, creationflags=flags,
                )
                assert proc.stdout is not None
                for line in proc.stdout:
                    self.events.put(("log", line.rstrip("\n")))
                code = proc.wait()
                if code == 0:
                    self.events.put(("deps_installed", True, start_after, "Зависимости установлены в .venv."))
                else:
                    self.events.put(("deps_installed", False, start_after, f"pip завершился с кодом {code}. Смотри журнал."))
            except Exception as exc:  # noqa: BLE001
                self.events.put(("deps_installed", False, start_after, f"Ошибка установки: {exc}"))

        threading.Thread(target=worker, daemon=True).start()

    def _on_deps_installed(self, ok: bool, start_after: bool, message: str) -> None:
        self._installing = False
        if hasattr(self, "btn_install"):
            self.btn_install.set_enabled(True)
        self._update_dock_buttons()
        self._append_log(("✓ " if ok else "✕ ") + message)
        if ok:
            self._check_environment()
            if start_after:
                self.after(150, self._start_bot)
        else:
            messagebox.showerror("Установка не удалась", message, parent=self)

    # ------------------------------------------------------------------ запуск и остановка бота

    def _start_bot(self) -> None:
        if self.proc is not None and self.proc.poll() is None:
            messagebox.showinfo("Бот уже запущен", "Бот уже работает. Открой веб-панель или журнал.", parent=self)
            return
        if self._installing:
            messagebox.showinfo("Идёт установка", "Дождись завершения установки зависимостей.", parent=self)
            return
        values = self._collect_values()
        try:
            self._validate(values, require_ready=True)
        except ValidationError as exc:
            self._show_validation_error("Нельзя запустить бота", exc)
            return
        if not self._save(show_message=False):
            return
        if not self._quick_deps_ok():
            self._deps_state = False
            if not messagebox.askyesno(
                "Нужны зависимости",
                "Библиотеки discord.py и aiohttp не найдены в окружении.\n\n"
                "Установить их сейчас в .venv и затем запустить бота?",
                parent=self,
            ):
                self._show_section("install")
                return
            self._install_deps(start_after=True)
            return

        python_exe = self._python_executable()
        env = os.environ.copy()
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONUTF8"] = "1"
        self._stopping = False
        try:
            self.proc = subprocess.Popen(
                [str(python_exe), "-u", "bot.py"],
                cwd=str(self.base_dir),
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                stdin=subprocess.DEVNULL,
                text=True,
                encoding="utf-8",
                errors="replace",
                bufsize=1,
                env=env,
                creationflags=self._subprocess_flags(),
            )
        except OSError as exc:
            self.proc = None
            messagebox.showerror("Не удалось запустить", f"Ошибка запуска процесса:\n{exc}", parent=self)
            return

        proc = self.proc
        self._append_log("")
        self._append_log(f"=== Запуск бота · {time.strftime('%H:%M:%S')} ===")
        self._append_log(f"{python_exe} -u bot.py")
        self._show_section("log")
        self._set_running(True)

        def reader() -> None:
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    self.events.put(("log", line.rstrip("\r\n")))
            except Exception as exc:  # noqa: BLE001
                self.events.put(("log", f"[лаунчер] Ошибка чтения вывода: {exc}"))
            finally:
                code = proc.wait()
                self.events.put(("bot_exit", proc, code))

        threading.Thread(target=reader, daemon=True).start()

    def _stop_bot(self) -> None:
        proc = self.proc
        if proc is None or proc.poll() is not None:
            self._set_running(False)
            return
        if self._stopping:
            return
        self._stopping = True
        self._update_dock_buttons()
        self._append_log("Останавливаю бота…")

        def worker() -> None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    proc.kill()
            except Exception as exc:  # noqa: BLE001
                self.events.put(("log", f"[лаунчер] Не удалось остановить процесс: {exc}"))

        threading.Thread(target=worker, daemon=True).start()

    def _on_bot_exit(self, proc: subprocess.Popen, code: int) -> None:
        if self.proc is proc:
            self.proc = None
        was_stopping = self._stopping
        self._stopping = False
        self._set_running(False)
        if code == 0 or was_stopping:
            self._append_log(f"=== Бот остановлен (код {code}) ===")
        else:
            self._append_log(f"=== Бот завершился с кодом {code}. Смотри сообщения выше. ===")
            self.header.set_status(f"Бот остановлен · код {code}", ROSE_BRIGHT)
            if not self._closing:
                messagebox.showwarning(
                    "Бот завершился с ошибкой",
                    f"Процесс бота завершился с кодом {code}.\n\nПричина обычно указана в журнале рядом.",
                    parent=self,
                )

    def _set_running(self, running: bool) -> None:
        self._running = running
        if running:
            self.header.set_status("Бот работает", GREEN_BRIGHT)
        else:
            self.header.set_status("Бот остановлен", MUTED)
        self._update_dock_buttons()

    def _update_dock_buttons(self) -> None:
        if not hasattr(self, "btn_start"):
            return
        running = bool(getattr(self, "_running", False))
        installing = bool(getattr(self, "_installing", False))
        stopping = bool(getattr(self, "_stopping", False))
        self.btn_start.set_enabled(not running and not installing)
        self.btn_stop.set_enabled(running and not stopping)
        self.btn_open.set_enabled(running)
        self.btn_save.set_enabled(not installing)

    def _open_panel(self) -> None:
        host = str(self.vars["WEB_HOST"].get()).strip() or "127.0.0.1"
        if host in ("0.0.0.0", "::"):
            host = "127.0.0.1"
        port = str(self.vars["WEB_PORT"].get()).strip() or "8080"
        webbrowser.open(f"http://{host}:{port}/")

    # ------------------------------------------------------------------ журнал

    def _append_log(self, text: str) -> None:
        if not hasattr(self, "log_text"):
            return
        widget = self.log_text
        at_bottom = widget.yview()[1] > 0.97
        widget.configure(state="normal")
        widget.insert("end", text + "\n")
        lines = int(widget.index("end-1c").split(".")[0])
        if lines > 2000:
            widget.delete("1.0", f"{lines - 1500}.0")
        widget.configure(state="disabled")
        if at_bottom:
            widget.see("end")

    def _copy_log(self) -> None:
        content = self.log_text.get("1.0", "end-1c")
        self.clipboard_clear()
        self.clipboard_append(content)
        self._append_log("[лаунчер] Журнал скопирован в буфер обмена.")

    def _clear_log(self) -> None:
        self.log_text.configure(state="normal")
        self.log_text.delete("1.0", "end")
        self.log_text.configure(state="disabled")

    # ------------------------------------------------------------------ готовность и провайдеры

    def _refresh_provider_buttons(self) -> None:
        if not self._provider_buttons:
            return
        current = str(self.vars["LLM_BASE_URL"].get()).strip().rstrip("/")
        for preset in PROVIDERS:
            button = self._provider_buttons.get(preset["id"])
            if button is None:
                continue
            active = current == preset["base_url"].rstrip("/")
            if active:
                button.set_palette(fill=ACCENT, hover=ACCENT_HOVER, fg="#ffffff", outline=ACCENT)
            else:
                button.set_palette(fill=SURFACE_2, hover=SURFACE_3, fg="#a9b6d3", outline=BORDER)

    def _apply_provider(self, pid: str) -> None:
        preset = next((p for p in PROVIDERS if p["id"] == pid), None)
        if preset is None:
            return
        self.vars["LLM_BASE_URL"].set(preset["base_url"])
        self.vars["LLM_MODEL"].set(preset["model"])
        if preset.get("key"):
            self.vars["LLM_API_KEY"].set(preset["key"])
        self._set_check_status("llm", "idle", f"Выбран провайдер {preset['label']}: {preset['note']}")
        self._refresh_provider_buttons()

    def _open_key_url(self) -> None:
        current = str(self.vars["LLM_BASE_URL"].get()).strip().rstrip("/")
        preset = next((p for p in PROVIDERS if p["base_url"].rstrip("/") == current), None)
        if preset is None:
            preset = PROVIDERS[0]
        url = preset.get("key_url") or ""
        if url:
            webbrowser.open(url)
        else:
            messagebox.showinfo(
                "Ключ не нужен",
                f"{preset['label']} работает локально — ключ не требуется.\n{preset['note']}",
                parent=self,
            )

    def _refresh_readiness(self) -> None:
        if not hasattr(self, "readiness_label"):
            return
        try:
            values = self._collect_values()
        except tk.TclError:
            return
        rows: list[tuple[bool, str]] = []
        rows.append((bool(values.get("DISCORD_TOKEN")), "Токен Discord указан"))
        base_ok = values.get("LLM_BASE_URL", "").startswith(("http://", "https://")) and bool(values.get("LLM_MODEL"))
        rows.append((base_ok, "Провайдер ИИ, модель и Base URL заполнены"))
        if values.get("WEB_ENABLED") == "true":
            rows.append((bool(values.get("ADMIN_PASSWORD")), "Пароль веб-панели задан"))
        else:
            rows.append((True, "Веб-панель выключена — пароль не нужен"))
        deps_state = getattr(self, "_deps_state", None)
        if deps_state is True:
            rows.append((True, "Зависимости discord.py и aiohttp установлены"))
        elif deps_state is False:
            rows.append((False, "Зависимости не установлены — нажми «Установить зависимости»"))
        else:
            rows.append((True, "Зависимости будут проверены при запуске"))
        lines = [f"{'✓' if ok else '✕'}  {text}" for ok, text in rows]
        self.readiness_label.configure(text="\n".join(lines))

    # ------------------------------------------------------------------ очередь событий

    def _poll_events(self) -> None:
        self._after_poll = None
        try:
            for _ in range(80):
                try:
                    event = self.events.get_nowait()
                except queue.Empty:
                    break
                kind = event[0]
                if kind == "check":
                    _, target, state, message = event
                    self._set_check_status(target, state, message)
                    if target == "token":
                        self._append_log(f"[проверка токена] {state}: {message}")
                    else:
                        self._append_log(f"[проверка ИИ] {state}: {message}")
                elif kind == "env_check":
                    self._on_env_check(event[1])
                elif kind == "deps_installed":
                    _, ok, start_after, message = event
                    self._on_deps_installed(ok, start_after, message)
                elif kind == "log":
                    self._append_log(event[1])
                elif kind == "bot_exit":
                    _, proc, code = event
                    self._on_bot_exit(proc, code)
        finally:
            if not self._closing:
                self._after_poll = self.after(100, self._poll_events)

    # ------------------------------------------------------------------ закрытие

    def destroy(self) -> None:
        self._closing = True
        for attr in ("_after_poll", "_after_env"):
            after_id = getattr(self, attr, None)
            if after_id:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
                setattr(self, attr, None)
        try:
            super().destroy()
        except tk.TclError:
            pass

    def _on_close(self) -> None:
        if self._closing:
            return
        if self._installing:
            if not messagebox.askyesno("Идёт установка", "Установка зависимостей ещё не завершена. Всё равно выйти?", parent=self):
                return
        if self._dirty and not self._closing:
            answer = messagebox.askyesnocancel(
                "Несохранённые изменения",
                "Сохранить изменения настроек в .env перед выходом?",
                parent=self,
            )
            if answer is None:
                return
            if answer and not self._save(show_message=False):
                return
        proc = self.proc
        if proc is not None and proc.poll() is None:
            if not messagebox.askyesno("Бот ещё работает", "Остановить бота и выйти из лаунчера?", parent=self):
                return
            self._closing = True
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    proc.kill()
            except Exception:  # noqa: BLE001
                pass
        self._closing = True
        self.destroy()


def main() -> int:
    try:
        import tkinter  # noqa: F401
    except Exception as exc:  # noqa: BLE001
        print(f"Не удалось загрузить tkinter: {exc}")
        return 1
    try:
        app = AeroLauncher()
    except Exception:  # noqa: BLE001
        try:
            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                "Aero Launcher",
                "Не удалось запустить интерфейс:\n\n" + traceback.format_exc(),
            )
            root.destroy()
        except Exception:  # noqa: BLE001
            traceback.print_exc()
        return 1
    app.mainloop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
