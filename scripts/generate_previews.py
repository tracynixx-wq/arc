#!/usr/bin/env python3
"""Generate short animated GIF previews for ARC media in Supabase Storage."""
import os
import subprocess
import tempfile
from pathlib import Path
from urllib.parse import quote

import httpx

SUPABASE_URL = os.environ["SUPABASE_URL"].rstrip("/")
SUPABASE_KEY = os.environ["SUPABASE_SERVICE_ROLE_KEY"]
BUCKET = os.getenv("SUPABASE_STORAGE_BUCKET", "arc-media")
FPS = max(20, min(30, int(os.getenv("PREVIEW_FPS", "20"))))
DURATION = max(2.0, min(3.0, float(os.getenv("PREVIEW_SECONDS", "2.5"))))
WIDTH = max(320, min(720, int(os.getenv("PREVIEW_WIDTH", "480"))))
BATCH = max(1, min(20, int(os.getenv("PREVIEW_BATCH", "8"))))
BASE_HEADERS = {"apikey": SUPABASE_KEY, "Authorization": f"Bearer {SUPABASE_KEY}"}


def api_url(path: str) -> str:
    return f"{SUPABASE_URL}{path}"


def update_row(client: httpx.Client, media_id: str, values: dict) -> None:
    response = client.patch(
        api_url("/rest/v1/arc_media"),
        params={"id": f"eq.{media_id}"},
        headers={**BASE_HEADERS, "Content-Type": "application/json", "Prefer": "return=minimal"},
        json=values,
    )
    response.raise_for_status()


def main() -> None:
    with httpx.Client(timeout=httpx.Timeout(120, connect=20)) as client:
        response = client.get(
            api_url("/rest/v1/arc_media"),
            params={
                "select": "id,storage_path,media_type,preview_status",
                "media_type": "in.(video,animation,video_note)",
                "preview_status": "in.(pending,failed)",
                "order": "created_at.asc",
                "limit": str(BATCH),
            },
            headers=BASE_HEADERS,
        )
        response.raise_for_status()
        rows = response.json()
        print(f"Found {len(rows)} media item(s) for preview generation")

        for row in rows:
            media_id = row["id"]
            original_path = row["storage_path"]
            safe_original = quote(original_path, safe="/")
            update_row(client, media_id, {"preview_status": "processing", "preview_error": None})
            try:
                source_response = client.get(
                    api_url(f"/storage/v1/object/{BUCKET}/{safe_original}"),
                    headers=BASE_HEADERS,
                )
                source_response.raise_for_status()
                with tempfile.TemporaryDirectory(prefix="arc-preview-") as tmp:
                    source = Path(tmp) / "source.bin"
                    palette = Path(tmp) / "palette.png"
                    output = Path(tmp) / "preview.gif"
                    source.write_bytes(source_response.content)

                    vf = f"fps={FPS},scale={WIDTH}:-1:flags=lanczos"
                    palette_cmd = [
                        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-i", str(source), "-t", str(DURATION),
                        "-vf", f"{vf},palettegen=stats_mode=diff",
                        str(palette),
                    ]
                    subprocess.run(palette_cmd, check=True, timeout=180)
                    gif_filter = f"{vf}[x];[x][1:v]paletteuse=dither=bayer:bayer_scale=3"
                    gif_cmd = [
                        "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                        "-i", str(source), "-i", str(palette), "-t", str(DURATION),
                        "-filter_complex", gif_filter, "-loop", "0", str(output),
                    ]
                    subprocess.run(gif_cmd, check=True, timeout=180)
                    gif_bytes = output.read_bytes()
                    if not gif_bytes or len(gif_bytes) < 100:
                        raise RuntimeError("FFmpeg produced an empty preview")

                    preview_path = f"previews/{media_id}.gif"
                    upload = client.post(
                        api_url(f"/storage/v1/object/{BUCKET}/{quote(preview_path, safe='/')}"),
                        headers={**BASE_HEADERS, "Content-Type": "image/gif", "x-upsert": "true"},
                        content=gif_bytes,
                    )
                    upload.raise_for_status()
                    update_row(client, media_id, {
                        "preview_path": preview_path,
                        "preview_status": "ready",
                        "preview_error": None,
                    })
                    print(f"Preview ready: {media_id} ({len(gif_bytes)} bytes, {FPS} fps, {DURATION}s)")
            except Exception as exc:
                message = str(exc)[:500]
                update_row(client, media_id, {"preview_status": "failed", "preview_error": message})
                print(f"Preview failed for {media_id}: {message}")


if __name__ == "__main__":
    main()
