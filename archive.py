import asyncio
import os
import shutil
import tempfile
import time
import zipfile
import psutil
from storage import unique_name

CHUNK = 1024 * 1024

def progress_step(size):
    if size <= 200 * 1024**2:
        return 50
    if size <= 350 * 1024**2:
        return 25
    return 15

async def make_archive(files, output, total, report, fmt="zip", password=None):
    if fmt not in ("zip", "7z"):
        raise ValueError("Unsupported archive format")
    start = time.monotonic()
    samples = []
    peak = 0
    proc = psutil.Process()
    async def monitor():
        nonlocal peak
        psutil.cpu_percent(None)
        while True:
            await asyncio.sleep(0.2)
            samples.append(psutil.cpu_percent(None))
            try:
                peak = max(peak, proc.memory_info().rss + sum(c.memory_info().rss for c in proc.children(recursive=True)))
            except psutil.Error:
                pass
    task = asyncio.create_task(monitor())
    try:
        if fmt == "zip" and not password:
            used = set()
            done = 0
            step = progress_step(total)
            last = -1
            with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6, allowZip64=True) as archive:
                for path, name in files:
                    with open(path, "rb") as src, archive.open(unique_name(name, used), "w", force_zip64=True) as dst:
                        while chunk := src.read(CHUNK):
                            dst.write(chunk)
                            done += len(chunk)
                            percent = min(100, int(done * 100 / max(total, 1)))
                            bucket = percent // step
                            if bucket != last:
                                last = bucket
                                await report(percent)
                            await asyncio.sleep(0)
        else:
            with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
                used = set()
                for path, name in files:
                    os.link(path, os.path.join(tmp, unique_name(name, used)))
                exe = shutil.which("7zz") or shutil.which("7z")
                if not exe:
                    raise OSError("7-Zip is not installed")
                cmd = [exe, "a", "-y", "-t" + fmt, "-mx=5"]
                if password:
                    cmd.append("-p" + password)
                    cmd.append("-mem=AES256" if fmt == "zip" else "-mhe=on")
                cmd.extend([str(output.resolve()), "."])
                await report(0)
                child = await asyncio.create_subprocess_exec(*cmd, cwd=tmp, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
                try:
                    code = await child.wait()
                except asyncio.CancelledError:
                    child.kill()
                    await child.wait()
                    raise
                if code:
                    raise OSError("Archive creation failed")
        await report(100)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
    return {"seconds": time.monotonic() - start, "cpu": sum(samples) / len(samples) if samples else 0.0, "ram": peak}

async def make_zip(files, output, total, report):
    return await make_archive(files, output, total, report, "zip")
