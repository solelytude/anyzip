import asyncio
import json
import logging
import os
import shutil
import secrets
import re
import uuid
from pathlib import Path

from telegram import InlineKeyboardButton as B, InlineKeyboardMarkup as K, Update, BotCommand, MenuButtonCommands
from telegram.error import TelegramError
from telegram.ext import Application, CallbackQueryHandler, CommandHandler, MessageHandler, filters

import delete_files
from archive import make_archive
from storage import Storage, MAX_INPUT, MIB, safe_name

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("anyzip")
ROOT = Path(os.getenv("DATA_DIR", "/app/data"))
store = Storage(ROOT / "storage")
ADMIN = 1159022476
admins = {int(x) for x in os.getenv("BOT_ADMIN_IDS", str(ADMIN)).split(",") if x.strip().isdigit()} or {ADMIN}
users_file = ROOT / "users.json"
try:
    users = set(json.loads(users_file.read_text()))
except FileNotFoundError:
    users = {int(x) for x in os.getenv("ALLOWED_USER_IDS", "").split(",") if x.strip().isdigit()}

caption_types = {}
caption_file = ROOT / "captions.json"
try:
    caption_types.update(json.loads(caption_file.read_text()))
except FileNotFoundError:
    pass

def save_captions():
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = caption_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(caption_types))
    tmp.replace(caption_file)

def menu():
    return kb([[("Start", "menu:start"), ("Option", "opt:back"), ("Monthly", "menu:monthly")]])

monthly_file = ROOT / "monthly.json"
try:
    monthly = json.loads(monthly_file.read_text())
except FileNotFoundError:
    monthly = {}

def month_key():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).strftime("%Y-%m")

def record_job(count, original, output):
    m = monthly.setdefault(month_key(), {"jobs": 0, "files": 0, "original": 0, "output": 0})
    m["jobs"] += 1
    m["files"] += count
    m["original"] += original
    m["output"] += output
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = monthly_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(monthly))
    tmp.replace(monthly_file)

def monthly_report():
    m = monthly.get(month_key(), {})
    return (f"Monthly — {month_key()} (UTC)\nArchives: {m.get('jobs', 0)}\n"
            f"Files: {m.get('files', 0)}\nOriginal: {m.get('original', 0) / MIB:.2f} MiB\n"
            f"Output: {m.get('output', 0) / MIB:.2f} MiB")

# UNK preferences are per user and persist across restarts.
unk_file = ROOT / "unk_settings.json"
try:
    unk_settings = json.loads(unk_file.read_text())
except FileNotFoundError:
    unk_settings = {}
unk_actions = {}

def unk_options(uid):
    saved = unk_settings.get(str(uid), {})
    return {"name": saved.get("name", "plans"), "ext": saved.get("ext", "cad")}

def save_unk(uid, field, value):
    unk_settings.setdefault(str(uid), {})[field] = value
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = unk_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(unk_settings))
    tmp.replace(unk_file)

def unk_keyboard():
    return kb([[("Default Name", "unk:name"), ("Default EXT", "unk:ext")],
               [("⬅ Back", "opt:back")]])

def unk_panel(uid):
    settings = unk_options(uid)
    return (f"UNK Mode\nDefault Name: <b>{esc(settings['name'])}</b>\n"
            f"Default EXT: <b>{esc(settings['ext'])}</b>")

def unk_default(uid):
    settings = unk_options(uid)
    return f"{settings['name']}{secrets.randbelow(100):02d}.{settings['ext']}"

def unk_filename(name, ext):
    name = safe_name(name)
    suffix = "." + ext
    return name if name.lower().endswith(suffix.lower()) else name + suffix

admin_actions = {}
batches = {}
tasks = {}
job_lock = asyncio.Lock()

def save_users():
    ROOT.mkdir(parents=True, exist_ok=True)
    tmp = users_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(sorted(users)))
    tmp.replace(users_file)

def allowed(update):
    return update.effective_user and update.effective_user.id in (users | admins)

def kb(rows):
    return K([[B(label, callback_data=data) for label, data in row] for row in rows])

def batch_menu(token):
    return kb([[("ZIP", f"fmt:{token}:zip"), ("7Z", f"fmt:{token}:7z"), ("RAR", f"fmt:{token}:rar")],
               [("UNK", f"fmt:{token}:unk")],
               [("❌ Cancel", f"stop:{token}")]])

def options(uid):
    rows = [[("Caption Type", "opt:caption"), ("UNK Mode", "opt:unk")], [("Storage", "opt:clean"), ("Delete Files", "opt:delete")],
            [("Help", "opt:help")]]
    if uid in admins:
        rows.append([("Manage Users", "opt:users")])
    rows.append([("❌ Close", "opt:close")])
    return kb(rows)

def users_keyboard():
    return kb([[("➕ Add Users", "users:add"), ("❌ Remove Users", "users:remove")],
               [("🗒 Users List", "users:list")], [("⬅ Back", "users:panel_back")]])

def removable_keyboard():
    return kb([[(str(uid), f"users:remove:{uid}")] for uid in sorted(users - admins)]
              + [[("⬅ Back", "users:panel")]])

def back():
    return kb([[("⬅ Back", "opt:back")]])

def key(update):
    return (update.effective_chat.id, update.effective_user.id)

