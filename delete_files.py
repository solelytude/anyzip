"""Persistent per-bot outgoing message history, adapted from AnyMedia."""
import asyncio
import logging
import sqlite3
from pathlib import Path
from telegram.ext import ExtBot
from telegram.error import TelegramError, RetryAfter, BadRequest

log = logging.getLogger(__name__)
db = None

def init(root):
    global db
    Path(root).mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(Path(root) / "message_history.sqlite3")
    db.execute("CREATE TABLE IF NOT EXISTS history (bot INTEGER, chat INTEGER, message INTEGER, PRIMARY KEY(bot,chat,message))")
    db.execute("CREATE TABLE IF NOT EXISTS incoming_history (bot INTEGER, chat INTEGER, message INTEGER, owner INTEGER NOT NULL, PRIMARY KEY(bot,chat,message))")
    db.execute("CREATE TABLE IF NOT EXISTS archive_instructions (bot INTEGER, chat INTEGER, message INTEGER, owner INTEGER, unique_id TEXT, PRIMARY KEY(bot,chat,message))")
    db.commit()

def remember_archive(bot, chat, message, owner, unique_id):
    if db is not None:
        db.execute("INSERT OR REPLACE INTO archive_instructions VALUES (?,?,?,?,?)", (bot, chat, message, owner, unique_id))
        db.commit()

def archive_for_instruction(bot, chat, message, owner):
    if db is None:
        return None
    row = db.execute("SELECT unique_id FROM archive_instructions WHERE bot=? AND chat=? AND message=? AND owner=?",
                     (bot, chat, message, owner)).fetchone()
    return row[0] if row else None

def latest_archive(bot, chat, owner):
    if db is None:
        return None
    row = db.execute("SELECT unique_id FROM archive_instructions WHERE bot=? AND chat=? AND owner=? ORDER BY rowid DESC LIMIT 1",
                     (bot, chat, owner)).fetchone()
    return row[0] if row else None

def record(bot, chat, mid):
    if db is not None and bot and chat and mid:
        db.execute("INSERT OR IGNORE INTO history VALUES (?,?,?)", (bot, chat, mid))
        db.commit()

class TrackingBot(ExtBot):
    endpoints = {"sendMessage", "sendPhoto", "sendAudio", "sendDocument", "sendVideo",
                 "sendAnimation", "sendVoice", "sendVideoNote", "sendMediaGroup",
                 "sendLocation", "sendVenue", "sendContact", "sendPoll", "sendDice",
                 "sendSticker", "copyMessage", "copyMessages", "forwardMessage", "forwardMessages"}
    async def _post(self, endpoint, data=None, **kwargs):
        result = await super()._post(endpoint, data=data, **kwargs)
        if endpoint in self.endpoints:
            for message in result if isinstance(result, list) else [result]:
                if isinstance(message, dict):
                    chat = message.get("chat") or {}
                    record(self.id, chat.get("id"), message.get("message_id"))
        return result

def observe(bot, message):
    sender = getattr(message, "from_user", None)
    if sender and sender.id == bot.id:
        record(bot.id, message.chat_id, message.message_id)

def observe(bot, message):
    """Recover the active menu if it predates tracking."""
    sender = getattr(message, "from_user", None)
    if sender and sender.id == bot.id:
        record(bot.id, message.chat_id, message.message_id)

def observe_incoming(bot, message, owner):
    """Track authorized incoming messages before command/media handlers run."""
    if db is None or not owner or not message or not message.chat_id or not message.message_id:
        return
    sender = getattr(message, "from_user", None)
    if not sender or sender.id != owner or sender.id == bot.id:
        return
    db.execute("INSERT OR IGNORE INTO incoming_history VALUES (?,?,?,?)",
               (bot.id, message.chat_id, message.message_id, owner))
    db.commit()

def forget(bot, chat, mid):
    if db is not None:
        db.execute("DELETE FROM history WHERE bot=? AND chat=? AND message=?", (bot, chat, mid))
        db.execute("DELETE FROM incoming_history WHERE bot=? AND chat=? AND message=?", (bot, chat, mid))
        db.commit()

async def delete_recent(bot, chat, limit, exclude, owner=None):
    if limit not in (10, 24, 50, 100) or db is None:
        return 0, 0
    # Incoming messages are included only for the requesting user. In private
    # chats the bot's outgoing history belongs to that same conversation.
    if owner is None:
        rows = db.execute("SELECT message FROM history WHERE bot=? AND chat=? AND message!=? ORDER BY message DESC LIMIT ?",
                          (bot.id, chat, exclude, limit)).fetchall()
    else:
        rows = db.execute("""SELECT message FROM (
            SELECT message FROM history WHERE bot=? AND chat=?
            UNION SELECT message FROM incoming_history WHERE bot=? AND chat=? AND owner=?
            ) WHERE message!=? ORDER BY message DESC LIMIT ?""",
            (bot.id, chat, bot.id, chat, owner, exclude, limit)).fetchall()
    ok = failed = 0
    for (mid,) in rows:
        for attempt in range(3):
            try:
                accepted = await bot.delete_message(chat_id=chat, message_id=mid)
                if accepted:
                    forget(bot.id, chat, mid)
                    ok += 1
                else:
                    failed += 1
                break
            except RetryAfter as exc:
                if attempt == 2:
                    failed += 1
                    break
                delay = exc.retry_after
                await asyncio.sleep((delay.total_seconds() if hasattr(delay, "total_seconds") else float(delay)) + 0.1)
            except BadRequest as exc:
                # A missing/too-old message cannot be deleted on a later retry.
                reason = str(exc).lower()
                if "message to delete not found" in reason or "message can't be deleted" in reason:
                    forget(bot.id, chat, mid)
                log.warning("Could not delete %s in %s: %s", mid, chat, exc)
                failed += 1
                break
            except TelegramError as exc:
                log.warning("Could not delete %s in %s: %s", mid, chat, exc)
                failed += 1
                break
    return ok, failed
