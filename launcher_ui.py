"""Тема и кастомные виджеты для GUI-лаунчера Aero (только стандартный tkinter)."""

from __future__ import annotations

import math
import tkinter as tk
import tkinter.font as tkfont
from typing import Callable, Optional

# --------------------------------------------------------------------------- палитра

BG = "#070a14"
SIDEBAR = "#0a0e1c"
SURFACE = "#0f1528"
SURFACE_2 = "#141c33"
SURFACE_3 = "#1a2440"
FIELD = "#0b1224"
BORDER = "#1e2944"
BORDER_HI = "#2d3d64"
TEXT = "#eef2ff"
MUTED = "#8b98b8"
MUTED_DIM = "#5f6d8c"
ACCENT = "#6d5efc"
ACCENT_HOVER = "#8172ff"
ACCENT_2 = "#37d6ff"
GREEN = "#22c55e"
GREEN_BRIGHT = "#34d399"
GREEN_DARK = "#052e1c"
ROSE = "#e11d48"
ROSE_BRIGHT = "#fb7185"
AMBER = "#fbbf24"
CYAN = "#22d3ee"

FONT = "Segoe UI"
FONT_SEMI = "Segoe UI Semibold"
FONT_MONO = "Cascadia Mono"


# --------------------------------------------------------------------------- утилиты цвета и фигур


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    color = color.lstrip("#")
    return int(color[0:2], 16), int(color[2:4], 16), int(color[4:6], 16)


def rgb_to_hex(rgb: tuple[int, int, int]) -> str:
    r, g, b = (max(0, min(255, int(round(v)))) for v in rgb)
    return f"#{r:02x}{g:02x}{b:02x}"


def mix(c1: str, c2: str, t: float) -> str:
    a = hex_to_rgb(c1)
    b = hex_to_rgb(c2)
    return rgb_to_hex((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t))


def round_rect(canvas: tk.Canvas, x1: float, y1: float, x2: float, y2: float, r: float, **kwargs):
    """Рисует скруглённый прямоугольник сглаженным полигоном."""
    r = max(0.0, min(float(r), (x2 - x1) / 2, (y2 - y1) / 2))
    points = [
        x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r,
        x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
        x1, y2, x1, y2 - r, x1, y1 + r, x1, y1,
    ]
    return canvas.create_polygon(points, smooth=True, splinesteps=24, **kwargs)


def mask_corner(canvas: tk.Canvas, corner: str, w: float, h: float, r: float, color: str) -> None:
    """Закрашивает внешний угол градиентной панели цветом фона, создавая скругление."""
    if corner == "nw":
        cx, cy, sx, sy = 0, 0, 1, 1
    elif corner == "ne":
        cx, cy, sx, sy = w, 0, -1, 1
    elif corner == "sw":
        cx, cy, sx, sy = 0, h, 1, -1
    else:
        cx, cy, sx, sy = w, h, -1, -1
    pts = [(cx, cy)]
    for i in range(13):
        t = (math.pi / 2) * i / 12
        pts.append((cx + sx * (r - r * math.sin(t)), cy + sy * (r - r * math.cos(t))))
    canvas.create_polygon([c for p in pts for c in p], fill=color, outline=color)


def draw_gradient_rect(canvas: tk.Canvas, x1: int, y1: int, x2: int, y2: int, c1: str, c2: str, vertical: bool = True, tags=None):
    """Заливка прямоугольника линейным градиентом c1 -> c2 полосками по 2 px."""
    kw = {"tags": tags} if tags else {}
    steps = max(1, int((y2 - y1) / 2)) if vertical else max(1, int((x2 - x1) / 2))
    for i in range(steps):
        t = i / max(1, steps - 1)
        color = mix(c1, c2, t)
        if vertical:
            ya = y1 + (y2 - y1) * i / steps
            yb = y1 + (y2 - y1) * (i + 1) / steps + 1
            canvas.create_rectangle(x1, ya, x2, yb, fill=color, outline=color, **kw)
        else:
            xa = x1 + (x2 - x1) * i / steps
            xb = x1 + (x2 - x1) * (i + 1) / steps + 1
            canvas.create_rectangle(xa, y1, xb, y2, fill=color, outline=color, **kw)