async def edit(msg, text, markup=None):
    try:
        await msg.edit_text(text, reply_markup=markup, parse_mode="HTML")
    except TelegramError as exc:
        if "Message is not modified" not in str(exc):
            log.warning("Message edit failed: %s", exc)

def esc(s):
    import html
    return html.escape(str(s))

def file_kind_icon(item):
    return {"video": "🎞", "photo": "🖼", "voice": "🎙", "audio": "🔉"}.get(item.get("kind", "document"), "📁")


def file_button_label(item):
    # Show the complete source caption (or filename when no caption exists).
    return " ".join((item.get("caption") or item["name"]).split())


def file_remove_label(item):
    suffix = Path(item["name"]).suffix.lstrip(".")
    prefix = f"{suffix} " if suffix else ""
    return f"{prefix}{file_kind_icon(item)}     {item['size'] / MIB:.2f} MB  ✖️"

def media_kind(msg, media):
    if msg.voice:
        return "voice"
    if msg.video or msg.video_note or msg.animation:
        return "video"
    if msg.photo:
        return "photo"
    if msg.audio:
        return "audio"
    mime = (getattr(media, "mime_type", None) or "").lower()
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("image/"):
        return "photo"
    if mime.startswith("audio/"):
        return "audio"
    return "document"

async def refresh_batch_menu(b, anchor):
    # Keep one live batch menu and move it below the newest incoming file.
    old = b.get("msg")
    if old is not None:
        try:
            await old.delete()
        except TelegramError as exc:
            log.info("Could not remove previous batch menu: %s", exc)
    b["msg"] = await anchor.reply_text("Preparing batch…")
    await show_batch(b)

async def show_batch(b):
    total = sum(x["size"] for x in b["files"])
    color = "🔴" if total > MAX_INPUT else "🟢"
    remaining = max(0, MAX_INPUT - total)
    rows = [[("ZIP", f"fmt:{b['token']}:zip"), ("7Z", f"fmt:{b['token']}:7z"), ("UNK", f"fmt:{b['token']}:unk")]]
    expanded = b.get("expanded", False)
    rows += [[("Collapse Contents" if expanded else "Expand Contents", f"contents:{b['token']}")]]
    if expanded:
        rows += [[(file_button_label(x), f"reference:{b['token']}:{x['mid']}"),
                  (file_remove_label(x), f"remove:{b['token']}:{x['mid']}")] for x in b["files"]]
    rows += [[("❌ Cancel", f"stop:{b['token']}")]]
    await edit(b["msg"], f"{color}{len(b['files'])} Files: <b>{total / MIB:.2f} MB</b>\n🟡Remaining: <b>{remaining / MIB:.2f} MB</b>", kb(rows))

async def show_name(b):
    default = b["default_name"] if b["format"] == "unk" else (Path(b["files"][0]["name"]).stem or "archive") + "." + b["format"]
    selected = f"\nSelected: <b>{esc(b['name'])}</b>" if b.get("name") else ""
    await edit(b["msg"], f"📝 Send the archive name, or use <u><b>{esc(default)}</b></u>" + selected,
               kb([[("❌ Cancel", f"stop:{b['token']}"), ("◀️ Back", f"back:{b['token']}"), ("▶️ Next", f"next:{b['token']}")]]))

async def show_password(b):
    selected = "\nPassword entered." if b.get("password") else ""
    prompt = "🔒 Send a password (required for UNK)." if b.get("format") == "unk" else "🔒 Send a password, or <b>compress</b> without password."
    await edit(b["msg"], prompt + selected,
               kb([[("❌ Cancel", f"stop:{b['token']}"), ("◀️ Back", f"back:{b['token']}"), ("📦 Compress", f"pass:{b['token']}:go")]]))


# Extraction sessions are separate from compression batches. Tokens bind buttons
# to the originating user, chat and menu message.
import extract as extractor
extract_sessions = {}
delete_pending = {}

def archive_source(msg):
    doc = msg.document
    if not doc or not doc.file_name:
        return None
    if Path(doc.file_name).suffix.lower() not in (".zip", ".7z", ".rar", ".cbz", ".cb7"):
        return None
    if not doc.file_size:
        return None
    return dict(id=doc.file_id, unique=doc.file_unique_id, size=doc.file_size,
                name=safe_name(doc.file_name), mid=msg.message_id)

async def extract_offer(k, msg, item):
    token = uuid.uuid4().hex[:12]
    panel = await msg.reply_text("Archive received. Extract or cancel?",
        reply_markup=kb([[("📂 Extract", f"ex:{token}:open"), ("❌ Cancel", f"ex:{token}:cancel")]]))
    extract_sessions[k] = dict(token=token, msg=panel, item=item, stage="offer", selected=set())

def extract_keys(s):
    return kb([[("❌ Cancel", f"ex:{s['token']}:cancel")]])

async def extract_password_prompt(s):
    s["stage"] = "password"
    await edit(s["msg"], "🔐 Enter the <b>Password</b>:\nSend the password as a message.", extract_keys(s))

