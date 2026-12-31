import hashlib
import os
import shutil
import time
from pathlib import Path

TTL = max(1, int(os.getenv('ANYZIP_CACHE_TTL_SECONDS', '3600')))
MIB = 1024 * 1024
MAX_INPUT = 490 * MIB
RESERVE = max(0, int(os.getenv('ANYZIP_DISK_RESERVE_BYTES', str(32 * MIB))))
CACHE_BUDGET = max(0, int(os.getenv('ANYZIP_STORAGE_BUDGET_BYTES', str(1024 * MIB))))

def safe_name(name):
    name = str(name or "file").replace("\\", "/").split("/")[-1]
    name = "".join(c for c in name if ord(c) >= 32 and c != "\x7f").strip(" .")
    return name[:180] or "file"

def unique_name(name, used):
    name = safe_name(name)
    stem, suffix = Path(name).stem, Path(name).suffix
    candidate, i = name, 2
    while candidate.casefold() in used:
        candidate = f"{stem} ({i}){suffix}"
        i += 1
    used.add(candidate.casefold())
    return candidate

class Storage:
    def __init__(self, root):
        self.root = Path(root)
        self.cache = self.root / "cache"
        self.jobs = self.root / "jobs"
        self.cache.mkdir(parents=True, exist_ok=True)
        self.jobs.mkdir(parents=True, exist_ok=True)

    def cached(self, unique_id):
        return self.cache / hashlib.sha256(unique_id.encode()).hexdigest()

    def hit(self, unique_id):
        p = self.cached(unique_id)
        if p.is_file() and time.time() - p.stat().st_mtime < TTL:
            return p
        return None

    def cleanup(self, protected=(), force=False):
        protected = set(protected)
        for p in self.cache.iterdir():
            if p not in protected and (force or time.time() - p.stat().st_mtime >= TTL):
                if p.is_file():
                    p.unlink(missing_ok=True)

    def trim_cache(self, incoming, protected=()):
        protected = set(protected)
        files = [p for p in self.cache.iterdir() if p.is_file()]
        used = sum(p.stat().st_size for p in files)
        for p in sorted(files, key=lambda p: p.stat().st_mtime):
            if used + incoming <= CACHE_BUDGET:
                break
            if p not in protected:
                used -= p.stat().st_size
                p.unlink(missing_ok=True)

    def ensure_space(self, needed, protected=()):
        self.cleanup(protected)
        def available():
            used = sum(p.stat().st_size for p in self.root.rglob("*") if p.is_file())
            return min(shutil.disk_usage(self.root).free, max(0, CACHE_BUDGET - used))
        if available() < needed + RESERVE:
            self.cleanup(protected, force=True)
        if available() < needed + RESERVE:
            raise OSError("Not enough managed disk space for this operation")

    def clean_all(self):
        # Caller holds the global job lock.
        for folder in (self.cache, self.jobs):
            for p in folder.iterdir():
                if p.is_dir():
                    shutil.rmtree(p)
                else:
                    p.unlink(missing_ok=True)
