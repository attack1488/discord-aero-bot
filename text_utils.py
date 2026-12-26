"""Утилиты для нарезки длинных сообщений Discord."""

from __future__ import annotations


def _fence_state(text: str) -> tuple[bool, str | None]:
    """Возвращает (открыт ли блок кода, строка-открывашка) для текста."""
    in_fence = False
    opener: str | None = None
    for line in text.split("\n"):
        stripped = line.strip()
        if stripped.startswith("```"):
            if not in_fence:
                in_fence = True
                opener = stripped[:60]
            elif set(stripped) == {"`"}:
                in_fence = False
                opener = None
    return in_fence, (opener if in_fence else None)


def split_text(text: str, limit: int = 1990) -> list[str]:
    """Режет текст на части <= limit, по возможности сохраняя целостность блоков кода."""
    text = (text or "").strip()
    if not text:
        return []
    if len(text) <= limit:
        return [text]

    # Оставляем запас под закрытие/переоткрытие блока кода.
    inner = max(200, limit - 60)
    chunks: list[str] = []
    remaining = text
    while remaining:
        if len(remaining) <= inner:
            chunks.append(remaining)
            break
        window = remaining[:inner]
        cut = window.rfind("\n")
        if cut < inner // 3:
            cut = window.rfind(" ")
        if cut < inner // 3:
            cut = inner
        chunk = remaining[:cut].rstrip()
        remaining = remaining[cut:].lstrip("\n")
        if chunk:
            chunks.append(chunk)

    result: list[str] = []
    reopen: str | None = None
    for chunk in chunks:
        if reopen:
            chunk = f"{reopen}\n{chunk}"
        is_open, opener = _fence_state(chunk)
        if is_open:
            chunk = f"{chunk}\n```"
            reopen = opener or "```"
        else:
            reopen = None
        result.append(chunk)
    return [c for c in result if c.strip()]
