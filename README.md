# AnyZip

Telegram batch ZIP bot. Send files, choose ZIP, then send a name and press OK or Skip to use the first file's stem. The same menu is updated as files arrive. /cancel cancels a batch or running job.

RAR, UNK and UNK Mode are placeholders, not implemented. /options includes storage, help and admin user management. Delete Files is a placeholder until message tracking is implemented.

## Deployment

Deploy the repository using the Dockerfile (e.g. on Railway). Set BOT_TOKEN to the BotFather token. Never commit the token. Set DATA_DIR to a directory on a persistent volume (e.g. /data) if cache and authorized users should survive restarts. The default admin ID is 1159022476; optionally set BOT_ADMIN_IDS to comma-separated IDs. Admins can use /adduser ID, /removeuser ID and /users. ALLOWED_USER_IDS seeds the initial user list.

The standard Telegram Bot API has a 20 MB download limit. For larger files, configure a local Telegram Bot API server and set BOT_API_BASE_URL and BOT_API_FILE_URL to its bot and file endpoints, respectively (including the /bot and /file/bot suffixes). BOT_API_LOCAL=true enables local mode. The bot must have access to the server's returned file paths when using local mode. The server must be configured separately. Follow Telegram's migration instructions before switching an existing bot to a local server.

## Storage

Input limit is 490 MiB per batch. A 32 MiB reserve plus ZIP overhead is checked against actual free disk space. Cached inputs expire after five minutes. If a new job needs space, unneeded cached inputs are evicted first; active inputs are protected. Jobs are serialized to prevent competing disk usage. Output and partial downloads are removed when the job ends, including on cancellation. Clean Storage clears managed cache and job files when no job is running. Actual capacity depends on free space and Telegram limits.

## Tests

Run `pip install -r requirements.txt` and `python -m unittest discover -s tests -v`.
