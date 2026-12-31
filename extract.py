"""Selective archive extraction. Never let archive paths become disk paths."""
import asyncio
import os
import shutil
import time
import zipfile
import rarfile
from pathlib import Path
from storage import safe_name, unique_name, MIB

class ExtractError(Exception):
    pass

class PasswordRequired(ExtractError):
    pass

def executable():
    exe = shutil.which("7zz") or shutil.which("7z")
    if not exe:
        raise ExtractError("7-Zip is not installed")
    return exe

def valid_member(name):
    parts = name.replace("\\", "/").split("/")
    return bool(name) and not name.startswith(("/", "\\")) and not any(
        p in ("", ".", "..") or ":" in p or any(ord(c) < 32 for c in p) for p in parts)

async def command(args, limit=8*MIB):
    proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    data = bytearray()
    try:
        while chunk := await proc.stdout.read(65536):
            data.extend(chunk)
            if len(data) > limit:
                raise ExtractError("Archive listing is too large")
        code = await proc.wait()
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
    return code, data.decode("utf-8", "replace")

def parse_listing(text):
    # -slt separates the archive header from member records with ten dashes.
    if "----------" not in text:
        return []
    records = []
    for block in text.split("----------", 1)[1].strip().split("\n\n"):
        fields = {}
        for line in block.splitlines():
            if " = " in line:
                key, value = line.split(" = ", 1)
                fields[key] = value
        name = fields.get("Path")
        if not name or fields.get("Folder") == "+" or fields.get("Attributes", "").startswith("D"):
            continue
        if not valid_member(name) or fields.get("Symbolic Link") or fields.get("Hard Link") or "L" in fields.get("Attributes", ""):
            raise ExtractError("Unsafe archive member: " + name[:120])
        try:
            size = int(fields["Size"])
            if size < 0:
                raise ValueError()
        except (KeyError, ValueError):
            raise ExtractError("Invalid member size")
        records.append(dict(name=name, size=size, encrypted=fields.get("Encrypted") == "+"))
    if len(records) > 5000:
        raise ExtractError("Archive contains more than 5000 files")
    if len({x["name"] for x in records}) != len(records):
        raise ExtractError("Duplicate archive member paths are not supported")
    return records

def is_rar(path):
    with open(path, "rb") as f:
        return f.read(8).startswith(b"Rar!\x1a\x07")

def rar_listing(path, password):
    try:
        with rarfile.RarFile(path) as archive:
            if password:
                archive.setpassword(password)
            infos = archive.infolist()
            if archive.needs_password() and not infos and not password:
                raise PasswordRequired("Password required for archive headers")
            items = []
            for info in infos:
                if info.isdir():
                    continue
                if not valid_member(info.filename) or info.is_symlink():
                    raise ExtractError("Unsafe RAR member")
                items.append(dict(name=info.filename, size=info.file_size,
                                  encrypted=info.needs_password()))
            if len(items) > 5000 or len({x["name"] for x in items}) != len(items):
                raise ExtractError("Too many or duplicate archive members")
            return items
    except (rarfile.PasswordRequired, rarfile.RarWrongPassword) as exc:
        raise PasswordRequired("Password required or incorrect") from exc
    except rarfile.Error as exc:
        raise ExtractError("Cannot read RAR archive: " + str(exc)) from exc

async def list_archive(path, password=None):
    if is_rar(path):
        return await asyncio.to_thread(rar_listing, path, password)
    # ZIP central directory can be read without decompressing members.
    if zipfile.is_zipfile(path):
        try:
            with zipfile.ZipFile(path) as z:
                items = []
                for info in z.infolist():
                    if info.is_dir():
                        continue
                    if not valid_member(info.filename) or (info.external_attr >> 16) & 0o170000 == 0o120000:
                        raise ExtractError("Unsafe archive member: " + info.filename[:120])
                    items.append(dict(name=info.filename, size=info.file_size, encrypted=bool(info.flag_bits & 1)))
                if len(items) > 5000 or len({x["name"] for x in items}) != len(items):
                    raise ExtractError("Too many or duplicate archive members")
                return items
        except zipfile.BadZipFile as exc:
            raise ExtractError("Invalid ZIP archive") from exc
    args = [executable(), "l", "-slt", "-sccUTF-8", "-p__anyzip_no_password__", "--", str(path)]
    code, text = await command(args)
    header_protected = False
    if code and password:
        args[4] = "-p" + password
        code, text = await command(args)
        header_protected = code == 0
    if code:
        if any(s in text.lower() for s in ("password", "encrypted", "wrong password")):
            raise PasswordRequired("Password required or incorrect")
        raise ExtractError("Cannot read archive: " + text[-350:])
    items = parse_listing(text)
    if header_protected:
        for item in items:
            item["encrypted"] = True
    return items

async def extract_member(path, item, output, password=None):
    # 7-Zip supports AES ZIP, 7z and RAR; stdout avoids path traversal and links.
    args = [executable(), "x", "-so", "-y", "-spd", "-r-", "-p" + (password or "__anyzip_no_password__"),
            "--", str(path), item["name"]]
    if is_rar(path):
        args = ["unrar", "p", "-inul", "-idq", "-p" + password if password else "-p-",
                "--", str(path), item["name"]]
    proc = await asyncio.create_subprocess_exec(*args, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    err = asyncio.create_task(proc.stderr.read(65536))
    count = 0
    try:
        with open(output, "wb") as f:
            while chunk := await proc.stdout.read(1024*1024):
                count += len(chunk)
                if count > item["size"]:
                    raise ExtractError("Extracted data exceeds declared size")
                f.write(chunk)
        code = await proc.wait()
        detail = (await err).decode("utf-8", "replace")
        if code or count != item["size"]:
            if item["encrypted"] or "password" in detail.lower():
                raise PasswordRequired("Incorrect password or damaged encrypted archive")
            raise ExtractError("Extraction failed: " + detail[-250:])
    finally:
        if proc.returncode is None:
            proc.kill()
            await proc.wait()
        if not err.done():
            err.cancel()
            await asyncio.gather(err, return_exceptions=True)

async def extract_selected(path, items, work, password, report):
    import psutil
    start = time.monotonic()
    samples = []
    peak = 0
    proc = psutil.Process()
    async def monitor():
        nonlocal peak
        psutil.cpu_percent(None)
        while True:
            await asyncio.sleep(.2)
            samples.append(psutil.cpu_percent(None))
            try:
                peak = max(peak, proc.memory_info().rss + sum(c.memory_info().rss for c in proc.children(recursive=True)))
            except psutil.Error:
                pass
    task = asyncio.create_task(monitor())
    used, outputs = set(), []
    try:
        for i, item in enumerate(items, 1):
            name = unique_name(item["name"], used)
            out = work / name
            await report(i, len(items), name)
            await extract_member(path, item, out, password)
            outputs.append((out, name))
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    return outputs, dict(seconds=time.monotonic()-start, cpu=sum(samples)/len(samples) if samples else 0, ram=peak)
