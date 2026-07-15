from __future__ import annotations

import logging
from pathlib import Path
from typing import TYPE_CHECKING, Any

from aiogram import Bot, Dispatcher, F
from aiogram.filters import Command, CommandStart
from aiogram.types import Message

if TYPE_CHECKING:
    from app.main import AppState

logger = logging.getLogger(__name__)


def _allowed(user_id: int | None, allowed: set[int]) -> bool:
    if user_id is None:
        return False
    if not allowed:
        # Fail closed: if no allowlist, deny everyone
        return False
    return user_id in allowed


async def start_telegram_bot(state: "AppState") -> None:
    settings = state.settings
    token = settings.telegram_bot_token.strip()
    allowed = settings.telegram_user_ids
    if not allowed:
        logger.error(
            "TELEGRAM_ALLOWED_USER_IDS is empty — Telegram bot will refuse all users. "
            "Set your user id from @userinfobot"
        )

    bot = Bot(token=token)
    dp = Dispatcher()
    busy: set[int] = set()

    @dp.message(CommandStart())
    async def cmd_start(message: Message) -> Any:
        if not _allowed(message.from_user.id if message.from_user else None, allowed):
            await message.answer("⛔ Unauthorized. Your Telegram user id is not allowlisted.")
            return
        cwd = settings.resolved_telegram_cwd()
        await message.answer(
            "🤖 *DRemoteAI* — Grok agent trên máy host\n\n"
            f"Workspace: `{cwd}`\n"
            f"YOLO (auto tools): `{settings.grok_yolo}`\n\n"
            "Gửi tin nhắn để ra lệnh cho agent.\n"
            "Lệnh:\n"
            "/status — trạng thái\n"
            "/new — hội thoại mới (xóa context Grok)\n"
            "/cwd — xem workspace\n"
            "/help — trợ giúp",
            parse_mode="Markdown",
        )

    @dp.message(Command("help"))
    async def cmd_help(message: Message) -> Any:
        if not _allowed(message.from_user.id if message.from_user else None, allowed):
            return
        await message.answer(
            "Gửi bất kỳ tin nhắn nào → Grok Build trên PC sẽ xử lý (file, shell, tools…).\n\n"
            "/new — bắt đầu session mới\n"
            "/status — health + cwd\n"
            "/cwd — workspace hiện tại\n\n"
            "⚠️ Agent có quyền rộng trên máy host. Chỉ allowlist user tin cậy."
        )

    @dp.message(Command("status"))
    async def cmd_status(message: Message) -> Any:
        if not _allowed(message.from_user.id if message.from_user else None, allowed):
            return
        chat_id = message.chat.id
        conv = state.store.get_or_create(
            "telegram",
            str(chat_id),
            str(settings.resolved_telegram_cwd()),
        )
        await message.answer(
            f"✅ Host online\n"
            f"cwd: `{conv.cwd}`\n"
            f"grok session: `{conv.grok_session_id or 'none'}`\n"
            f"messages: {len(conv.messages)}\n"
            f"yolo: {settings.grok_yolo}\n"
            f"bin: `{state.runner.resolve_bin()}`",
            parse_mode="Markdown",
        )

    @dp.message(Command("cwd"))
    async def cmd_cwd(message: Message) -> Any:
        if not _allowed(message.from_user.id if message.from_user else None, allowed):
            return
        await message.answer(f"Workspace: `{settings.resolved_telegram_cwd()}`", parse_mode="Markdown")

    @dp.message(Command("new"))
    async def cmd_new(message: Message) -> Any:
        if not _allowed(message.from_user.id if message.from_user else None, allowed):
            return
        chat_id = message.chat.id
        conv = state.store.get_or_create(
            "telegram",
            str(chat_id),
            str(settings.resolved_telegram_cwd()),
        )
        state.store.reset(conv.id)
        # Also create a fresh external mapping conversation
        state.store.get_or_create(
            "telegram",
            str(chat_id),
            str(settings.resolved_telegram_cwd()),
            force_new=True,
        )
        await message.answer("🆕 Đã tạo hội thoại mới. Context Grok đã reset.")

    @dp.message(F.text)
    async def on_text(message: Message) -> Any:
        user = message.from_user
        if not _allowed(user.id if user else None, allowed):
            await message.answer("⛔ Unauthorized.")
            return

        text = (message.text or "").strip()
        if not text or text.startswith("/"):
            return

        chat_id = message.chat.id
        if chat_id in busy:
            await message.answer("⏳ Agent đang bận với lệnh trước. Đợi xong rồi gửi tiếp.")
            return

        cwd = settings.resolved_telegram_cwd()
        conv = state.store.get_or_create("telegram", str(chat_id), str(cwd))
        state.store.append_message(conv.id, "user", text)

        busy.add(chat_id)
        status_msg = await message.answer("⏳ Đang chạy Grok agent trên máy host…")
        chunks: list[str] = []
        last_edit = 0.0

        async def on_event(ev: Any) -> None:
            nonlocal last_edit
            import time

            if ev.type == "text" and ev.data:
                chunks.append(ev.data)
                now = time.time()
                # Throttle Telegram edits
                if now - last_edit > 1.5:
                    preview = "".join(chunks)
                    if len(preview) > 3500:
                        preview = preview[:3500] + "…"
                    try:
                        await status_msg.edit_text(preview or "…")
                        last_edit = now
                    except Exception:
                        pass
            elif ev.type == "tool":
                try:
                    await status_msg.edit_text(f"🔧 Tool: {ev.data}\n\n" + ("".join(chunks)[-3000:] or "…"))
                    last_edit = time.time()
                except Exception:
                    pass
            elif ev.type == "status" and ev.data == "running":
                pass

        try:
            result = await state.runner.run(
                text,
                cwd=Path(conv.cwd),
                resume_session_id=conv.resumable_session_id(),
                job_id=f"tg-{chat_id}",
                on_event=on_event,
            )
            if result.session_id:
                state.store.set_grok_session(conv.id, result.session_id)
            reply = result.text or "(empty response)"
            state.store.append_message(conv.id, "assistant", reply)

            # Telegram message limit ~4096
            if len(reply) <= 4000:
                try:
                    await status_msg.edit_text(reply)
                except Exception:
                    await message.answer(reply)
            else:
                try:
                    await status_msg.edit_text(reply[:4000] + "\n…(còn tiếp)")
                except Exception:
                    pass
                for i in range(4000, len(reply), 4000):
                    await message.answer(reply[i : i + 4000])
        except Exception as e:
            logger.exception("Telegram job failed")
            err = f"❌ Lỗi: {e}"
            state.store.append_message(conv.id, "assistant", err)
            try:
                await status_msg.edit_text(err)
            except Exception:
                await message.answer(err)
        finally:
            busy.discard(chat_id)

    logger.info("Telegram polling started (allowlist size=%s)", len(allowed))
    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()
