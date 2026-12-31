"""Persistent per-bot outgoing message history, adapted from AnyMedia."""
import asyncio
import logging
import sqlite3
from pathlib import Path
from telegram.ext import ExtBot
from telegram.error import TelegramError, RetryAfter

log = logging.getLogger(__name__)
db = None

def init(root):
    global db
    Path(root).mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(Path(root) / "message_history.sqlite3")
    db.execute("CREATE TABLE IF NOT EXISTS history (bot INTEGER, chat INTEGER, message INTEGER, PRIMARY KEY(bot,chat,message))")
    db.commit()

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

async def delete_recent(bot, chat, limit, exclude):
    if limit not in (10, 24, 50, 100) or db is None:
        return 0, 0
    rows = db.execute("SELECT message FROM history WHERE bot=? AND chat=? AND message!=? ORDER BY message DESC LIMIT ?",
                      (bot.id, chat, exclude, limit)).fetchall()
    ok = failed = 0
    for (mid,) in rows:
        for attempt in range(3):
            try:
                accepted = await bot.delete_message(chat_id=chat, message_id=mid)
                if accepted:
                    db.execute("DELETE FROM history WHERE bot=? AND chat=? AND message=?", (bot.id, chat, mid))
                    db.commit()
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
            except TelegramError as exc:
                log.warning("Could not delete %s in %s: %s", mid, chat, exc)
                failed += 1
                break
    return ok, failed
