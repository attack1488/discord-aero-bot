"""Инструменты ИИ-агента для Discord и проверка прав при их вызове."""

from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Optional

import discord

log = logging.getLogger(__name__)


class ToolError(Exception):
    """Ожидаемая ошибка инструмента: текст возвращается модели."""


@dataclass
class AgentContext:
    guild: discord.Guild
    channel: Any  # TextChannel | Thread | другие каналы с send
    actor: discord.Member
    trigger_message: Optional[discord.Message] = None
    auto_moderate: bool = False


PERM_LABELS = {
    "manage_messages": "Управлять сообщениями",
    "moderate_members": "Управлять участниками (тайм-ауты)",
    "kick_members": "Выгонять участников",
    "ban_members": "Банить участников",
    "manage_channels": "Управлять каналами",
    "manage_roles": "Управлять ролями",
}


# --------------------------------------------------------------------------- helpers


def _reason(args: dict[str, Any]) -> str:
    return (str(args.get("reason") or "Действие ИИ-ассистента").strip() or "Действие ИИ-ассистента")[:400]


def _opt_bool(value: Any) -> Optional[bool]:
    if value is None or value == "":
        return None
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    return str(value).strip().lower() in ("1", "true", "yes", "on", "да")


def _int_arg(args: dict[str, Any], key: str, default: int, lo: int, hi: int, label: str) -> int:
    raw = args.get(key, default)
    if raw is None or raw == "":
        raw = default
    try:
        value = int(str(raw).strip())
    except (TypeError, ValueError):
        raise ToolError(f"Параметр {label} должен быть целым числом.")
    if not lo <= value <= hi:
        raise ToolError(f"Параметр {label} должен быть в диапазоне {lo}…{hi}.")
    return value


def _has_perm(ctx: AgentContext, perm: str) -> bool:
    member = ctx.actor
    if member.id == ctx.guild.owner_id:
        return True
    guild_perms = getattr(member, "guild_permissions", None)
    if guild_perms is None:
        return False
    return bool(getattr(guild_perms, perm, False))


def _require_perm(ctx: AgentContext, perm: str) -> None:
    if _has_perm(ctx, perm):
        return
    label = PERM_LABELS.get(perm, perm)
    raise ToolError(f"Недостаточно прав: у автора запроса нет разрешения «{label}» ({perm}).")


def _moderation_allowed(ctx: AgentContext, target_id: int, perm: str) -> None:
    """Право на модерацию: либо у автора запроса есть разрешение, либо это автономная модерация нарушителя."""
    if _has_perm(ctx, perm):
        return
    trigger = ctx.trigger_message
    if ctx.auto_moderate and trigger is not None and ctx.actor.id == trigger.author.id == target_id:
        return
    label = PERM_LABELS.get(perm, perm)
    if ctx.auto_moderate:
        raise ToolError(
            f"Недостаточно прав: нужно разрешение «{label}» ({perm}). "
            "Автономная модерация может действовать только против автора текущего сообщения."
        )
    raise ToolError(f"Недостаточно прав: у автора запроса нет разрешения «{label}» ({perm}).")


def _ensure_bot_hierarchy(ctx: AgentContext, member: discord.Member, action: str) -> None:
    """Discord разрешает модерацию, только если высшая роль бота строго выше роли участника."""
    me = ctx.guild.me
    if me is None or member.id == me.id or member.id == ctx.guild.owner_id:
        return
    if member.top_role >= me.top_role:
        raise ToolError(
            f"Discord не разрешает {action}: высшая роль участника {member.display_name} — "
            f"«{member.top_role.name}» (позиция {member.top_role.position}), а высшая роль бота — "
            f"«{me.top_role.name}» (позиция {me.top_role.position}). "
            "Подними роль бота в списке ролей выше роли участника: права администратора не обходят иерархию ролей."
        )