# --------------------------------------------------------------------------- кнопка-пилюля


class PillButton(tk.Canvas):
    def __init__(
        self,
        parent,
        text: str,
        command: Optional[Callable[[], None]] = None,
        *,
        bg: str = BG,
        fill: str = ACCENT,
        hover: Optional[str] = None,
        fg: str = "#ffffff",
        outline: str = "",
        disabled_fill: str = SURFACE_2,
        disabled_fg: str = MUTED_DIM,
        width: Optional[int] = None,
        height: int = 40,
        radius: int = 12,
        font: tuple = (FONT_SEMI, 10),
        padx: int = 18,
        icon: str = "",
    ):
        self._font = tkfont.Font(font=font)
        self._label = f"{icon}  {text}" if icon else text
        w = width if width is not None else self._font.measure(self._label) + padx * 2
        super().__init__(parent, width=w, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._command = command
        self._fill = fill
        self._hover = hover or mix(fill, "#ffffff", 0.14)
        self._fg = fg
        self._outline = outline
        self._disabled_fill = disabled_fill
        self._disabled_fg = disabled_fg
        self._radius = radius
        self._enabled = True
        self._hovered = False
        self._pressed = False
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    def set_enabled(self, enabled: bool) -> None:
        enabled = bool(enabled)
        if self._enabled != enabled:
            self._enabled = enabled
            self.configure(cursor="hand2" if enabled else "arrow")
            self._draw()

    def set_palette(self, *, fill: str, hover: Optional[str] = None, fg: str, outline: str = "") -> None:
        self._fill = fill
        self._hover = hover or mix(fill, "#ffffff", 0.14)
        self._fg = fg
        self._outline = outline
        self._draw()

    def set_text(self, text: str) -> None:
        self._label = text
        self._draw()

    def _on_enter(self, _event=None):
        if self._enabled:
            self._hovered = True
            self._draw()

    def _on_leave(self, _event=None):
        self._hovered = False
        self._pressed = False
        self._draw()

    def _on_press(self, _event=None):
        if self._enabled:
            self._pressed = True
            self._draw()

    def _on_release(self, event):
        if not self._enabled:
            return
        was_pressed = self._pressed
        self._pressed = False
        self._draw()
        inside = 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height()
        if was_pressed and inside and self._command is not None:
            self._command()

    def _draw(self):
        self.delete("all")
        w = self.winfo_width() or int(self.cget("width"))
        h = self.winfo_height() or int(self.cget("height"))
        if w <= 2 or h <= 2:
            return
        if not self._enabled:
            fill, fg, outline = self._disabled_fill, self._disabled_fg, BORDER
        elif self._pressed:
            fill, fg, outline = mix(self._fill, "#000000", 0.18), self._fg, self._outline
        elif self._hovered:
            fill, fg, outline = self._hover, self._fg, self._outline
        else:
            fill, fg, outline = self._fill, self._fg, self._outline
        round_rect(self, 1, 1, w - 1, h - 1, self._radius, fill=fill, outline=outline or fill, width=1)
        self.create_text(w / 2, h / 2, text=self._label, fill=fg, font=self._font)


# --------------------------------------------------------------------------- поля ввода


class RoundedEntry(tk.Canvas):
    def __init__(
        self,
        parent,
        *,
        bg: str = SURFACE,
        textvariable: Optional[tk.StringVar] = None,
        show: str = "",
        width: Optional[int] = None,
        height: int = 42,
        mono: bool = False,
        justify: str = "left",
        font_size: int = 10,
    ):
        super().__init__(
            parent,
            bg=bg,
            height=height,
            width=width if width is not None else 200,
            highlightthickness=0,
            bd=0,
        )
        self.var = textvariable if textvariable is not None else tk.StringVar()
        self.entry = tk.Entry(
            self,
            textvariable=self.var,
            bg=FIELD,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            font=(FONT_MONO if mono else FONT, font_size),
            show=show,
            justify=justify,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
        )
        self._height = height
        self._focused = False
        self._win = self.create_window(16, height // 2, anchor="w", window=self.entry)
        self.bind("<Configure>", self._on_configure)
        self.entry.bind("<FocusIn>", self._on_focus_in, add="+")
        self.entry.bind("<FocusOut>", self._on_focus_out, add="+")

    def _on_configure(self, event):
        self.itemconfigure(self._win, width=max(10, event.width - 32))
        self._draw()

    def _on_focus_in(self, _event=None):
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event=None):
        self._focused = False
        self._draw()

    def _draw(self):
        self.delete("bg")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 2 or h <= 2:
            return
        round_rect(
            self, 1, 1, w - 1, h - 1, 12,
            fill=FIELD, outline=ACCENT if self._focused else BORDER, width=1, tags="bg",
        )
        self.tag_lower("bg")


class RoundedText(tk.Canvas):
    def __init__(self, parent, *, bg: str = SURFACE, height: int = 110, font: tuple = (FONT, 10)):
        super().__init__(parent, bg=bg, height=height, highlightthickness=0, bd=0)
        self.text = tk.Text(
            self,
            bg=FIELD,
            fg=TEXT,
            insertbackground=TEXT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            wrap="word",
            font=font,
            padx=8,
            pady=6,
            selectbackground=ACCENT,
            selectforeground="#ffffff",
            undo=True,
        )
        self._win = self.create_window(9, 9, anchor="nw", window=self.text)
        self._focused = False
        self.bind("<Configure>", self._on_configure)
        self.text.bind("<FocusIn>", self._on_focus_in, add="+")
        self.text.bind("<FocusOut>", self._on_focus_out, add="+")

    def _on_configure(self, event):
        self.itemconfigure(self._win, width=max(10, event.width - 18), height=max(10, event.height - 18))
        self._draw()

    def _on_focus_in(self, _event=None):
        self._focused = True
        self._draw()

    def _on_focus_out(self, _event=None):
        self._focused = False
        self._draw()

    def _draw(self):
        self.delete("bg")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 2 or h <= 2:
            return
        round_rect(
            self, 1, 1, w - 1, h - 1, 12,
            fill=FIELD, outline=ACCENT if self._focused else BORDER, width=1, tags="bg",
        )
        self.tag_lower("bg")

    def get_text(self) -> str:
        return self.text.get("1.0", "end-1c")

    def set_text(self, value: str) -> None:
        self.text.delete("1.0", "end")
        self.text.insert("1.0", value or "")


# --------------------------------------------------------------------------- переключатели и степперы


class Toggle(tk.Canvas):
    def __init__(self, parent, *, bg: str = SURFACE, variable: tk.BooleanVar, command: Optional[Callable[[], None]] = None):
        super().__init__(parent, width=52, height=28, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self.var = variable
        self._command = command
        self.bind("<Button-1>", self._toggle)
        self.var.trace_add("write", lambda *_: self._draw())
        self._draw()

    def _toggle(self, _event=None):
        self.var.set(not self.var.get())
        if self._command is not None:
            self._command()

    def _draw(self):
        self.delete("all")
        on = bool(self.var.get())
        track = ACCENT if on else "#27324f"
        round_rect(self, 3, 4, 49, 24, 10, fill=track, outline=track)
        cx = 38 if on else 15
        self.create_oval(cx - 8, 6, cx + 8, 22, fill="#ffffff" if on else "#9aa7c4", outline="")


class Stepper(tk.Frame):
    def __init__(
        self,
        parent,
        *,
        bg: str = SURFACE,
        variable: tk.StringVar,
        minimum: float,
        maximum: float,
        step: float,
        decimals: int = 0,
        width: int = 92,
    ):
        super().__init__(parent, bg=bg)
        self.var = variable
        self.minimum = minimum
        self.maximum = maximum
        self.step = step
        self.decimals = decimals
        self.minus = PillButton(
            self, "−", lambda: self._nudge(-1), bg=bg, fill=SURFACE_2, hover=SURFACE_3,
            fg=TEXT, outline=BORDER, width=38, height=42, radius=12, font=(FONT_SEMI, 13), padx=0,
        )
        self.minus.pack(side="left")
        self.entry = RoundedEntry(self, bg=bg, textvariable=variable, width=width, height=42, justify="center", mono=True)
        self.entry.pack(side="left", padx=7)
        self.plus = PillButton(
            self, "+", lambda: self._nudge(1), bg=bg, fill=SURFACE_2, hover=SURFACE_3,
            fg=TEXT, outline=BORDER, width=38, height=42, radius=12, font=(FONT_SEMI, 13), padx=0,
        )
        self.plus.pack(side="left")
        self.entry.entry.bind("<FocusOut>", self._normalize, add="+")

    def _parse(self) -> float:
        try:
            return float(self.var.get().strip().replace(",", "."))
        except ValueError:
            return self.minimum

    def _set(self, value: float) -> None:
        value = max(self.minimum, min(self.maximum, value))
        if self.decimals <= 0:
            self.var.set(str(int(round(value))))
        else:
            self.var.set(f"{value:.{self.decimals}f}")

    def _nudge(self, direction: int) -> None:
        self._set(self._parse() + direction * self.step)

    def _normalize(self, _event=None) -> None:
        self._set(self._parse())


class Segmented(tk.Frame):
    def __init__(
        self,
        parent,
        *,
        bg: str = SURFACE,
        variable: tk.StringVar,
        options: list[tuple[str, str]],
        command: Optional[Callable[[], None]] = None,
    ):
        super().__init__(parent, bg=bg)
        self.var = variable
        self._command = command
        self.buttons: dict[str, PillButton] = {}
        for index, (value, label) in enumerate(options):
            btn = PillButton(
                self, label, lambda v=value: self._select(v), bg=bg, fill=SURFACE_2, hover=SURFACE_3,
                fg=MUTED, outline=BORDER, height=40, radius=12, font=(FONT_SEMI, 10), padx=16,
            )
            btn.pack(side="left", padx=(0, 8 if index < len(options) - 1 else 0))
            self.buttons[value] = btn
        self.var.trace_add("write", lambda *_: self._refresh())
        self._refresh()

    def _select(self, value: str) -> None:
        self.var.set(value)
        if self._command is not None:
            self._command()

    def _refresh(self) -> None:
        for value, btn in self.buttons.items():
            active = self.var.get() == value
            if active:
                btn.set_palette(fill=ACCENT, hover=ACCENT_HOVER, fg="#ffffff", outline=ACCENT)
            else:
                btn.set_palette(fill=SURFACE_2, hover=SURFACE_3, fg="#a9b6d3", outline=BORDER)


# --------------------------------------------------------------------------- карточки и прокрутка


class Card(tk.Frame):
    """Скруглённая карточка: Canvas-фон + внутренний Frame с отступами."""

    def __init__(
        self,
        parent,
        *,
        bg: str = BG,
        card_bg: str = SURFACE,
        border: str = BORDER,
        radius: int = 16,
        padding: int = 18,
    ):
        super().__init__(parent, bg=bg, highlightthickness=0, bd=0)
        self._card_bg = card_bg
        self._border = border
        self._radius = radius
        self._padding = padding
        self._last_h = -1
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, height=10)
        self.canvas.pack(fill="both", expand=True)
        self.body = tk.Frame(self, bg=card_bg)
        self.body.place(x=padding, y=padding, relwidth=1.0, width=-2 * padding, relheight=1.0, height=-2 * padding)
        self.canvas.bind("<Configure>", self._draw)
        self.body.bind("<Configure>", self._on_body)

    def _on_body(self, _event=None):
        try:
            need = self.body.winfo_reqheight() + 2 * self._padding
            if need > 0 and need != self._last_h and self.winfo_exists() and self.canvas.winfo_exists():
                self._last_h = need
                self.configure(height=need)
                self.canvas.configure(height=need)
        except tk.TclError:
            pass

    def _draw(self, _event=None):
        c = self.canvas
        try:
            if not c.winfo_exists():
                return
            w, h = c.winfo_width(), c.winfo_height()
            if w <= 2 or h <= 2:
                return
            c.delete("card")
            round_rect(
                c, 1, 1, w - 1, h - 1, min(self._radius, (min(w, h) - 2) // 2),
                fill=self._card_bg, outline=self._border, width=1, tags="card",
            )
            c.tag_lower("card")
        except tk.TclError:
            pass


class SlimScrollbar(tk.Canvas):
    def __init__(self, parent, command, *, bg: str = BG, thumb: str = "#2c3c62", width: int = 8):
        super().__init__(parent, width=width, bg=bg, highlightthickness=0, bd=0)
        self._command = command
        self._thumb = thumb
        self._first = 0.0
        self._last = 1.0
        self._drag: Optional[tuple[float, float]] = None
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<ButtonPress-1>", self._press)
        self.bind("<B1-Motion>", self._motion)
        self.bind("<ButtonRelease-1>", self._release)

    def set(self, first, last) -> None:
        self._first = float(first)
        self._last = float(last)
        self._draw()

    def _draw(self):
        self.delete("all")
        h, w = self.winfo_height(), self.winfo_width()
        if h <= 4 or w <= 2 or self._last - self._first >= 0.999:
            return
        y1, y2 = self._first * h + 2, self._last * h - 2
        if y2 - y1 < 28:
            mid = (self._first + self._last) / 2 * h
            y1, y2 = mid - 14, mid + 14
        x = w / 2
        self.create_line(x, y1 + 5, x, y2 - 5, width=max(4, w - 2), capstyle="round", fill=self._thumb)

    def _press(self, event):
        h = self.winfo_height()
        if h <= 0:
            return
        frac = event.y / h
        if self._first <= frac <= self._last:
            self._drag = (event.y, self._first)
        else:
            span = self._last - self._first
            self._command("moveto", max(0.0, min(1.0 - span, frac - span / 2)))

    def _motion(self, event):
        if self._drag is None:
            return
        h = self.winfo_height()
        if h <= 0:
            return
        delta = (event.y - self._drag[0]) / h
        self._command("moveto", max(0.0, min(1.0, self._drag[1] + delta)))

    def _release(self, _event=None):
        self._drag = None


class ScrollFrame(tk.Frame):
    def __init__(self, parent, *, bg: str = BG):
        super().__init__(parent, bg=bg)
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0)
        self.vbar = SlimScrollbar(self, command=self.canvas.yview, bg=bg)
        self.canvas.configure(yscrollcommand=self.vbar.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        self.vbar.pack(side="right", fill="y", padx=(4, 0))
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._win = self.canvas.create_window(0, 0, anchor="nw", window=self.inner)
        self.inner.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._win, width=e.width))
        self.canvas.bind_all("<MouseWheel>", self._on_wheel, add="+")

    def _on_wheel(self, event):
        if not self.winfo_ismapped():
            return
        under = self.winfo_containing(event.x_root, event.y_root)
        if isinstance(under, tk.Text):
            return
        if self.canvas.winfo_height() < self.inner.winfo_reqheight():
            self.canvas.yview_scroll(int(-event.delta / 120) * 4, "units")

    def scroll_to_top(self) -> None:
        self.canvas.yview_moveto(0.0)