def extract_page(s):
    items = s["items"]
    page = s.get("page", 0)
    pages = max(1, (len(items) + 7) // 8)
    page = min(page, pages - 1)
    s["page"] = page
    token = s["token"]
    rows = [[("📂 All Files", f"ex:{token}:all"), ("📤 Extract selected", f"ex:{token}:run")]]
    for i in range(page * 8, min(len(items), (page + 1) * 8)):
        item = items[i]
        label = ("☑️ " if i in s["selected"] else "⬜ ") + item["name"]
        rows.append([(label[:100], f"ex:{token}:toggle:{i}")])
    nav = []
    if page: nav.append(("◀️", f"ex:{token}:page:{page-1}"))
    if page + 1 < pages: nav.append(("▶️", f"ex:{token}:page:{page+1}"))
    if nav: rows.append(nav)
    rows.append([("❌ Cancel", f"ex:{token}:cancel")])
    return kb(rows), pages

async def show_extract(s):
    markup, pages = extract_page(s)
    await edit(s["msg"], f"📂 Archive contents — {len(s['items'])} files\n"
        f"Selected: {len(s['selected'])} | Page {s['page']+1}/{pages}", markup)

async def load_extract(k, s, bot):
    msg, item = s["msg"], s["item"]
    try:
        async with job_lock:
            await edit(msg, "📥 Downloading archive…\n/cancel")
            path = store.hit(item["unique"])
            if path is None:
                store.trim_cache(item["size"])
                store.ensure_space(item["size"])
                path = store.cached(item["unique"])
                partial = path.with_suffix(".part")
                try:
                    remote = await bot.get_file(item["id"], read_timeout=300, write_timeout=300)
                    await remote.download_to_drive(custom_path=partial, read_timeout=300, write_timeout=300)
                    if partial.stat().st_size != item["size"]:
                        raise OSError("Downloaded size differs from Telegram file size")
                    partial.replace(path)
                finally:
                    partial.unlink(missing_ok=True)
            s["path"] = path
            delete_files.remember_archive(bot.id, k[0], item["mid"], k[1], item["unique"])
            await edit(msg, "📂 Reading archive…\n/cancel")
            try:
                items = await extractor.list_archive(path, s.get("password"))
            except extractor.PasswordRequired:
                s["stage"] = "password"
                s["header_protected"] = True
                s.pop("password", None)
                await edit(msg, "🔐 Enter the <b>Password</b>:\nPassword required or incorrect.", extract_keys(s))
                return
            if not items:
                raise extractor.ExtractError("Archive contains no files")
            if any(x["encrypted"] for x in items) and not s.get("password"):
                await extract_password_prompt(s)
                return
            s.update(items=items, selected=set(), page=0, stage="select")
            await show_extract(s)
    except asyncio.CancelledError:
        extract_sessions.pop(k, None)
        await edit(msg, "❌ Cancelled")
        raise
    except Exception as exc:
        log.exception("Archive listing failed")
        extract_sessions.pop(k, None)
        await edit(msg, f"❌ Extraction failed: {esc(str(exc)[:400])}\nSee Help → Errors and Causes.")
    finally:
        tasks.pop(k, None)

async def run_extract(k, s, bot, indices):
    work = None
    msg, item = s["msg"], s["item"]
    try:
        async with job_lock:
            path = store.hit(item["unique"])
            if path is None:
                raise extractor.ExtractError("Cached archive expired. Send it again.")
            items = [s["items"][i] for i in indices]
            total = sum(x["size"] for x in items)
            store.ensure_space(total, {path})
            work = store.jobs / uuid.uuid4().hex
            work.mkdir()
            async def progress(i, n, name):
                await edit(msg, f"📂 Extracting {i}/{n}: <b>{esc(name)}</b>\n/cancel")
            outputs, stats = await extractor.extract_selected(path, items, work, s.get("password"), progress)
            protected = any(x["encrypted"] for x in s["items"]) or s.get("header_protected", False)
            caption = None
            if caption_types.get(str(k[1]), "none") == "specs":
                caption = "<code>" + esc(
                    f"Archive files: {len(s['items'])}  |   {item['size']/MIB:.2f} MB\n"
                    f"Extracted files: {len(outputs)}   |   {total/MIB:.2f} MB\n"
                    f"Password Protected: {'Yes' if protected else 'No'}\n"
                    f"Extracting time: {stats['seconds']:.2f} s\nCPU avg: {stats['cpu']:.1f}%\n"
                    f"RAM peak: {stats['ram']/MIB:.2f} MiB") + "</code>"
            for i, (out, name) in enumerate(outputs, 1):
                await edit(msg, f"📤 Uploading {i}/{len(outputs)}: <b>{esc(name)}</b>\n/cancel")
                with out.open("rb") as f:
                    await bot.send_document(k[0], document=f, filename=name,
                        parse_mode="HTML", read_timeout=600, write_timeout=600, connect_timeout=60, pool_timeout=60)
                out.unlink()
            instruction = await bot.send_message(k[0], "/Delete",
                                   reply_to_message_id=item["mid"])
            delete_files.remember_archive(bot.id, k[0], instruction.message_id, k[1], item["unique"])
            await edit(msg, f"✅ Extracted and uploaded {len(outputs)} file(s)." + ("\n\n" + caption if caption else ""))
    except asyncio.CancelledError:
        await edit(msg, "❌ Cancelled")
        raise
    except extractor.PasswordRequired:
        s["stage"] = "password"
        s.pop("password", None)
        extract_sessions[k] = s
        await edit(msg, "🔐 Enter the <b>Password</b>:\nPassword incorrect or archive damaged.", extract_keys(s))
    except Exception as exc:
        log.exception("Extraction failed")
        await edit(msg, f"❌ Extraction failed: {esc(str(exc)[:400])}\nSee Help → Errors and Causes.")
    finally:
        if work: shutil.rmtree(work, ignore_errors=True)
        if s.get("stage") != "password":
            extract_sessions.pop(k, None)
        tasks.pop(k, None)

async def extract_callback(k, parts, q, ctx):
    s = extract_sessions.get(k)
    if not s or len(parts) < 3 or s["token"] != parts[1] or q.message.message_id != s["msg"].message_id:
        return
    action = parts[2]
    if action == "cancel":
        if k in tasks: tasks[k].cancel()
        else:
            extract_sessions.pop(k, None)
            await edit(s["msg"], "❌ Cancelled")
    elif k in tasks:
        return
    elif action == "open" and s["stage"] == "offer":
        s["stage"] = "loading"
        tasks[k] = asyncio.create_task(load_extract(k, s, ctx.bot))
    elif action == "password" and s["stage"] in ("password", "select"):
        await extract_password_prompt(s)
    elif s["stage"] == "select":
        if action == "toggle" and len(parts) == 4 and parts[3].isdigit():
            i = int(parts[3])
            if i < len(s["items"]):
                s["selected"].symmetric_difference_update({i})
                await show_extract(s)
        elif action == "page" and len(parts) == 4 and parts[3].isdigit():
            s["page"] = min(int(parts[3]), max(0, (len(s["items"])-1)//8))
            await show_extract(s)
        elif action in ("all", "run"):
            indices = list(range(len(s["items"]))) if action == "all" else sorted(s["selected"])
            if not indices:
                await ctx.bot.send_message(k[0], "Select at least one file.")
                return
            s["stage"] = "extracting"
            tasks[k] = asyncio.create_task(run_extract(k, s, ctx.bot, indices))

async def delete_archive_cmd(update, ctx):
    if not allowed(update): return
    msg = update.effective_message
    parent = msg.reply_to_message
    unique = None
    if parent:
        unique = delete_files.archive_for_instruction(ctx.bot.id, msg.chat_id, parent.message_id, update.effective_user.id)
        if not unique:
            item = archive_source(parent)
            if item and parent.from_user and parent.from_user.id == update.effective_user.id:
                unique = item["unique"]
    if parent is None:
        unique = delete_files.latest_archive(ctx.bot.id, msg.chat_id, update.effective_user.id)
    if not unique:
        await msg.reply_text("No cached archive identified. Reply to the archive or its /Delete message.")
        return
    if store.hit(unique) is None:
        await msg.reply_text("Archive is not cached or has expired.")
        return
    delete_files.remember_archive(ctx.bot.id, msg.chat_id, msg.message_id, update.effective_user.id, unique)
    token = uuid.uuid4().hex[:12]
    panel = await msg.reply_text("Delete this cached archive from disk?",
        reply_markup=kb([[("Yes", f"delarc:{token}:yes"), ("No", f"delarc:{token}:no")]]))
    delete_pending[(msg.chat_id, update.effective_user.id)] = (token, unique, panel.message_id)


async def start(update, ctx):
    if allowed(update):
        await update.effective_message.reply_text("Send files to create an archive. /options for settings.")
    else:
        await update.effective_message.reply_text("Access denied.")

async def monthly_cmd(update, ctx):
    if allowed(update):
        await update.effective_message.reply_text(monthly_report())

async def options_cmd(update, ctx):
    if allowed(update):
        await update.effective_message.reply_text("AnyZip Options", reply_markup=options(update.effective_user.id))

async def help_cmd(update, ctx):
    if allowed(update):
        await update.effective_message.reply_text("Send an archive to extract, or send files to create ZIP, 7Z or UNK. UNK requires a password. RAR is a placeholder. /cancel stops a job. /options opens settings. Maximum input: 490 MiB; available disk space may impose a lower limit.")

async def cancel_cmd(update, ctx):
    if not allowed(update):
        return
    k = key(update)
    session = extract_sessions.pop(k, None)
    if session:
        await edit(session["msg"], "❌ Cancelled")
    b = batches.pop(k, None)
    if b:
        await edit(b["msg"], "<u>✖️ Cancelled</u>")
    t = tasks.get(k)
    if t:
        t.cancel()
    if not b and not t and not session:
        await update.effective_message.reply_text("Nothing to cancel.")

async def receive(update, ctx):
    if not allowed(update):
        return
    k = key(update)
    msg = update.effective_message
    if k in tasks:
        await msg.reply_text("A job is running. Use /cancel to stop it.")
        return
    if k in unk_actions and msg.text:
        panel, field = unk_actions[k]
        value = msg.text.strip()
        valid = (bool(re.fullmatch(r"[A-Za-z0-9]{1,16}", value)) if field == "ext"
                 else bool(value) and value == safe_name(value) and len(value) <= 150)
        if not valid:
            await msg.reply_text("Send 1–16 letters or digits for the extension." if field == "ext" else "Send a valid filename (up to 150 characters).")
            return
        save_unk(k[1], field, value)
        unk_actions.pop(k, None)
        await edit(panel, unk_panel(k[1]), unk_keyboard())
        return
    if k in admin_actions and update.effective_user.id in admins and msg.text:
        panel = admin_actions[k]
        if not msg.text.strip().isdigit() or int(msg.text.strip()) <= 0:
            await msg.reply_text("Send a numeric Telegram user ID.")
            return
        target = int(msg.text.strip())
        users.add(target)
        save_users()
        admin_actions.pop(k, None)
        await edit(panel, f"User {target} added.", users_keyboard())
        return
    session = extract_sessions.get(k)
    if session and session["stage"] == "password" and msg.text:
        session["password"] = msg.text
        try:
            await msg.delete()
        except TelegramError:
            pass
        session["stage"] = "loading"
        tasks[k] = asyncio.create_task(load_extract(k, session, ctx.bot))
        return
    if session:
        await msg.reply_text("Finish or cancel the current extraction first.")
        return
    b = batches.get(k)
    if b and b["stage"] in ("password", "name") and msg.text:
        if b["stage"] == "password":
            if not msg.text.strip():
                await msg.reply_text("Send a non-empty password.")
                return
            b["password"] = msg.text
            try:
                await msg.delete()
            except TelegramError:
                pass
            await show_password(b)
        else:
            b["name"] = safe_name(msg.text)
            await show_name(b)
        return
    media = msg.document or msg.video or msg.audio or msg.voice or msg.video_note or msg.animation or (msg.photo[-1] if msg.photo else None)
    if not media:
        return
    size = media.file_size
    if size is None or size <= 0:
        await msg.reply_text("File size is unavailable; cannot add this file.")
        return
    source = archive_source(msg)
    if source and not b:
        await extract_offer(k, msg, source)
        return
    total = sum(x["size"] for x in b["files"]) if b else 0
    name = getattr(media, "file_name", None)
    if not name:
        suffix = ".jpg" if msg.photo else ".ogg" if msg.voice else ".mp3" if msg.audio else ".mp4" if (msg.video or msg.video_note or msg.animation) else ".bin"
        name = f"file_{msg.message_id}{suffix}"
    item = dict(id=media.file_id, unique=media.file_unique_id, size=size, name=safe_name(name), mid=msg.message_id, kind=media_kind(msg, media), caption=msg.caption or "")
    if b and b["stage"] != "collect":
        await msg.reply_text("Finish or cancel the current selection first.")
        return
    if not b:
        token = uuid.uuid4().hex[:12]
        b = batches[k] = dict(token=token, msg=None, files=[], stage="collect")
    b["files"].append(item)
    await refresh_batch_menu(b, msg)

async def run_job(k, b, bot):
    work = None
    msg = b["msg"]
    try:
        async with job_lock:
            await edit(msg, "Preparing storage…")
            items = b["files"]
            total = sum(x["size"] for x in items)
            cached = {x["unique"]: store.hit(x["unique"]) for x in items}
            protected = {p for p in cached.values() if p is not None}
            missing = {x["unique"]: x["size"] for x in items if cached[x["unique"]] is None}
            store.trim_cache(sum(missing.values()), protected)
            store.ensure_space(sum(missing.values()) + total + max(MIB, total // 100), protected)
            work = store.jobs / uuid.uuid4().hex
            work.mkdir()
            paths = []
            for i, item in enumerate(items, 1):
                p = cached[item["unique"]]
                if p is None:
                    p = store.cached(item["unique"])
                    partial = work / f"{i}.part"
                    await edit(msg, f"📥 <i>Downloading</i> {i}/{len(items)} <b>{esc(item['name'])}</b>\n/cancel")
                    try:
                        remote = await bot.get_file(item["id"], read_timeout=300, write_timeout=300)
                        await remote.download_to_drive(custom_path=partial, read_timeout=300, write_timeout=300)
                        if partial.stat().st_size != item["size"]:
                            raise OSError("Downloaded size differs from Telegram file size")
                        partial.replace(p)
                        cached[item["unique"]] = p
                    finally:
                        partial.unlink(missing_ok=True)
                protected.add(p)
                paths.append((p, item["name"]))
            if b.get("format") == "unk":
                if not b.get("password") or not b["password"].strip():
                    raise ValueError("A password is required for UNK")
                name = unk_filename(b["name"], b["unk_ext"])
                archive_format = "7z"
                out = work / "private.7z"
            else:
                name = safe_name(b["name"])
                ext = "." + b.get("format", "zip")
                if not name.lower().endswith(ext):
                    name += ext
                archive_format = b.get("format", "zip")
                out = work / name
            async def progress(n):
                await edit(msg, f"🗜 <i>Compressing</i> {len(items)} Files <b>{n}%</b>\n/cancel")
            stats = await make_archive(paths, out, total, progress, archive_format, b.get("password"))
            if b.get("format") == "unk":
                final = work / name
                out.replace(final)
                out = final
            caption = None
            if caption_types.get(str(k[1]), "none") == "specs":
                size = out.stat().st_size
                caption = (f"Original: {total / MIB:.2f} MiB\n"
                           f"Saved: {(total - size) / MIB:.2f} MiB\n"
                           f"Files: {len(items)}\nCompressing time: {stats['seconds']:.2f} s\n"
                           f"CPU avg: {stats['cpu']:.1f}%\nRAM peak: {stats['ram'] / MIB:.2f} MiB\n"
                           f"Password Protected: {'Yes' if b.get('password') else 'No'}")
                caption = "<code>" + esc(caption) + "</code>"
            await edit(msg, f"📤 <i>Uploading</i> <b>{esc(name)}</b>\n/cancel")
            with out.open("rb") as f:
                await bot.send_document(k[0], document=f, filename=name, caption=caption, parse_mode="HTML", read_timeout=600, write_timeout=600,
                                        connect_timeout=60, pool_timeout=60)
            try:
                record_job(len(items), total, out.stat().st_size)
            except OSError:
                log.exception("Could not save monthly statistics")
            await edit(msg, f"✅ Uploaded <b>{esc(name)}</b>")
    except asyncio.CancelledError:
        await edit(msg, "<u>✖️ Cancelled</u>")
        raise
    except Exception as exc:
        log.exception("Job failed")
        await edit(msg, f"❌ Processing failed: {esc(str(exc)[:500])}\nSee /options → Help → Errors and Causes.")
    finally:
        if work:
            shutil.rmtree(work, ignore_errors=True)
        tasks.pop(k, None)

def storage_report():
    def size(folder):
        return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file()) if folder.exists() else 0
    cache, jobs = size(store.cache), size(store.jobs)
    system = sum(p.stat().st_size for p in ROOT.iterdir() if p.is_file())
    from storage import CACHE_BUDGET
    used = cache + jobs + system
    return (f"Storage\nSystem/settings: {system / MIB:.2f} MiB\n"
            f"Cached files: {cache / MIB:.2f} MiB\nTemporary jobs: {jobs / MIB:.2f} MiB\n"
            f"Managed usage: {used / MIB:.2f} MiB / {CACHE_BUDGET / MIB:.0f} MiB "
            f"({100 * used / max(1, CACHE_BUDGET):.1f}%)\n"
            f"Remaining: {max(0, CACHE_BUDGET - used) / MIB:.2f} MiB")

async def edited_media(update, ctx):
    # Telegram does not send ordinary message-deletion updates to bots.
    # An edited source can be reconciled; explicit remove buttons handle deletion.
    if not allowed(update):
        return
    b = batches.get(key(update))
    msg = update.edited_message
    if not b or b["stage"] != "collect" or not msg:
        return
    for item in b["files"]:
        if item["mid"] == msg.message_id:
            media = msg.document or msg.video or msg.audio or msg.voice or msg.video_note or msg.animation or (msg.photo[-1] if msg.photo else None)
            if media and media.file_size:
                item.update(id=media.file_id, unique=media.file_unique_id, size=media.file_size, kind=media_kind(msg, media), caption=msg.caption or "")
                if getattr(media, "file_name", None):
                    item["name"] = safe_name(media.file_name)
                await show_batch(b)
            return

async def track_incoming(update, ctx):
    # Run before command and media handlers, including /options itself.
    # Callback messages are bot-authored and already tracked by TrackingBot.
    if update.callback_query or not update.message or not allowed(update):
        return
    delete_files.observe_incoming(ctx.bot, update.message, update.effective_user.id)

async def callback(update, ctx):
    q = update.callback_query
    await q.answer()
    if not allowed(update):
        return
    k = key(update)
    data = q.data or ""
    parts = data.split(":")
    uid = k[1]
    if parts[0] == "delarc":
        pending = delete_pending.get(k)
        if not pending or len(parts) != 3 or pending[0] != parts[1] or pending[2] != q.message.message_id:
            return
        delete_pending.pop(k, None)
        if parts[2] == "yes":
            async with job_lock:
                path = store.cached(pending[1])
                existed = path.exists()
                path.unlink(missing_ok=True)
            await edit(q.message, "🗑 Cached archive deleted." if existed else "Archive is not cached.")
        else:
            await edit(q.message, "❌ Deletion cancelled.")
        return
    if parts[0] == "ex":
        await extract_callback(k, parts, q, ctx)
        return
    if parts[0] in ("fmt", "name", "pass", "stop", "remove", "reference", "next", "back", "contents"):
        b = batches.get(k)
        if not b or len(parts) < 2 or b["token"] != parts[1] or q.message.message_id != b["msg"].message_id:
            return
        if parts[0] == "stop":
            batches.pop(k, None)
            await edit(b["msg"], "<u>✖️ Cancelled</u>")
        elif parts[0] == "contents" and b["stage"] == "collect":
            b["expanded"] = not b.get("expanded", False)
            await show_batch(b)
        elif parts[0] == "remove" and b["stage"] == "collect":
            b["files"] = [x for x in b["files"] if str(x["mid"]) != parts[2]]
            if not b["files"]:
                batches.pop(k, None)
                await edit(b["msg"], "<u>✖️ Cancelled</u>")
            else:
                await show_batch(b)
        elif parts[0] == "reference" and b["stage"] == "collect":
            item = next((x for x in b["files"] if str(x["mid"]) == parts[2]), None)
            if item:
                text = f"📎 {esc(item['name'])}"
                try:
                    await ctx.bot.send_message(
                        chat_id=k[0], text=text, reply_to_message_id=item["mid"])
                except TelegramError as exc:
                    log.info("Could not reply to source file message %s: %s", item["mid"], exc)
                    await ctx.bot.send_message(
                        chat_id=k[0], text=f"{text}\n(Original message is unavailable.)")
        elif parts[0] == "back" and b["stage"] in ("name", "password"):
            if b["stage"] == "password":
                b["stage"] = "name"
                await show_name(b)
            else:
                b["stage"] = "collect"
                await show_batch(b)
        elif parts[0] == "fmt" and b["stage"] == "collect":
            if parts[2] not in ("zip", "7z", "unk"):
                await q.answer("Not implemented yet.", show_alert=True)
                return
            if sum(x["size"] for x in b["files"]) > MAX_INPUT:
                await ctx.bot.send_message(k[0], "Reduce the batch to 490 MB or less before compressing.")
                return
            b["format"] = parts[2]
            b.pop("password", None)
            if b["format"] == "unk":
                b["unk_ext"] = unk_options(uid)["ext"]
                b["default_name"] = unk_default(uid)
            b["stage"] = "name"
            b["name"] = None
            await show_name(b)
        elif parts[0] == "next" and b["stage"] == "name":
            if not b.get("name"):
                b["name"] = b["default_name"] if b["format"] == "unk" else (Path(b["files"][0]["name"]).stem or "archive")
            b["stage"] = "password"
            await show_password(b)
        elif parts[0] == "pass" and b["stage"] == "password":
            if b["format"] == "unk" and not b.get("password"):
                await ctx.bot.send_message(k[0], "A password is required for UNK.")
                return
            batches.pop(k, None)
            tasks[k] = asyncio.create_task(run_job(k, b, ctx.bot))
        return
    if data == "menu:start":
        await edit(q.message, "Send files to create an archive. /cancel stops a job.", menu())
    elif data == "menu:monthly":
        await edit(q.message, monthly_report(), menu())
    elif data == "opt:caption":
        await edit(q.message, "Caption Type", kb([[("No Caption", "caption:none")], [("File Specs", "caption:specs")], [("⬅ Back", "opt:back")]]))
    elif parts[0] == "caption" and len(parts) == 2 and parts[1] in ("none", "specs"):
        caption_types[str(uid)] = parts[1]
        save_captions()
        await edit(q.message, "Caption Type: " + ("No Caption" if parts[1] == "none" else "File Specs"), kb([[("⬅ Back", "opt:back")]]))
    elif data == "opt:back":
        unk_actions.pop(k, None)
        await edit(q.message, "AnyZip Options", options(uid))
    elif data == "opt:close":
        await edit(q.message, "Closed.")
    elif data == "opt:unk":
        unk_actions.pop(k, None)
        await edit(q.message, unk_panel(uid), unk_keyboard())
    elif data in ("unk:name", "unk:ext"):
        field = data.split(":")[1]
        unk_actions[k] = (q.message, field)
        await edit(q.message, "Send the default archive name." if field == "name" else "Send the default extension (letters and digits only, without a dot).",
                   kb([[("⬅ Back", "opt:unk")]]))
    elif data == "opt:help":
        await edit(q.message, "Help", kb([[("Errors and Causes", "opt:errors")], [("⬅ Back", "opt:back")]]))
    elif data == "opt:errors":
        errors = [
            ("DOWNLOAD", "Telegram file unavailable, expired or network interrupted. Resend the source and retry."),
            ("DISK", "Managed storage is full. Clean Storage or reduce the batch size."),
            ("ARCHIVE", "A file could not be read or compressed. Check the source and try again."),
            ("PASSWORD", "Invalid or unsupported password settings. Retry with a different password."),
            ("UPLOAD", "Telegram rejected the output or the connection timed out. Retry later."),
            ("SIZE", "The batch exceeds 490 MB. Remove files or split it into smaller batches."),
            ("FORMAT", "RAR extraction is supported; RAR creation is not available. Select ZIP, 7Z or UNK to create an archive."),
            ("ACCESS", "Your user ID is not authorized. Ask an administrator for access."),
            ("CANCELLED", "The job was cancelled by the user."),
            ("EXTRACTION", "Archive is damaged, unsupported, or contains unsafe paths, links or duplicate names. Check the archive and try again."),
            ("EXTRACT PASSWORD", "Encrypted archive or incorrect password. Enter the correct password; damaged archives can give the same error."),
            ("EXTRACT DISK", "Archive and selected output must fit available managed storage. Clean Storage or select fewer files. The 490 MB compression limit does not apply to extraction."),
            ("EXTRACT CACHE", "The cached archive expires after 60 minutes. Send the archive again if it has expired."),
            ("OTHER", "Unexpected error. Check the deployment logs for details."),
        ]
        body = "<b>Errors and Causes</b>\n\n" + "\n\n".join(
            f"• <b>{esc(title)}</b>\n{esc(cause)}" for title, cause in errors)
        await edit(q.message, body, kb([[("⬅ Back", "opt:help")]]))
    elif data == "opt:clean":
        await edit(q.message, storage_report(), kb([[("Clean", "clean:yes"), ("⬅ Back", "opt:back")]]))
    elif data == "clean:yes":
        if job_lock.locked():
            await edit(q.message, "A job is running. Try again after it finishes.", back())
        else:
            async with job_lock:
                store.clean_all()
            await edit(q.message, "Storage cleaned.\n" + storage_report(), kb([[("Clean", "clean:yes"), ("⬅ Back", "opt:back")]]))
    elif data == "opt:delete":
        await edit(q.message, "Delete Files — select the number of recent messages:",
                   kb([[("10", "delete:10"), ("24", "delete:24")],
                       [("50", "delete:50"), ("100", "delete:100")], [("⬅ Back", "opt:back")]]))
    elif parts[0] == "delete" and len(parts) == 2 and parts[1] in ("10", "24", "50", "100"):
        if update.effective_chat.type != "private":
            await edit(q.message, "Delete Files is available in private chats only.", back())
            return
        delete_files.observe(ctx.bot, q.message)
        ok, failed = await delete_files.delete_recent(ctx.bot, k[0], int(parts[1]), q.message.message_id, owner=uid)
        await edit(q.message, f"Deleted {ok} message(s). Could not delete {failed}; Telegram may restrict older messages.",
                   kb([[("10", "delete:10"), ("24", "delete:24")],
                       [("50", "delete:50"), ("100", "delete:100")], [("⬅ Back", "opt:back")]]))
    elif data == "opt:users" and uid in admins:
        admin_actions.pop(k, None)
        await edit(q.message, "User management", users_keyboard())
    elif parts[0] == "users" and uid in admins and len(parts) >= 2:
        action = parts[1]
        if action == "panel_back":
            admin_actions.pop(k, None)
            await edit(q.message, "AnyZip Options", options(uid))
        elif action == "panel":
            admin_actions.pop(k, None)
            await edit(q.message, "User management", users_keyboard())
        elif action == "list":
            admin_actions.pop(k, None)
            body = "Authorized users:\n" + "\n".join(
                f"{u}{' (admin)' if u in admins else ''}" for u in sorted(users | admins))
            await edit(q.message, esc(body[:4000]), users_keyboard())
        elif action == "add":
            admin_actions[k] = q.message
            await edit(q.message, "Send the numeric Telegram user ID to add.",
                       kb([[("⬅ Back", "users:panel")]]))
        elif action == "remove":
            admin_actions.pop(k, None)
            notice = ""
            if len(parts) == 3 and parts[2].isdigit():
                target = int(parts[2])
                if target not in admins and target in users:
                    users.remove(target)
                    save_users()
                    notice = f"User {target} removed.\n\n"
            await edit(q.message, notice + ("Select a user ID to remove:" if users - admins else "No removable users."),
                       removable_keyboard())

async def user_admin(update, ctx):
    if update.effective_user.id not in admins:
        return
    cmd = update.effective_message.text.split()[0].split("@")[0]
    if cmd == "/users":
        await update.effective_message.reply_text("Authorized: " + ", ".join(map(str, sorted(users | admins))))
        return
    if len(ctx.args) != 1 or not ctx.args[0].isdigit():
        await update.effective_message.reply_text("Provide one numeric user ID.")
        return
    uid = int(ctx.args[0])
    if cmd == "/adduser":
        users.add(uid)
    elif uid not in admins:
        users.discard(uid)
    save_users()
    await update.effective_message.reply_text("Users updated.")

async def cleanup_worker():
    while True:
        await asyncio.sleep(30)
        if not job_lock.locked():
            store.cleanup()

async def post_init(app):
    await app.bot.set_my_commands([BotCommand("start", "Start AnyZip"), BotCommand("options", "Archive settings"), BotCommand("monthly", "Monthly statistics")])
    await app.bot.set_chat_menu_button(menu_button=MenuButtonCommands())
    app.bot_data["cleaner"] = asyncio.create_task(cleanup_worker())

async def post_shutdown(app):
    task = app.bot_data.get("cleaner")
    if task:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

def main():
    token = os.getenv("TELEGRAM_BOT_TOKEN") or os.environ["BOT_TOKEN"]
    delete_files.init(ROOT)
    base = os.getenv("TELEGRAM_BOT_API_BASE_URL")
    if base:
        base = base.rstrip("/")
        bot = delete_files.TrackingBot(token=token, base_url=base + "/bot", base_file_url=base + "/file/bot", local_mode=True)
    elif os.getenv("BOT_API_BASE_URL"):
        bot = delete_files.TrackingBot(token=token, base_url=os.environ["BOT_API_BASE_URL"],
            base_file_url=os.environ["BOT_API_FILE_URL"], local_mode=os.getenv("BOT_API_LOCAL", "").lower() == "true")
    else:
        bot = delete_files.TrackingBot(token=token)
    builder = Application.builder().bot(bot).post_init(post_init).post_shutdown(post_shutdown)
    app = builder.build()
    app.add_handler(MessageHandler(filters.ALL & ~filters.UpdateType.EDITED_MESSAGE, track_incoming), group=-1)
    for command, handler in [("start", start), ("menu", start), ("monthly", monthly_cmd), ("options", options_cmd), ("help", help_cmd), ("cancel", cancel_cmd), ("delete", delete_archive_cmd),
                             ("adduser", user_admin), ("removeuser", user_admin), ("users", user_admin)]:
        app.add_handler(CommandHandler(command, handler))
    app.add_handler(CallbackQueryHandler(callback))
    app.add_handler(MessageHandler(filters.UpdateType.EDITED_MESSAGE, edited_media))
    app.add_handler(MessageHandler(filters.ALL & ~filters.COMMAND, receive))
    app.run_polling(allowed_updates=Update.ALL_TYPES)

if __name__ == "__main__":
    main()
