# ARC Telegram Media Ingest

A Telegram webhook service that accepts media from the configured owner, stores the binary in Supabase Storage, writes metadata to Postgres, and opens a Telegram Mini App gallery.

## Supported media
Photos, videos, animations/GIFs, documents, audio, voice messages and video notes. Albums are accepted as individual Telegram updates and remain grouped by `media_group_id`.

## Required configuration
Set these as Render environment variables (never commit real values):
- `TELEGRAM_BOT_TOKEN` — token from BotFather.
- `TELEGRAM_WEBHOOK_SECRET` — random secret used by Telegram's webhook header.
- `TELEGRAM_OWNER_ID` — numeric Telegram user ID allowed to upload and view the library.
- `SUPABASE_URL`
- `SUPABASE_SERVICE_ROLE_KEY` — server-side only; never expose to the browser.
- `MINI_APP_URL` — public HTTPS URL of this service, e.g. `https://<service>.onrender.com/`.
- Optional: `SUPABASE_STORAGE_BUCKET=arc-media`, `MAX_FILE_BYTES=20971520`.

## Supabase setup
1. Create a private Storage bucket named `arc-media`.
2. Apply `supabase/migrations/202611290001_arc_media.sql`.
3. Keep the service-role key only in Render environment variables.

## Deploy and connect Telegram
1. Deploy this repository/branch on Render as a Docker web service.
2. Add the environment variables above.
3. Set the Telegram webhook once (replace placeholders locally; do not commit the URL or token):

```bash
curl -X POST "https://api.telegram.org/bot$TELEGRAM_BOT_TOKEN/setWebhook" \
  -d "url=$MINI_APP_URL/telegram/webhook" \
  -d "secret_token=$TELEGRAM_WEBHOOK_SECRET"
```

4. In BotFather, configure the Mini App domain to the deployed HTTPS host. The bot replies with an **Открыть ARC** Web App button after successful uploads.
5. Open the bot and send a test photo. Confirm it appears in the Mini App.

## Security
- Webhook requests require Telegram's secret-token header.
- Only `TELEGRAM_OWNER_ID` can upload or read media.
- Mini App requests validate Telegram `initData` HMAC and reject stale sessions.
- Supabase service-role credentials and Telegram bot token stay server-side.
- Storage objects are private; the API issues one-hour signed URLs after authorization.

## Local run
```bash
pip install -r requirements.txt
uvicorn app.main:app --reload --port 10000
``

Run the SQL migration and set the environment variables before testing upload/API routes.