def _clean_channel_name(raw: str) -> str:
    name = re.sub(r"\s+", "-", (raw or "").strip().lower())
    name = re.sub(r"[^\w\-\u0400-\u04FF]", "", name)
    name = re.sub(r"-{2,}", "-", name).strip("-")
    return name[:100]


async def resolve_member(ctx: AgentContext, value: Any) -> discord.Member:
    text = str(value or "").strip()
    if not text:
        raise ToolError("Не указан участник.")
    match = re.fullmatch(r"<@!?(\d+)>", text)
    if match:
        text = match.group(1)
    if text.isdigit():
        member = ctx.guild.get_member(int(text))
        if member is not None:
            return member
        try:
            return await ctx.guild.fetch_member(int(text))
        except discord.NotFound:
            raise ToolError(f"Участник с ID {text} не найден на сервере.")
    low = text.lstrip("@").lower()
    members = ctx.guild.members
    exact = [
        m
        for m in members
        if m.name.lower() == low
        or m.display_name.lower() == low
        or (m.global_name is not None and m.global_name.lower() == low)
    ]
    if len(exact) == 1:
        return exact[0]
    matches = exact or [
        m
        for m in members
        if low in m.name.lower()
        or low in m.display_name.lower()
        or (m.global_name is not None and low in m.global_name.lower())
    ]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ToolError(f"Участник «{text}» не найден. Укажи упоминание или числовой ID.")
    names = ", ".join(f"{m.display_name} ({m.id})" for m in matches[:8])
    raise ToolError(f"Под «{text}» подходят несколько участников: {names}. Укажи ID или упоминание.")


