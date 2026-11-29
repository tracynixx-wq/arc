# ARC — private media archive

Telegram bot → private Supabase Storage → personal website gallery.

## Behaviour
- Send a photo, video, GIF/animation, document, audio, voice message or video note to the Telegram bot.
- The service downloads the original from Telegram, stores it in the private `arc-media` bucket and writes metadata to Postgres.
- The bot replies with the personal website URL after a successful upload.
- The website is a normal responsive website, not a Telegram Mini App. It uses a password login and an HttpOnly, Secure, SameSite cookie.
- Media URLs are signed for one hour and are only returned after website authentication.

## Render environment
Set these variables on the Render web service:
- `TELEGRAM_BOT_TOKEN`: a fresh bot token from BotFather (do not reuse a token that was previously shared in chat).
- `TELEGRAM_WEBHOOK_SECRET`: a random secret string.
- `TELEGRAM_OWNER_ID`: `9215131517`.
- `SUPABASE_URL`: `https://olgutlpnnskazmsnbgtk.supabase.co`.
- `SUPABASE_SERVICE_ROLE_KEY`: service-role key for this Supabase project; server-side only.
- `SITE_URL`: exact HTTPS URL of the deployed Render service.
- `ARC_SITE_PASSWORD`: a strong password for the personal website.
- `ARC_SESSION_SECRET`: a separate long random secret for signing login cookies.
- `SUPABASE_STORAGE_BUCKET`: `arc-media`.
- `MAX_FILE_BYTES`: `20971520` (20 MiB).

The service registers the Telegram webhook on startup when all required settings are present. Do not place tokens or passwords in GitHub.

## Supabase
Apply `supabase/migrations/202611290001_arc_media.sql`. It creates the private metadata table and private Storage bucket.

## Deploy
Create a Render Docker web service from branch `feature/telegram-media-ingest`. The included `render.yaml` describes the service. Configure the environment variables above, deploy, then open the service URL and sign in.

## Health check
`GET /health` returns the service status and whether required configuration is present.
