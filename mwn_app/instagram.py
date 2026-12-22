"""Publish a rendered clip to Instagram as a Reel (official Instagram API).

Uses the "Instagram API with Instagram Login" (graph.instagram.com), which works
with Instagram Business and Creator accounts. The video is uploaded straight
from this PC with a resumable upload, so it does not need to be hosted online.

Setup (once): see INSTAGRAM_SETUP.md. The token is saved on the Setup tab
(keys.py). The app reads these from its environment, like OPENAI_API_KEY:

* ``INSTAGRAM_ACCESS_TOKEN`` (required): long-lived token with the
  ``instagram_business_basic`` and ``instagram_business_content_publish``
  permissions.
* ``INSTAGRAM_USER_ID`` (optional): looked up from the token when missing.
* ``INSTAGRAM_GRAPH_VERSION`` (optional): API version, default below.

Flow: create a REELS container (upload_type=resumable) -> upload the MP4 bytes
to the returned rupload URI -> poll the container until FINISHED ->
media_publish -> read the permalink.
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Callable

GRAPH_HOST = "https://graph.instagram.com"
RUPLOAD_HOST = "https://rupload.facebook.com/ig-api-upload"
DEFAULT_GRAPH_VERSION = "v23.0"
CAPTION_LIMIT = 2200  # Instagram's caption limit
HASHTAG_LIMIT = 30
SETUP_GUIDE = "INSTAGRAM_SETUP.md"

# Indirection so tests can replace network access.
_urlopen = urllib.request.urlopen
_sleep = time.sleep


class InstagramError(RuntimeError):
    """A readable publishing error (shown to the user as-is)."""


class InstagramUnreachable(InstagramError):
    """No answer: this says nothing about the access token."""


def graph_version() -> str:
    return os.environ.get("INSTAGRAM_GRAPH_VERSION", "").strip() or DEFAULT_GRAPH_VERSION


def credentials() -> tuple[str, str]:
    """``(access_token, user_id)``; user_id may be "" (looked up later)."""
    token = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip()
    if not token:
        raise InstagramError(
            "Instagram is not connected yet. Open Setup, find Instagram and add your access token."
        )
    return token, os.environ.get("INSTAGRAM_USER_ID", "").strip()


def is_configured() -> bool:
    return bool(os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip())


def check_caption(caption: str) -> str:
    caption = (caption or "").strip()
    if len(caption) > CAPTION_LIMIT:
        raise InstagramError(
            f"The post text is {len(caption)} characters; Instagram allows {CAPTION_LIMIT}. "
            "Shorten it first: More, then Edit post text."
        )
    hashtags = re.findall(r"(?<!\w)#\w+", caption)
    if len(hashtags) > HASHTAG_LIMIT:
        raise InstagramError(
            f"The post text has {len(hashtags)} hashtags; Instagram allows {HASHTAG_LIMIT}."
        )
    return caption


def _friendly_error(status: int, payload: dict[str, Any] | None, fallback: str) -> InstagramError:
    error = (payload or {}).get("error") or {}
    message = str(error.get("error_user_msg") or error.get("message") or fallback).strip()
    code = error.get("code")
    if code == 190 or status == 401:
        return InstagramError(
            "Instagram rejected the access token (it may have expired; long-lived tokens last "
            f"60 days). Create a new one and add it under Setup, Instagram. Details: {message}"
        )
    if code in (10, 200) or status == 403:
        return InstagramError(
            "The access token is missing the permission to publish. It needs "
            "instagram_business_basic and instagram_business_content_publish, on an Instagram "
            f"Business or Creator account. Details: {message}"
        )
    if code in (4, 17, 32, 613) or error.get("error_subcode") == 2207042:
        return InstagramError(
            f"Instagram's publishing limit was reached; try again later. Details: {message}"
        )
    return InstagramError(f"Instagram error: {message}")


def _call(
    method: str,
    url: str,
    params: dict[str, Any] | None = None,
    body: bytes | None = None,
    headers: dict[str, str] | None = None,
    timeout: float = 60,
) -> dict[str, Any]:
    params = {key: value for key, value in (params or {}).items() if value not in (None, "")}
    if method == "GET" and params:
        url = f"{url}?{urllib.parse.urlencode(params)}"
    elif params and body is None:
        body = urllib.parse.urlencode(params).encode("utf-8")
        headers = {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})}
    request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with _urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8", "replace"))
        except (ValueError, OSError):
            payload = None
        raise _friendly_error(exc.code, payload, f"HTTP {exc.code}") from None
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise InstagramUnreachable(f"Could not reach Instagram: {exc}") from None
    try:
        payload = json.loads(raw.decode("utf-8") or "{}")
    except ValueError:
        raise InstagramError("Instagram sent an unreadable response.") from None
    if isinstance(payload, dict) and payload.get("error"):
        raise _friendly_error(200, payload, "unknown error")
    return payload if isinstance(payload, dict) else {}


def account(token: str) -> dict[str, str]:
    """``{"user_id", "username"}`` of the account the token belongs to."""
    data = _call(
        "GET",
        f"{GRAPH_HOST}/{graph_version()}/me",
        {"fields": "user_id,username", "access_token": token},
    )
    user_id = str(data.get("user_id") or data.get("id") or "")
    if not user_id:
        raise InstagramError("Could not read the Instagram account for this access token.")
    return {"user_id": user_id, "username": str(data.get("username") or "")}


def publish_reel(
    video_path,
    caption: str,
    progress_cb: Callable[[int, str], None] | None = None,
    share_to_feed: bool = True,
    poll_seconds: float = 4.0,
    processing_timeout: float = 900.0,
) -> dict[str, str]:
    """Publish ``video_path`` as a Reel; return ``media_id``, ``permalink``, ``username``."""

    def progress(percent: int, detail: str) -> None:
        if progress_cb:
            progress_cb(percent, detail)

    video = Path(video_path)
    if not video.is_file():
        raise InstagramError(f"The clip file is missing: {video.name}")
    caption = check_caption(caption)
    token, user_id = credentials()
    version = graph_version()

    progress(2, "Checking the Instagram account")
    who = account(token)
    if user_id and user_id != who["user_id"]:
        raise InstagramError(
            "INSTAGRAM_USER_ID does not match the account of INSTAGRAM_ACCESS_TOKEN. "
            "Remove INSTAGRAM_USER_ID or correct it."
        )
    user_id = who["user_id"]

    progress(8, "Creating the Reel on Instagram")
    container = _call(
        "POST",
        f"{GRAPH_HOST}/{version}/{user_id}/media",
        {
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": caption,
            "share_to_feed": "true" if share_to_feed else "false",
            "access_token": token,
        },
    )
    container_id = str(container.get("id") or "")
    if not container_id:
        raise InstagramError("Instagram did not create the Reel container.")
    upload_uri = str(container.get("uri") or f"{RUPLOAD_HOST}/{version}/{container_id}")

    size = video.stat().st_size
    progress(15, f"Uploading the video ({size / 1e6:.1f} MB)")
    uploaded = _call(
        "POST",
        upload_uri,
        body=video.read_bytes(),
        headers={
            "Authorization": f"OAuth {token}",
            "offset": "0",
            "file_size": str(size),
            "Content-Type": "application/octet-stream",
        },
        timeout=max(120.0, size / 250_000),  # allow ~250 KB/s
    )
    if uploaded.get("success") is False:
        raise InstagramError(f"The video upload failed: {uploaded.get('message') or uploaded}")

    progress(55, "Instagram is processing the video")
    started = time.monotonic()
    while True:
        status = _call(
            "GET",
            f"{GRAPH_HOST}/{version}/{container_id}",
            {"fields": "status_code,status", "access_token": token},
        )
        code = str(status.get("status_code") or "").upper()
        if code in ("FINISHED", "PUBLISHED"):
            break
        if code in ("ERROR", "EXPIRED"):
            raise InstagramError(
                f"Instagram could not process the video ({code.lower()}): "
                f"{status.get('status') or 'no details'}"
            )
        elapsed = time.monotonic() - started
        if elapsed > processing_timeout:
            raise InstagramError(
                "Instagram is still processing the video after "
                f"{int(processing_timeout // 60)} minutes; try publishing again later."
            )
        progress(min(85, 55 + int(elapsed / processing_timeout * 30)), "Instagram is processing")
        _sleep(poll_seconds)

    progress(90, "Publishing the Reel")
    published = _call(
        "POST",
        f"{GRAPH_HOST}/{version}/{user_id}/media_publish",
        {"creation_id": container_id, "access_token": token},
    )
    media_id = str(published.get("id") or "")
    if not media_id:
        raise InstagramError("Instagram did not confirm the Reel was published.")
    permalink = ""
    try:
        details = _call(
            "GET",
            f"{GRAPH_HOST}/{version}/{media_id}",
            {"fields": "permalink", "access_token": token},
        )
        permalink = str(details.get("permalink") or "")
    except InstagramError:
        pass  # published; the link is a nice-to-have
    progress(100, "Published")
    return {"media_id": media_id, "permalink": permalink, "username": who["username"]}
