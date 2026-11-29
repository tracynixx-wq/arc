import hashlib
import hmac
import json
import logging
import os
import time
import uuid
from typing import Any
from urllib.parse import parse_qsl, quote

import httpx
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"))
log = logging.getLogger("arc")
# Telegram bot URLs contain credentials; never emit HTTP request URLs to logs.
logging.getLogger("httpx").setLevel(logging.WARNING)
logging.getLogger("httpcore").setLevel(logging.WARNING)

BOT_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "")
WEBHOOK_SECRET = os.getenv("TELEGRAM_WEBHOOK_SECRET", "")
OWNER_ID = int(os.getenv("TELEGRAM_OWNER_ID", "0") or "0")
SUPABASE_URL = os.getenv("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
SITE_URL = os.getenv("SITE_URL", "").rstrip("/")
SITE_PASSWORD = os.getenv("ARC_SITE_PASSWORD", "")
SESSION_SECRET = os.getenv("ARC_SESSION_SECRET", "")
SESSION_COOKIE = "arc_session"
BUCKET = os.getenv("SUPABASE_STORAGE_BUCKET", "arc-media")
MAX_FILE_BYTES = int(os.getenv("MAX_FILE_BYTES", str(20 * 1024 * 1024)))

app = FastAPI(title="ARC Telegram Media Ingest", version="1.0.0")
app.mount("/static", StaticFiles(directory="app/static"), name="static")


def configured() -> bool:
    return all((BOT_TOKEN, WEBHOOK_SECRET, OWNER_ID, SUPABASE_URL, SUPABASE_KEY, SITE_PASSWORD, SESSION_SECRET))


def telegram_headers() -> dict[str, str]:
    return {"Content-Type": "application/json"}


def supabase_headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    result = {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}
    if extra:
        result.update(extra)
    return result


async def telegram_call(method: str, payload: dict[str, Any]) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=40) as client:
        response = await client.post(
            f"https://api.telegram.org/bot{BOT_TOKEN}/{method}",
            json=payload,
        )
        response.raise_for_status()
        data = response.json()
        if not data.get("ok"):
            raise RuntimeError(f"Telegram {method} failed: {data}")
        return data["result"]


async def send_message(chat_id: int, text: str) -> None:
    await telegram_call("sendMessage", {"chat_id": chat_id, "text": text})