async def resolve_text_channel(ctx: AgentContext, value: Any) -> discord.TextChannel:
    text = str(value or "").strip()
    if not text:
        channel = ctx.channel
        if isinstance(channel, discord.TextChannel):
            return channel
        raise ToolError("Не удалось определить текущий текстовый канал — укажи канал явно.")
    match = re.fullmatch(r"<#(\d+)>", text)
    if match:
        text = match.group(1)
    if text.isdigit():
        channel = ctx.guild.get_channel(int(text))
        if channel is None:
            try:
                channel = await ctx.guild.fetch_channel(int(text))
            except discord.NotFound:
                raise ToolError(f"Канал с ID {text} не найден.")
        if not isinstance(channel, discord.TextChannel):
            raise ToolError("Это не обычный текстовый канал.")
        return channel
    low = text.lstrip("#").lower()
    channels = ctx.guild.text_channels
    exact = [c for c in channels if c.name.lower() == low]
    if len(exact) == 1:
        return exact[0]
    matches = exact or [c for c in channels if low in c.name.lower()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ToolError(f"Текстовый канал «{text}» не найден.")
    names = ", ".join(f"#{c.name} ({c.id})" for c in matches[:8])
    raise ToolError(f"Под «{text}» подходят несколько каналов: {names}. Укажи ID или упоминание.")


def resolve_category(ctx: AgentContext, value: Any) -> Optional[discord.CategoryChannel]:
    text = str(value or "").strip()
    if not text:
        return None
    low = text.lstrip("#").lower()
    if low.isdigit():
        channel = ctx.guild.get_channel(int(low))
        if isinstance(channel, discord.CategoryChannel):
            return channel
        raise ToolError(f"Категория с ID {low} не найдена.")
    categories = ctx.guild.categories
    exact = [c for c in categories if c.name.lower() == low]
    if len(exact) == 1:
        return exact[0]
    matches = exact or [c for c in categories if low in c.name.lower()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ToolError(f"Категория «{text}» не найдена.")
    names = ", ".join(f"{c.name} ({c.id})" for c in matches[:8])
    raise ToolError(f"Под «{text}» подходят несколько категорий: {names}. Укажи ID.")


def resolve_role(ctx: AgentContext, value: Any) -> discord.Role:
    text = str(value or "").strip()
    if not text:
        raise ToolError("Не указана роль.")
    match = re.fullmatch(r"<@&(\d+)>", text)
    if match:
        text = match.group(1)
    if text.isdigit():
        role = ctx.guild.get_role(int(text))
        if role is None:
            raise ToolError(f"Роль с ID {text} не найдена.")
        return role
    low = text.lstrip("@").lower()
    roles = ctx.guild.roles
    exact = [r for r in roles if r.name.lower() == low]
    if len(exact) == 1:
        return exact[0]
    matches = exact or [r for r in roles if low in r.name.lower()]
    if len(matches) == 1:
        return matches[0]
    if not matches:
        raise ToolError(f"Роль «{text}» не найдена.")
    names = ", ".join(f"{r.name} ({r.id})" for r in matches[:8])
    raise ToolError(f"Под «{text}» подходят несколько ролей: {names}. Укажи ID или упоминание.")


def _parse_color(value: Any) -> Optional[discord.Colour]:
    if value is None or str(value).strip() == "":
        return None
    text = str(value).strip().lstrip("#")
    if not re.fullmatch(r"[0-9a-fA-F]{6}", text):
        raise ToolError("Цвет укажи в формате #RRGGBB, например #5865F2.")
    return discord.Colour(int(text, 16))


# --------------------------------------------------------------------------- tools


async def _delete_message(ctx: AgentContext, args: dict[str, Any]) -> str:
    raw_id = str(args.get("message_id") or "").strip()
    if not raw_id.isdigit():
        raise ToolError("message_id должен быть числовым ID сообщения.")
    channel = ctx.channel
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        raise ToolError("Удалять сообщения можно только в текстовом канале или ветке.")
    try:
        target = await channel.fetch_message(int(raw_id))
    except discord.NotFound:
        raise ToolError("Сообщение не найдено в текущем канале.")
    allowed = _has_perm(ctx, "manage_messages")
    if not allowed and ctx.auto_moderate and ctx.trigger_message is not None:
        allowed = target.author.id == ctx.trigger_message.author.id == ctx.actor.id
    if not allowed:
        _require_perm(ctx, "manage_messages")
    await target.delete()
    return f"Сообщение {raw_id} от {target.author.display_name} удалено."


async def _purge_messages(ctx: AgentContext, args: dict[str, Any]) -> str:
    count = _int_arg(args, "count", 10, 1, 200, "count")
    channel = ctx.channel
    if not isinstance(channel, (discord.TextChannel, discord.Thread)):
        raise ToolError("Массовое удаление доступно только в текстовом канале или ветке.")
    user_value = args.get("user")
    target_member = await resolve_member(ctx, user_value) if user_value else None
    contains = str(args.get("contains") or "").strip().lower()
    reason = _reason(args)

    if not _has_perm(ctx, "manage_messages"):
        allowed = (
            ctx.auto_moderate
            and ctx.trigger_message is not None
            and target_member is not None
            and target_member.id == ctx.trigger_message.author.id == ctx.actor.id
        )
        if not allowed:
            _require_perm(ctx, "manage_messages")

    def check(message: discord.Message) -> bool:
        if target_member is not None and message.author.id != target_member.id:
            return False
        if contains and contains not in message.content.lower():
            return False
        return True

    deleted = await channel.purge(limit=count, check=check, bulk=True, reason=reason)
    return f"Удалено сообщений: {len(deleted)} (просмотрено до {count} последних сообщений канала)."


async def _timeout_member(ctx: AgentContext, args: dict[str, Any]) -> str:
    member = await resolve_member(ctx, args.get("member"))
    minutes = _int_arg(args, "minutes", 10, 1, 40320, "minutes")
    reason = _reason(args)
    if member.id == ctx.guild.owner_id:
        raise ToolError("Нельзя выдать тайм-аут владельцу сервера.")
    me = ctx.guild.me
    if me is not None and member.id == me.id:
        raise ToolError("Нельзя выдать тайм-аут самому боту.")
    _moderation_allowed(ctx, member.id, "moderate_members")
    _ensure_bot_hierarchy(ctx, member, "выдать тайм-аут")
    await member.timeout(timedelta(minutes=minutes), reason=reason)
    return f"Участнику {member.display_name} ({member.id}) выдан тайм-аут на {minutes} мин. Причина: {reason}"


async def _kick_member(ctx: AgentContext, args: dict[str, Any]) -> str:
    member = await resolve_member(ctx, args.get("member"))
    reason = _reason(args)
    if member.id == ctx.guild.owner_id:
        raise ToolError("Нельзя кикнуть владельца сервера.")
    me = ctx.guild.me
    if me is not None and member.id == me.id:
        raise ToolError("Нельзя кикнуть самого бота.")
    _moderation_allowed(ctx, member.id, "kick_members")
    _ensure_bot_hierarchy(ctx, member, "кикнуть участника")
    await member.kick(reason=reason)
    return f"Участник {member.display_name} ({member.id}) кикнут. Причина: {reason}"


async def _ban_member(ctx: AgentContext, args: dict[str, Any]) -> str:
    member = await resolve_member(ctx, args.get("member"))
    reason = _reason(args)
    delete_seconds = _int_arg(args, "delete_message_seconds", 0, 0, 604800, "delete_message_seconds")
    if member.id == ctx.guild.owner_id:
        raise ToolError("Нельзя забанить владельца сервера.")
    me = ctx.guild.me
    if me is not None and member.id == me.id:
        raise ToolError("Нельзя забанить самого бота.")
    _moderation_allowed(ctx, member.id, "ban_members")
    _ensure_bot_hierarchy(ctx, member, "забанить участника")
    await ctx.guild.ban(member, reason=reason, delete_message_seconds=delete_seconds)
    extra = f", сообщения за последние {delete_seconds} сек. удалены" if delete_seconds else ""
    return f"Участник {member.display_name} ({member.id}) забанен{extra}. Причина: {reason}"


async def _create_text_channel(ctx: AgentContext, args: dict[str, Any]) -> str:
    _require_perm(ctx, "manage_channels")
    name = _clean_channel_name(str(args.get("name") or ""))
    if not name:
        raise ToolError("Нужно указать корректное название канала.")
    category = resolve_category(ctx, args.get("category"))
    kwargs: dict[str, Any] = {"category": category, "reason": _reason(args)}
    topic = str(args.get("topic") or "").strip()
    if topic:
        kwargs["topic"] = topic[:1024]
    channel = await ctx.guild.create_text_channel(name, **kwargs)
    where = f" в категории «{category.name}»" if category else ""
    return f"Создан текстовый канал {channel.mention} ({channel.id}){where}."


async def _edit_channel(ctx: AgentContext, args: dict[str, Any]) -> str:
    _require_perm(ctx, "manage_channels")
    channel = await resolve_text_channel(ctx, args.get("channel"))
    kwargs: dict[str, Any] = {}
    changes: list[str] = []
    if args.get("name") not in (None, ""):
        name = _clean_channel_name(str(args.get("name")))
        if not name:
            raise ToolError("Некорректное название канала.")
        kwargs["name"] = name
        changes.append(f"название → {name}")
    if args.get("topic") is not None:
        topic = str(args.get("topic") or "").strip()[:1024]
        kwargs["topic"] = topic
        changes.append("тема обновлена")
    if args.get("slowmode_seconds") is not None:
        slow = _int_arg(args, "slowmode_seconds", 0, 0, 21600, "slowmode_seconds")
        kwargs["slowmode_delay"] = slow
        changes.append(f"slowmode → {slow} сек.")
    if not kwargs:
        raise ToolError("Не переданы поля для изменения: name, topic или slowmode_seconds.")
    kwargs["reason"] = _reason(args)
    await channel.edit(**kwargs)
    return f"Канал #{channel.name} ({channel.id}) обновлён: " + "; ".join(changes) + "."


async def _create_role(ctx: AgentContext, args: dict[str, Any]) -> str:
    _require_perm(ctx, "manage_roles")
    name = str(args.get("name") or "").strip()[:100]
    if not name:
        raise ToolError("Нужно указать название роли.")
    color = _parse_color(args.get("color"))
    kwargs: dict[str, Any] = {"name": name, "reason": _reason(args)}
    if color is not None:
        kwargs["colour"] = color
    hoist = _opt_bool(args.get("hoist"))
    if hoist is not None:
        kwargs["hoist"] = hoist
    mentionable = _opt_bool(args.get("mentionable"))
    if mentionable is not None:
        kwargs["mentionable"] = mentionable
    role = await ctx.guild.create_role(**kwargs)
    return f"Создана роль «{role.name}» ({role.id})."


async def _add_role(ctx: AgentContext, args: dict[str, Any]) -> str:
    _require_perm(ctx, "manage_roles")
    member = await resolve_member(ctx, args.get("member"))
    role = resolve_role(ctx, args.get("role"))
    if role.is_default() or not role.is_assignable():
        raise ToolError("Эту роль нельзя выдавать вручную (роль @everyone или управляется интеграцией).")
    me = ctx.guild.me
    if me is not None and role >= me.top_role:
        raise ToolError("Роль выше или равна высшей роли бота — Discord не позволит её выдать.")
    _ensure_bot_hierarchy(ctx, member, "выдать роль участнику")
    await member.add_roles(role, reason=_reason(args))
    return f"Роль «{role.name}» выдана участнику {member.display_name} ({member.id})."


async def _remove_role(ctx: AgentContext, args: dict[str, Any]) -> str:
    _require_perm(ctx, "manage_roles")
    member = await resolve_member(ctx, args.get("member"))
    role = resolve_role(ctx, args.get("role"))
    if role.is_default() or not role.is_assignable():
        raise ToolError("Эту роль нельзя снять вручную (роль @everyone или управляется интеграцией).")
    me = ctx.guild.me
    if me is not None and role >= me.top_role:
        raise ToolError("Роль выше или равна высшей роли бота — Discord не позволит её снять.")
    _ensure_bot_hierarchy(ctx, member, "снять роль с участника")
    await member.remove_roles(role, reason=_reason(args))
    return f"Роль «{role.name}» снята с участника {member.display_name} ({member.id})."


async def _get_server_info(ctx: AgentContext, _args: dict[str, Any]) -> str:
    guild = ctx.guild
    owner = guild.owner.display_name if guild.owner is not None else f"ID {guild.owner_id}"
    lines = [
        f"Сервер: {guild.name} (id {guild.id})",
        f"Владелец: {owner}",
        f"Участников: {guild.member_count}",
        f"Создан: {guild.created_at:%Y-%m-%d}",
        "Каналы:",
    ]
    for category in guild.categories:
        names = ", ".join(f"#{c.name} ({c.id})" for c in category.channels)
        lines.append(f"- {category.name} [{category.id}]: {names or '—'}")
    orphans = [
        c for c in guild.channels if c.category is None and not isinstance(c, discord.CategoryChannel)
    ]
    if orphans:
        lines.append("- Без категории: " + ", ".join(f"#{c.name} ({c.id})" for c in orphans))
    roles = [r for r in reversed(guild.roles) if not r.is_default()]
    lines.append("Роли (по старшинству): " + (", ".join(f"{r.name} ({r.id})" for r in roles[:50]) or "—"))
    return "\n".join(lines)[:6000]


async def _list_members(ctx: AgentContext, args: dict[str, Any]) -> str:
    query = str(args.get("query") or "").strip().lower()
    limit = _int_arg(args, "limit", 25, 1, 50, "limit")
    members = []
    for member in ctx.guild.members:
        if query:
            haystack = [member.name.lower(), member.display_name.lower(), str(member.id)]
            if member.global_name:
                haystack.append(member.global_name.lower())
            if not any(query in item for item in haystack):
                continue
        members.append(member)
    total = len(members)
    lines = []
    for member in members[:limit]:
        roles = ", ".join(r.name for r in member.roles if not r.is_default()) or "—"
        bot_mark = " [бот]" if member.bot else ""
        lines.append(f"{member.display_name}{bot_mark} | @{member.name} | id {member.id} | роли: {roles}")
    header = f"Найдено участников: {total}, показано: {min(total, limit)}"
    if not ctx.guild.chunked:
        header += " (кэш участников неполный — включи SERVER MEMBERS INTENT)"
    return header + ("\n" + "\n".join(lines) if lines else "")


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    schema: dict[str, Any] = {"type": "object", "properties": properties, "additionalProperties": False}
    if required:
        schema["required"] = required
    return schema


def _fn(name: str, description: str, properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": _schema(properties, required),
        },
    }


TOOLS: list[dict[str, Any]] = [
    _fn(
        "delete_message",
        "Удалить одно сообщение в текущем канале по его ID. Нужно разрешение «Управлять сообщениями» либо автономная модерация сообщения его автора.",
        {"message_id": {"type": "string", "description": "Числовой ID сообщения в текущем канале."}},
        ["message_id"],
    ),
    _fn(
        "purge_messages",
        "Массово удалить последние сообщения в текущем канале, при необходимости только от указанного участника и/или содержащие подстроку.",
        {
            "count": {"type": "integer", "minimum": 1, "maximum": 200, "description": "Сколько последних сообщений просмотреть (1–200)."},
            "user": {"type": "string", "description": "Необязательно: упоминание, ID или имя участника — удалять только его сообщения."},
            "contains": {"type": "string", "description": "Необязательно: удалять только сообщения, содержащие эту подстроку."},
            "reason": {"type": "string", "description": "Причина для журнала аудита."},
        },
    ),
    _fn(
        "timeout_member",
        "Выдать участнику тайм-аут (мут). Нужно разрешение «Управлять участниками» либо автономная модерация автора текущего сообщения.",
        {
            "member": {"type": "string", "description": "Упоминание, ID или имя участника."},
            "minutes": {"type": "integer", "minimum": 1, "maximum": 40320, "description": "Длительность в минутах (1–40320)."},
            "reason": {"type": "string", "description": "Причина."},
        },
        ["member", "minutes"],
    ),
    _fn(
        "kick_member",
        "Кикнуть участника с сервера. Нужно разрешение «Выгонять участников» либо автономная модерация автора текущего сообщения.",
        {
            "member": {"type": "string", "description": "Упоминание, ID или имя участника."},
            "reason": {"type": "string", "description": "Причина."},
        },
        ["member"],
    ),
    _fn(
        "ban_member",
        "Забанить участника на сервере. Нужно разрешение «Банить участников» либо автономная модерация автора текущего сообщения.",
        {
            "member": {"type": "string", "description": "Упоминание, ID или имя участника."},
            "reason": {"type": "string", "description": "Причина."},
            "delete_message_seconds": {"type": "integer", "minimum": 0, "maximum": 604800, "description": "Необязательно: удалить сообщения участника за последние N секунд (0–604800)."},
        },
        ["member"],
    ),
    _fn(
        "create_text_channel",
        "Создать текстовый канал на сервере. Нужно разрешение «Управлять каналами».",
        {
            "name": {"type": "string", "description": "Название канала."},
            "topic": {"type": "string", "description": "Необязательно: тема канала."},
            "category": {"type": "string", "description": "Необязательно: название или ID категории."},
            "reason": {"type": "string", "description": "Причина."},
        },
        ["name"],
    ),
    _fn(
        "edit_channel",
        "Изменить текстовый канал: название, тему, slowmode. Нужно разрешение «Управлять каналами».",
        {
            "channel": {"type": "string", "description": "Необязательно: канал (упоминание, ID, название); по умолчанию текущий."},
            "name": {"type": "string", "description": "Необязательно: новое название."},
            "topic": {"type": "string", "description": "Необязательно: новая тема канала (пустая строка очищает)."},
            "slowmode_seconds": {"type": "integer", "minimum": 0, "maximum": 21600, "description": "Необязательно: задержка slowmode в секундах (0–21600)."},
            "reason": {"type": "string", "description": "Причина."},
        },
    ),
    _fn(
        "create_role",
        "Создать роль на сервере. Нужно разрешение «Управлять ролями».",
        {
            "name": {"type": "string", "description": "Название роли."},
            "color": {"type": "string", "description": "Необязательно: цвет #RRGGBB."},
            "hoist": {"type": "boolean", "description": "Необязательно: отображать роль отдельно в списке участников."},
            "mentionable": {"type": "boolean", "description": "Необязательно: разрешить упоминание роли."},
            "reason": {"type": "string", "description": "Причина."},
        },
        ["name"],
    ),
    _fn(
        "add_role",
        "Выдать роль участнику. Нужно разрешение «Управлять ролями».",
        {
            "member": {"type": "string", "description": "Упоминание, ID или имя участника."},
            "role": {"type": "string", "description": "Упоминание, ID или название роли."},
            "reason": {"type": "string", "description": "Причина."},
        },
        ["member", "role"],
    ),
    _fn(
        "remove_role",
        "Снять роль с участника. Нужно разрешение «Управлять ролями».",
        {
            "member": {"type": "string", "description": "Упоминание, ID или имя участника."},
            "role": {"type": "string", "description": "Упоминание, ID или название роли."},
            "reason": {"type": "string", "description": "Причина."},
        },
        ["member", "role"],
    ),
    _fn(
        "get_server_info",
        "Получить информацию о сервере: название, владелец, число участников, категории, каналы и роли.",
        {},
    ),
    _fn(
        "list_members",
        "Найти участников сервера по имени/нику/ID и показать их роли.",
        {
            "query": {"type": "string", "description": "Необязательно: подстрока имени, ника или ID."},
            "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Сколько участников показать (1–50)."},
        },
    ),
]


