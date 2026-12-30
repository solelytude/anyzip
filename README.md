# AnyZip

Telegram batch ZIP bot. Send files, choose ZIP, then send a name and press OK or Skip to use the first file's stem. The same menu is updated as files arrive. /cancel cancels a batch or running job.

RAR, UNK and UNK Mode are placeholders, not implemented. /options includes storage, help and admin user management. Delete Files is a placeholder until message tracking is implemented.

## Railway variables

Set these privately in the service's Variables tab:

- TELEGRAM_BOT_TOKEN: required, token from BotFather (BOT_TOKEN is also accepted by the bot; use TELEGRAM_BOT_TOKEN for the local server launcher).
- TELEGRAM_API_ID: required, numeric application ID from https://my.telegram.org/apps.
- TELEGRAM_API_HASH: required, application hash from the same page. Reuse the AnyMP3/AnyMedia application credentials.
- ALLOWED_USER_IDS: optional comma-separated numeric Telegram IDs, used to seed the user list on first startup. Unlike AnyMP3, an empty list permits admins only.
- BOT_ADMIN_IDS: optional comma-separated admin IDs; default 1159022476.
- DATA_DIR: optional, defaults to /app/data. Mount a Railway volume at /app/data for persistent users and cache.
- TELEGRAM_BOT_API_BASE_URL: optional; the launcher defaults to http://127.0.0.1:8081. Do not expose the local API publicly.
- ANYZIP_STORAGE_BUDGET_BYTES: optional cache target, default 1073741824 (1 GiB). Active files may temporarily exceed the target; actual disk space is checked separately.
- ANYZIP_CACHE_TTL_SECONDS: optional cache retention, default 3600 seconds.
- ANYZIP_DISK_RESERVE_BYTES: optional free disk reserve, default 33554432 (32 MiB).

The local API server is built into the Docker image and started before the bot, as in AnyMP3. Its working directory is /tmp/telegram-api. No separate public service is needed. The first build can take several minutes.

For an existing bot migrating from the cloud Bot API, stop the old bot and call the cloud Bot API logOut method once before starting the local server. Do not run the same token against both servers simultaneously.

Never commit credentials. Admins can use /adduser ID, /removeuser ID and /users. The user list is stored in DATA_DIR/users.json; changing ALLOWED_USER_IDS after the first startup does not overwrite it.

## Storage

Input limit is 490 MiB per batch. A reserve plus ZIP overhead is checked against actual free disk space. Unneeded cached inputs are evicted first; active inputs are protected. Jobs are serialized. Output and partial downloads are removed when the job ends, including on cancellation. Clean Storage clears managed cache and job files when no job is running. Actual capacity depends on free space and Telegram limits.

## Tests

Run `pip install -r requirements.txt` and `python -m unittest discover -s tests -v`.