def extract_media(message: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    if message.get("photo"):
        return "photo", message["photo"][-1]
    for key in ("video", "animation", "document", "audio", "voice", "video_note"):
        if message.get(key):
            return key, message[key]
    return None


async def store_media(message: dict[str, Any], media_type: str, item: dict[str, Any]) -> None:
    file_id = item["file_id"]
    file_info = await telegram_call("getFile", {"file_id": file_id})
    file_path = file_info["file_path"]
    async with httpx.AsyncClient(timeout=90) as client:
        download = await client.get(f"https://api.telegram.org/file/bot{BOT_TOKEN}/{file_path}")
        download.raise_for_status()
        content = download.content
        if len(content) > MAX_FILE_BYTES:
            raise ValueError(f"Файл превышает лимит {MAX_FILE_BYTES // (1024 * 1024)} МБ.")
        mime = item.get("mime_type") or download.headers.get("content-type", "application/octet-stream")
        ext = os.path.splitext(item.get("file_name") or file_path)[1][:12]
        object_path = f"{OWNER_ID}/{time.strftime('%Y/%m')}/{uuid.uuid4().hex}{ext}"
        upload = await client.post(
            f"{SUPABASE_URL}/storage/v1/object/{BUCKET}/{quote(object_path, safe='/')}",
            headers=supabase_headers({"Content-Type": mime, "x-upsert": "false"}),
            content=content,
        )
        upload.raise_for_status()
        record = {
            "owner_telegram_id": OWNER_ID,
            "storage_path": object_path,
            "media_type": media_type,
            "mime_type": mime,
            "file_name": item.get("file_name"),
            "file_size": len(content),
            "caption": message.get("caption"),
            "telegram_file_id": file_id,
            "telegram_message_id": message["message_id"],
            "telegram_chat_id": message["chat"]["id"],
            "media_group_id": message.get("media_group_id"),
            "preview_status": "pending" if media_type in ("video", "animation", "video_note") else "skipped",
        }
        inserted = await client.post(
            f"{SUPABASE_URL}/rest/v1/arc_media",
            headers=supabase_headers({"Content-Type": "application/json", "Prefer": "return=minimal"}),
            json=record,
        )
        if inserted.is_error:
            # Avoid orphaned storage objects if the database insert fails.
            await client.delete(
                f"{SUPABASE_URL}/storage/v1/object/{BUCKET}/{quote(object_path, safe='/')}",
                headers=supabase_headers(),
            )
            inserted.raise_for_status()


@app.on_event("startup")
async def register_telegram_webhook() -> None:
    if configured() and SITE_URL:
        try:
            await telegram_call("setWebhook", {
                "url": f"{SITE_URL}/telegram/webhook",
                "secret_token": WEBHOOK_SECRET,
                "allowed_updates": ["message"],
            })
            log.info("Telegram webhook registered")
        except Exception:
            log.exception("Could not register Telegram webhook")

@app.get("/")
async def index() -> FileResponse:
    return FileResponse("app/static/index.html")


@app.get("/health")
async def health() -> dict[str, Any]:
    return {"ok": True, "service": "arc-telegram-ingest", "configured": configured()}


async def delete_telegram_message(chat_id: int, message_id: int) -> None:
    try:
        await telegram_call("deleteMessage", {"chat_id": chat_id, "message_id": message_id})
    except Exception:
        # Telegram may reject deletion for messages outside the bot's permissions/window.
        log.warning("Could not delete Telegram message %s in chat %s", message_id, chat_id)


@app.post("/telegram/webhook")
async def telegram_webhook(request: Request, x_telegram_bot_api_secret_token: str | None = Header(default=None)):
    if not configured():
        raise HTTPException(503, "Service is not configured")
    if not x_telegram_bot_api_secret_token or not hmac.compare_digest(x_telegram_bot_api_secret_token, WEBHOOK_SECRET):
        raise HTTPException(401, "Invalid webhook secret")
    update = await request.json()
    message = update.get("message") or update.get("edited_message")
    if not message:
        return {"ok": True}

    chat_id = message.get("chat", {}).get("id")
    message_id = message.get("message_id")
    text_value = (message.get("text") or "").strip()
    # /start is the only message intentionally kept in the chat.
    if text_value == "/start" or text_value.startswith("/start "):
        return {"ok": True}
    if not chat_id or not message_id:
        return {"ok": True}

    sender_id = message.get("from", {}).get("id")
    ingest_ok = True
    if sender_id == OWNER_ID:
        media = extract_media(message)
        if media:
            try:
                await store_media(message, media[0], media[1])
            except Exception:
                ingest_ok = False
                log.exception("Failed to ingest Telegram media")

    # Keep a failed upload in chat so the owner can retry; delete all other incoming messages.
    if ingest_ok:
        await delete_telegram_message(chat_id, message_id)
    return {"ok": True}


@app.patch("/api/media/{media_id}/favorite")
async def set_favorite(media_id: str, request: Request):
    if not valid_session(request.cookies.get(SESSION_COOKIE)):
        raise HTTPException(401, "Требуется вход")
    body = await request.json()
    favorite = body.get("is_favorite")
    if not isinstance(favorite, bool):
        raise HTTPException(400, "Ожидается булево значение is_favorite")
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.patch(
            f"{SUPABASE_URL}/rest/v1/arc_media",
            headers=supabase_headers({"Content-Type": "application/json", "Prefer": "return=minimal"}),
            params={"id": f"eq.{media_id}", "owner_telegram_id": f"eq.{OWNER_ID}"},
            json={"is_favorite": favorite},
        )
        response.raise_for_status()
    return {"ok": True, "is_favorite": favorite}


def make_session() -> str:
    issued = str(int(time.time()))
    signature = hmac.new(SESSION_SECRET.encode(), issued.encode(), hashlib.sha256).hexdigest()
    return f"{issued}.{signature}"


def valid_session(value: str | None) -> bool:
    if not value or "." not in value:
        return False
    issued, signature = value.split(".", 1)
    if not issued.isdigit() or abs(int(time.time()) - int(issued)) > 7 * 24 * 60 * 60:
        return False
    expected = hmac.new(SESSION_SECRET.encode(), issued.encode(), hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


@app.post("/api/login")
async def login(request: Request):
    body = await request.json()
    supplied = str(body.get("password", ""))
    if not hmac.compare_digest(supplied, SITE_PASSWORD):
        raise HTTPException(401, "Неверный пароль")
    response = JSONResponse({"ok": True})
    response.set_cookie(SESSION_COOKIE, make_session(), httponly=True, secure=True, samesite="strict", max_age=604800, path="/")
    return response


@app.post("/api/logout")
async def logout():
    response = JSONResponse({"ok": True})
    response.delete_cookie(SESSION_COOKIE, path="/")
    return response


@app.get("/api/session")
async def session_check(request: Request):
    return {"authenticated": valid_session(request.cookies.get(SESSION_COOKIE))}


@app.get("/api/media")
async def list_media(request: Request, limit: int = 100):
    if not valid_session(request.cookies.get(SESSION_COOKIE)):
        raise HTTPException(401, "Требуется вход")
    limit = max(1, min(limit, 200))
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(
            f"{SUPABASE_URL}/rest/v1/arc_media",
            headers=supabase_headers(),
            params={"owner_telegram_id": f"eq.{OWNER_ID}", "select": "*", "order": "created_at.desc", "limit": str(limit)},
        )
        response.raise_for_status()
        rows = response.json()
        for row in rows:
            signed = await client.post(
                f"{SUPABASE_URL}/storage/v1/object/sign/{BUCKET}/{quote(row['storage_path'], safe='/')}",
                headers=supabase_headers({"Content-Type": "application/json"}),
                json={"expiresIn": 3600},
            )
            signed.raise_for_status()
            signed_path = signed.json().get("signedURL") or signed.json().get("signedUrl")
            row["url"] = f"{SUPABASE_URL}/storage/v1{signed_path}" if signed_path and signed_path.startswith("/") else f"{SUPABASE_URL}{signed_path}"
            row["preview_url"] = None
            if row.get("preview_path") and row.get("preview_status") == "ready":
                preview = await client.post(
                    f"{SUPABASE_URL}/storage/v1/object/sign/{BUCKET}/{quote(row['preview_path'], safe='/')}",
                    headers=supabase_headers({"Content-Type": "application/json"}),
                    json={"expiresIn": 3600},
                )
                preview.raise_for_status()
                preview_path = preview.json().get("signedURL") or preview.json().get("signedUrl")
                row["preview_url"] = f"{SUPABASE_URL}/storage/v1{preview_path}" if preview_path and preview_path.startswith("/") else f"{SUPABASE_URL}{preview_path}"
            row.pop("telegram_file_id", None)
            row.pop("telegram_chat_id", None)
            row.pop("owner_telegram_id", None)
        return {"items": rows}