_HANDLERS = {
    "delete_message": _delete_message,
    "purge_messages": _purge_messages,
    "timeout_member": _timeout_member,
    "kick_member": _kick_member,
    "ban_member": _ban_member,
    "create_text_channel": _create_text_channel,
    "edit_channel": _edit_channel,
    "create_role": _create_role,
    "add_role": _add_role,
    "remove_role": _remove_role,
    "get_server_info": _get_server_info,
    "list_members": _list_members,
}


def _parse_args(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if raw_args is None:
        return {}
    text = str(raw_args).strip()
    if not text:
        return {}
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ToolError(f"Некорректный JSON аргументов: {exc.msg}") from exc
    if not isinstance(parsed, dict):
        raise ToolError("Аргументы инструмента должны быть JSON-объектом.")
    return parsed


async def execute_tool(ctx: AgentContext, name: str, raw_args: Any) -> str:
    """Выполняет инструмент и всегда возвращает строку для модели (ошибки не пробрасываются)."""
    try:
        handler = _HANDLERS.get(name)
        if handler is None:
            raise ToolError(f"Неизвестный инструмент: {name}")
        args = _parse_args(raw_args)
        return await handler(ctx, args)
    except ToolError as exc:
        return f"Ошибка: {exc}"
    except discord.Forbidden:
        log.warning("Инструмент %s: Discord вернул 403 Forbidden", name)
        return "Ошибка: у бота недостаточно прав для этого действия (Discord вернул 403 Forbidden)."
    except discord.NotFound:
        return "Ошибка: объект не найден — возможно, он уже удалён или недоступен."
    except discord.HTTPException as exc:
        return f"Ошибка Discord API ({exc.status}): {str(getattr(exc, 'text', exc))[:300]}"
    except Exception as exc:  # noqa: BLE001 - ошибка должна дойти до модели, а не уронить обработчик
        log.exception("Инструмент %s завершился с ошибкой", name)
        return f"Ошибка выполнения: {type(exc).__name__}: {exc}"