# --------------------------------------------------------------------------- шапка и навигация


class GradientHeader(tk.Canvas):
    def __init__(self, parent, *, height: int = 108, title: str = "Aero Launcher", subtitle: str = ""):
        super().__init__(parent, height=height, bg=BG, highlightthickness=0, bd=0)
        self._title = title
        self._subtitle = subtitle
        self._status_text = "Бот остановлен"
        self._status_color = MUTED
        self._title_font = tkfont.Font(family=FONT_SEMI, size=20)
        self._sub_font = tkfont.Font(family=FONT, size=10)
        self._status_font = tkfont.Font(family=FONT_SEMI, size=9)
        self.bind("<Configure>", lambda e: self._draw())

    def set_status(self, text: str, color: str) -> None:
        self._status_text = text
        self._status_color = color
        self._draw()

    def _draw(self):
        self.delete("all")
        w = self.winfo_width()
        h = self.winfo_height()
        if w <= 4 or h <= 4:
            return
        r = 18
        # базовый вертикальный градиент
        draw_gradient_rect(self, 0, 0, w, h, "#1a1f4a", "#0c1428")
        # мягкое цветное свечение справа
        self.create_oval(w - 380, -150, w + 70, h + 150, fill="#131c3f", outline="")
        self.create_oval(w - 210, -90, w + 40, h + 120, fill="#102244", outline="")
        # акцентная полоса слева
        for i in range(0, 56, 2):
            color = mix(ACCENT, ACCENT_2, i / 56)
            self.create_rectangle(30, 28 + i, 33, 30 + i, fill=color, outline=color)
        # заголовок
        self.create_text(52, 42, text=self._title, anchor="w", fill="#ffffff", font=self._title_font)
        self.create_text(52, 70, text=self._subtitle, anchor="w", fill="#a7b6d8", font=self._sub_font)

        # статусная пилюля справа
        label = self._status_text
        tw = self._status_font.measure(label)
        pw = tw + 52
        x2 = w - 26
        x1 = x2 - pw
        y1, y2 = 36, 70
        round_rect(self, x1, y1, x2, y2, 17, fill="#0a1122", outline="#2b3b64", width=1)
        cy = (y1 + y2) / 2
        self.create_oval(x1 + 14, cy - 4, x1 + 22, cy + 4, fill=self._status_color, outline="")
        self.create_text(x1 + 32, cy, text=label, anchor="w", fill="#e7edfb", font=self._status_font)

        # скругление углов
        mask_corner(self, "nw", w, h, r, BG)
        mask_corner(self, "ne", w, h, r, BG)
        mask_corner(self, "sw", w, h, r, BG)
        mask_corner(self, "se", w, h, r, BG)


