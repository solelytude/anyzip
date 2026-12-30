"""Start the official Local Telegram Bot API server, then the AnyZip bot."""
import os
import signal
import socket
import subprocess
import sys
import time

children = []
stopping = False


def stop(signum=None, frame=None):
    global stopping
    stopping = True
    for child in children:
        if child.poll() is None:
            child.terminate()


def build_api_command():
    api_id = os.getenv("TELEGRAM_API_ID", "").strip()
    api_hash = os.getenv("TELEGRAM_API_HASH", "").strip()
    if not api_id or not api_hash:
        raise SystemExit("Set TELEGRAM_API_ID and TELEGRAM_API_HASH for the Local Telegram Bot API server.")
    return [
        "telegram-bot-api", "--api-id=" + api_id, "--api-hash=" + api_hash,
        "--local", "--http-ip-address=127.0.0.1", "--http-port=8081",
        "--dir=/tmp/telegram-api", "--verbosity=0",
    ]


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    if not os.getenv("TELEGRAM_BOT_TOKEN", "").strip():
        raise SystemExit("Set TELEGRAM_BOT_TOKEN.")

    os.makedirs("/tmp/telegram-api", exist_ok=True)
    os.environ.setdefault("TELEGRAM_BOT_API_BASE_URL", "http://127.0.0.1:8081")
    api = subprocess.Popen(build_api_command())
    children.append(api)
    try:
        deadline = time.monotonic() + 90
        while time.monotonic() < deadline and api.poll() is None and not stopping:
            try:
                with socket.create_connection(("127.0.0.1", 8081), timeout=1):
                    break
            except OSError:
                time.sleep(0.5)
        else:
            raise RuntimeError("Local Telegram Bot API did not start within 90 seconds.")

        bot = subprocess.Popen([sys.executable, "bot.py"])
        children.append(bot)
        while not stopping:
            for child in children:
                if child.poll() is not None:
                    print(f"Process exited with status {child.returncode}; stopping service.", flush=True)
                    return child.returncode or 1
            time.sleep(0.5)
        return 0
    finally:
        stop()
        for child in children:
            try:
                child.wait(timeout=10)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == "__main__":
    sys.exit(main())
