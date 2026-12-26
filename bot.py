"""Точка входа: Discord-бот с ИИ-агентом, памятью, инструментами и веб-панелью."""

from __future__ import annotations

import asyncio
import logging
import re
import sys
import time
from typing import Optional

import aiohttp
import discord
from discord import app_commands
from discord.ext import commands

from config import ConfigError, RuntimeSettings, Settings, SettingsStore, load_settings
from llm import Agent, LLMError
from memory import Memory
from text_utils import split_text
from tools import AgentContext
from web import start_web_server

log = logging.getLogger(__name__)

IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")


class DiscordAgentBot(commands.Bot):
    def __init__(self, settings: Settings, initial_runtime: RuntimeSettings):
        intents = discord.Intents.default()
        intents.guilds = True
        intents.message_content = True
        intents.members = True
        super().__init__(
            command_prefix=commands.when_mentioned,
            intents=intents,
            help_command=None,
            allowed_mentions=discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=False),
            chunk_guilds_at_startup=True,
        )
        self.settings = settings
        self.started_at = time.time()
        self.memory = Memory(settings.db_path, keep_per_channel=settings.history_keep)
        self.store = SettingsStore(self.memory, initial_runtime)
        self.http_session: Optional[aiohttp.ClientSession] = None
        self.agent: Optional[Agent] = None
        self.web_runner = None
        self._channel_locks: dict[int, asyncio.Lock] = {}
        self._register_commands()

    # ------------------------------------------------------------------ lifecycle

    async def setup_hook(self) -> None:
        self.http_session = aiohttp.ClientSession()
        self.agent = Agent(self.settings, self.store, self.memory, self.http_session)

        if self.settings.web_enabled:
            if not self.settings.admin_password:
                log.warning("ADMIN_PASSWORD не задан — веб-панель отключена.")
            else:
                try:
                    self.web_runner = await start_web_server(self, self.settings)
                except OSError as exc:
                    log.error(
                        "Не удалось запустить веб-панель на %s:%s: %s",
                        self.settings.web_host,
                        self.settings.web_port,
                        exc,
                    )
        else:
            log.info("Веб-панель отключена (WEB_ENABLED=false).")

        try:
            if self.settings.sync_guild_id:
                guild = discord.Object(id=self.settings.sync_guild_id)
                self.tree.copy_global_to(guild=guild)
                synced = await self.tree.sync(guild=guild)
                log.info("Slash-команды синхронизированы для сервера %s: %d", self.settings.sync_guild_id, len(synced))
            else:
                synced = await self.tree.sync()
                log.info("Глобальные slash-команды синхронизированы: %d (могут появиться в течение часа).", len(synced))
        except discord.HTTPException as exc:
            log.error("Не удалось синхронизировать slash-команды: %s", exc)

    async def close(self) -> None:
        if self.web_runner is not None:
            try:
                await self.web_runner.cleanup()
            except Exception:  # noqa: BLE001
                log.exception("Ошибка остановки веб-панели")
            self.web_runner = None
        if self.http_session is not None and not self.http_session.closed:
            await self.http_session.close()
        self.memory.close()
        await super().close()

    async def on_ready(self) -> None:
        log.info(
            "Бот в сети: %s (id %s); серверов: %d",
            self.user,
            getattr(self.user, "id", "?"),
            len(self.guilds),
        )

    # ------------------------------------------------------------------ slash commands

    def _register_commands(self) -> None:
        tree = self.tree

        @tree.command(name="ask", description="Спросить ИИ-помощника (может выполнять действия на сервере)")
        @app_commands.describe(prompt="Запрос для ИИ")
        async def ask_command(interaction: discord.Interaction, prompt: app_commands.Range[str, 1, 2000]):
            await self._slash_ask(interaction, prompt)

        @tree.command(name="reset", description="Очистить память ИИ в текущем канале")
        async def reset_command(interaction: discord.Interaction):
            await self._slash_reset(interaction)

        @tree.command(name="status", description="Показать состояние ИИ-бота и текущие настройки")
        async def status_command(interaction: discord.Interaction):
            await self._slash_status(interaction)

    def _member_can(self, member: discord.Member, perm: str) -> bool:
        if member.id == member.guild.owner_id:
            return True
        return bool(getattr(member.guild_permissions, perm, False))

    async def _slash_ask(self, interaction: discord.Interaction, prompt: str) -> None:
        guild = interaction.guild
        channel = interaction.channel
        if guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Команда работает только на сервере.", ephemeral=True)
            return
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            await interaction.response.send_message("Команда работает только в текстовом канале или ветке.", ephemeral=True)
            return
        assert self.agent is not None

        await interaction.response.defer(thinking=True)
        cfg = self.store.get()
        ctx = AgentContext(guild=guild, channel=channel, actor=interaction.user, trigger_message=None, auto_moderate=False)
        lock = self._channel_locks.setdefault(channel.id, asyncio.Lock())
        if lock.locked():
            await interaction.followup.send("Я ещё обрабатываю предыдущее сообщение в этом канале — попробуй чуть позже.")
            return

        try:
            async with lock:
                async with channel.typing():
                    reply = await self.agent.respond(ctx, prompt)
        except LLMError as exc:
            log.error("Ошибка LLM (/ask): %s", exc)
            await interaction.followup.send("Не смог получить ответ от модели. Подробности в логе бота.")
            return
        except Exception:  # noqa: BLE001
            log.exception("Ошибка обработки /ask")
            await interaction.followup.send("Внутренняя ошибка при обработке запроса. Подробности в логе бота.")
            return

        allowed = discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=False)
        for chunk in split_text(reply, 1990) or ["(пустой ответ)"]:
            try:
                await interaction.followup.send(chunk, allowed_mentions=allowed)
            except discord.HTTPException as exc:
                log.error("Не удалось отправить ответ на /ask: %s", exc)
                break
        log.info("/ask от %s в #%s: модель=%s", interaction.user, getattr(channel, "name", "?"), cfg.llm_model)

    async def _slash_reset(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        channel = interaction.channel
        if guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Команда работает только на сервере.", ephemeral=True)
            return
        if not isinstance(channel, (discord.TextChannel, discord.Thread)):
            await interaction.response.send_message("Команда работает только в текстовом канале или ветке.", ephemeral=True)
            return
        if not self._member_can(interaction.user, "manage_messages"):
            await interaction.response.send_message("Нужно разрешение «Управлять сообщениями».", ephemeral=True)
            return
        deleted = self.memory.clear_channel(channel.id)
        log.info("Память канала %s очищена по /reset (%d сообщений).", channel.id, deleted)
        await interaction.response.send_message(
            f"Память ИИ в этом канале очищена (удалено сообщений: {deleted}).", ephemeral=True
        )

    async def _slash_status(self, interaction: discord.Interaction) -> None:
        guild = interaction.guild
        channel = interaction.channel
        if guild is None or not isinstance(interaction.user, discord.Member):
            await interaction.response.send_message("Команда работает только на сервере.", ephemeral=True)
            return
        cfg = self.store.get()
        count = self.memory.count_messages(channel.id) if channel is not None else 0
        lines = [
            f"**{cfg.bot_name}** — режим ответов: `{cfg.respond_mode}`",
            f"Автономная модерация: {'вкл' if cfg.auto_moderate else 'выкл'}; инструменты: {'вкл' if cfg.enable_tools else 'выкл'}; картинки: {'вкл' if cfg.enable_images else 'выкл'}",
            f"Модель: `{cfg.llm_model}` (temperature {cfg.llm_temperature:g}, max_tokens {cfg.llm_max_tokens})",
            f"Память этого канала: {count} сообщений; в промпт идёт до {cfg.history_limit}",
            f"Разрешённые каналы: {', '.join(cfg.allowed_channels) or 'все'}; игнорируемые: {', '.join(cfg.ignored_channels) or 'нет'}",
        ]
        await interaction.response.send_message("\n".join(lines), ephemeral=True)

    # ------------------------------------------------------------------ message handling

    @staticmethod
    def _channel_keys(channel: object) -> set[str]:
        keys: set[str] = set()

        def add(obj: object) -> None:
            if obj is None:
                return
            cid = getattr(obj, "id", None)
            if cid is not None:
                keys.add(str(cid))
            name = getattr(obj, "name", None)
            if name:
                keys.add(str(name).lower())
            category = getattr(obj, "category", None)
            if category is not None:
                cat_id = getattr(category, "id", None)
                if cat_id is not None:
                    keys.add(str(cat_id))
                cat_name = getattr(category, "name", None)
                if cat_name:
                    keys.add(str(cat_name).lower())

        add(channel)
        parent = getattr(channel, "parent", None)
        if parent is not None:
            add(parent)
        return keys

    def _channel_selected(self, channel: object) -> bool:
        cfg = self.store.get()
        keys = self._channel_keys(channel)
        if keys & set(cfg.ignored_channels):
            return False
        if cfg.allowed_channels and not (keys & set(cfg.allowed_channels)):
            return False
        return True

    def _clean_text(self, message: discord.Message) -> str:
        text = message.content or ""
        if self.user is not None:
            text = re.sub(rf"<@!?{self.user.id}>", " ", text)
        text = re.sub(r"[ \t]{2,}", " ", text)
        return text.strip()

    async def _is_reply_to_me(self, message: discord.Message) -> bool:
        reference = message.reference
        if reference is None or self.user is None:
            return False
        resolved = reference.resolved
        if isinstance(resolved, discord.Message):
            return resolved.author.id == self.user.id
        if reference.message_id is None:
            return False
        try:
            target = await message.channel.fetch_message(reference.message_id)
        except (discord.HTTPException, AttributeError):
            return False
        return target.author.id == self.user.id

    def _image_urls(self, message: discord.Message) -> list[str]:
        cfg = self.store.get()
        if not cfg.enable_images:
            return []
        urls: list[str] = []
        for attachment in message.attachments:
            content_type = (attachment.content_type or "").lower()
            is_image = content_type.startswith("image/") or attachment.filename.lower().endswith(IMAGE_EXTENSIONS)
            if is_image and attachment.size <= 10 * 1024 * 1024:
                urls.append(attachment.url)
            if len(urls) >= 4:
                break
        return urls

    async def _safe_send(self, channel: object, text: str) -> None:
        allowed = discord.AllowedMentions(everyone=False, roles=False, users=True, replied_user=False)
        try:
            for chunk in split_text(text, 1990):
                await channel.send(chunk, allowed_mentions=allowed)  # type: ignore[attr-defined]
        except discord.HTTPException as exc:
            log.error("Не удалось отправить сообщение в канал %s: %s", getattr(channel, "id", "?"), exc)

    async def on_message(self, message: discord.Message) -> None:
        if self.user is None or message.author.bot or message.webhook_id is not None:
            return
        guild = message.guild
        channel = message.channel
        if guild is None or not isinstance(channel, (discord.TextChannel, discord.Thread)):
            return
        if not self._channel_selected(channel):
            return

        cfg = self.store.get()
        mentioned = self.user in message.mentions
        if not mentioned and message.reference is not None:
            mentioned = await self._is_reply_to_me(message)
        if cfg.respond_mode == "mention" and not mentioned:
            return

        text = self._clean_text(message)
        images = self._image_urls(message)
        if not text and not images and not mentioned:
            return
        assert self.agent is not None

        ctx = AgentContext(
            guild=guild,
            channel=channel,
            actor=message.author,
            trigger_message=message,
            auto_moderate=cfg.auto_moderate,
        )
        lock = self._channel_locks.setdefault(channel.id, asyncio.Lock())
        if lock.locked():
            log.info("Пропуск сообщения %s: канал %s ещё обрабатывается.", message.id, channel.id)
            return

        try:
            async with lock:
                async with channel.typing():
                    reply = await self.agent.respond(ctx, text, images=images)
        except LLMError as exc:
            log.error("Ошибка LLM: %s", exc)
            await self._safe_send(channel, "Не смог получить ответ от модели. Подробности в логе бота.")
            return
        except Exception:  # noqa: BLE001
            log.exception("Ошибка обработки сообщения %s", message.id)
            return

        if reply:
            await self._safe_send(channel, reply)


def _configure_logging(level: str) -> None:
    numeric = getattr(logging, level.upper(), logging.INFO)
    logging.basicConfig(
        level=numeric,
        format="%(asctime)s %(levelname)-8s %(name)s: %(message)s",
        datefmt="%H:%M:%S",
        force=True,
    )
    logging.getLogger("discord").setLevel(logging.WARNING)
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)


def main() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
        except (AttributeError, OSError):
            pass

    try:
        settings, runtime = load_settings()
    except ConfigError as exc:
        print(f"Ошибка конфигурации: {exc}")
        sys.exit(1)

    _configure_logging(settings.log_level)
    bot = DiscordAgentBot(settings, runtime)
    try:
        bot.run(settings.discord_token, log_handler=None)
    except discord.LoginFailure:
        log.error("Discord отклонил токен (DISCORD_TOKEN). Проверь значение в .env.")
        sys.exit(1)
    except discord.PrivilegedIntentsRequired:
        log.error(
            "Включи MESSAGE CONTENT INTENT и SERVER MEMBERS INTENT в Developer Portal → Bot → Privileged Gateway Intents."
        )
        sys.exit(1)
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