class NavButton(tk.Canvas):
    def __init__(self, parent, *, number: str, text: str, command: Callable[[], None], bg: str = SIDEBAR, height: int = 44):
        super().__init__(parent, height=height, bg=bg, highlightthickness=0, bd=0, cursor="hand2")
        self._number = number
        self._text = text
        self._command = command
        self._active = False
        self._hover = False
        self.bind("<Configure>", lambda e: self._draw())
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<Button-1>", lambda e: self._command())

    def set_active(self, active: bool) -> None:
        if self._active != active:
            self._active = active
            self._draw()

    def _set_hover(self, value: bool) -> None:
        if self._hover != value:
            self._hover = value
            self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if w <= 2:
            return
        if self._active:
            round_rect(self, 2, 2, w - 2, h - 2, 12, fill="#141d36", outline="#26365c", width=1)
            self.create_line(18, 14, 18, h - 14, width=3, capstyle="round", fill=ACCENT)
        elif self._hover:
            round_rect(self, 2, 2, w - 2, h - 2, 12, fill="#0f1730", outline="#18243f", width=1)
        num_fg = ACCENT_2 if self._active else MUTED_DIM
        txt_fg = "#ffffff" if self._active else ("#dbe4f8" if self._hover else "#a9b6d3")
        self.create_text(34, h / 2, text=self._number, anchor="w", font=(FONT_MONO, 8, "bold"), fill=num_fg)
        self.create_text(60, h / 2, text=self._text, anchor="w", font=(FONT_SEMI if self._active else FONT, 10), fill=txt_fg)


