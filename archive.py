import asyncio
import zipfile
from storage import unique_name

CHUNK = 1024 * 1024

def progress_step(size):
    if size <= 200 * 1024**2:
        return 50
    if size <= 350 * 1024**2:
        return 25
    return 15

async def make_zip(files, output, total, report):
    used = set()
    done = 0
    step = progress_step(total)
    last = -1
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED,
                         compresslevel=6, allowZip64=True) as archive:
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
    await report(100)