def section_title(parent, number: str, title: str, *, bg: str = SURFACE, hint: str = "") -> tk.Frame:
    """Заголовок секции с номером в стиле «01» + название (+ подсказка справа)."""
    row = tk.Frame(parent, bg=bg)
    badge = tk.Label(row, text=number, bg="#182342", fg=ACCENT_2, font=(FONT_MONO, 8, "bold"), padx=7, pady=2)
    badge.pack(side="left")
    tk.Label(row, text=title, bg=bg, fg=TEXT, font=(FONT_SEMI, 11)).pack(side="left", padx=(10, 0))
    if hint:
        tk.Label(row, text=hint, bg=bg, fg=MUTED_DIM, font=(FONT, 9)).pack(side="right")
    return row


def field_label(parent, text: str, *, bg: str = SURFACE) -> tk.Label:
    return tk.Label(parent, text=text, bg=bg, fg="#b9c5e0", font=(FONT_SEMI, 9), anchor="w")


def hint_label(parent, text: str, *, bg: str = SURFACE) -> tk.Label:
    label = tk.Label(parent, text=text, bg=bg, fg=MUTED_DIM, font=(FONT, 8), anchor="w", justify="left")

    def _fit(event) -> None:
        width = max(120, int(event.width) - 2)
        try:
            current = int(label.cget("wraplength") or 0)
        except (tk.TclError, ValueError):
            current = 0
        if abs(current - width) > 1:
            label.configure(wraplength=width)

    label.bind("<Configure>", _fit, add="+")
    return label
