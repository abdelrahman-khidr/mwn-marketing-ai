"""The outside services the app can use, and a free test for each (2.9.53).

The Setup tab shows one card per service. ``test`` only asks a service to list
something or name the account, so it costs nothing and creates nothing. The
answers of the services are never shown as sent: some repeat part of the key.
"""

from __future__ import annotations

import hashlib
import http.client
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from datetime import datetime, timedelta

from . import instagram, jobs, keys
from .settings import load_settings, save_settings

USER_AGENT = "Mozilla/5.0 (compatible; key-check/1.0)"
TIMEOUT = 25
INSTAGRAM_DAYS = 60  # how long Instagram's long-lived tokens last
RENEW_DAYS = 10  # say so this many days before


@dataclass(frozen=True)
class Field:
    name: str  # the key's name in keys.NAMES
    label: str


@dataclass(frozen=True)
class Service:
    id: str
    title: str
    used_for: str
    without: str
    cost: str
    fields: tuple[Field, ...]
    steps: str
    link: str
    link_label: str
    guide: str = ""  # a file in the app folder with longer instructions

    @property
    def names(self) -> tuple[str, ...]:
        return tuple(field.name for field in self.fields)


SERVICES = (
    Service(
        "openai",
        "ChatGPT",
        "Chooses clips and writes post text and cover titles.",
        "Without it: the free AI on this PC chooses clips, and you write the text yourself.",
        "Paid per use, billed by OpenAI. Talk transcripts are sent to it.",
        (Field("OPENAI_API_KEY", "API key"),),
        "1.  Open OpenAI's key page and sign in.\n"
        "2.  Press Create new secret key and copy it. It is shown only once.\n"
        "3.  Paste it here. The OpenAI account needs credit before ChatGPT will answer.",
        "https://platform.openai.com/api-keys",
        "Open OpenAI's key page",
    ),
    Service(
        "instagram",
        "Instagram",
        "Lets the Publish button post a clip as a Reel.",
        "Without it: save the clip and post it from your phone.",
        f"Free. The access token lasts {INSTAGRAM_DAYS} days, then needs a new one.",
        (Field("INSTAGRAM_ACCESS_TOKEN", "Access token"),),
        "This one takes about 10 minutes the first time. It needs an Instagram Business or "
        "Creator account and a free Meta developer account. Open the guide for every step, "
        "then paste the access token here.",
        "https://developers.facebook.com/apps",
        "Open Meta's page",
        instagram.SETUP_GUIDE,
    ),
)


def service(service_id: str) -> Service:
    return next(item for item in SERVICES if item.id == service_id)


@dataclass(frozen=True)
class Result:
    state: str  # "ok", "warn" (kept, but read the text) or "bad" (refused)
    text: str


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Never pass a request that carries a key on to another address."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _get(url: str, key: str) -> tuple[int, dict]:
    """(HTTP status, answer). OSError when the service can't be reached."""
    request = urllib.request.Request(
        url, headers={"Authorization": "Bearer " + key, "User-Agent": USER_AGENT}
    )
    try:
        with urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT) as response:
            status, body = response.status, response.read(3_000_000)
    except urllib.error.HTTPError as exc:
        exc.close()
        return exc.code, {}
    except http.client.HTTPException as exc:
        raise OSError("unreadable answer") from exc
    try:
        payload = json.loads(body.decode("utf-8"))
    except ValueError:
        payload = {}
    return status, payload if isinstance(payload, dict) else {}


def _unclear(title: str, status: int) -> Result:
    if status == 429:
        return Result("warn", f"{title} is busy right now. Test again in a minute.")
    return Result("warn", f"{title} could not check the key (HTTP {status}). Test again later.")


def _test_openai(values: dict[str, str]) -> Result:
    status, payload = _get("https://api.openai.com/v1/models", values["OPENAI_API_KEY"])
    if status == 401:
        return Result("bad", "OpenAI does not accept this key. Create a new one and paste it.")
    if status == 403:
        return Result(
            "warn", "OpenAI knows this key but limits it, so the app can't check it any further."
        )
    if status != 200:
        return _unclear("OpenAI", status)
    listed = payload.get("data")
    names = {item.get("id") for item in listed if isinstance(item, dict)} if listed else set()
    needed = dict.fromkeys(filter(None, (jobs.model(item.id) for item in jobs.JOBS)))
    missing = [name for name in needed if name not in names]
    if names and missing:
        return Result(
            "warn",
            "The key works, but this OpenAI account doesn't list "
            f"{', '.join(missing)}, which the app uses.",
        )
    return Result("ok", "The key works. OpenAI's page shows how much credit is left.")


def _test_instagram(values: dict[str, str]) -> Result:
    try:
        who = instagram.account(values["INSTAGRAM_ACCESS_TOKEN"])
    except instagram.InstagramUnreachable as exc:
        raise OSError("not reached") from exc
    except instagram.InstagramError as exc:
        if "rejected the access token" not in str(exc):
            return Result("warn", "Instagram could not check the token now. Test again later.")
        return Result(
            "bad", "Instagram does not accept this token. It may have expired: create a new one."
        )
    name = f"@{who['username']}" if who["username"] else "your account"
    return Result("ok", f"Connected to {name}.")


_TESTS = {
    "openai": _test_openai,
    "instagram": _test_instagram,
}


def test(service_id: str, values: dict[str, str] | None = None) -> Result:
    """Try the keys in use, or ``values`` before they are saved. Free."""
    item = service(service_id)
    values = values or {name: keys.value(name) for name in item.names}
    if not all(values.get(name) for name in item.names):
        return Result("bad", "The key is missing.")
    try:
        return _TESTS[service_id](values)
    except OSError:
        return Result("warn", f"Could not reach {item.title}. Check the internet connection.")


def _mark(values: dict[str, str]) -> str:
    """Tells whether the keys changed since the last test, without storing them."""
    joined = "\n".join(f"{name}={values[name]}" for name in sorted(values))
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:12]


def _checks() -> dict:
    saved = load_settings().get("connection_checks")
    return dict(saved) if isinstance(saved, dict) else {}


def remember(service_id: str, result: Result) -> None:
    """Keep the last test's outcome for the card, for the keys in use now."""
    values = {name: keys.value(name) for name in service(service_id).names}
    checks = _checks()
    checks[service_id] = {
        "state": result.state,
        "text": result.text,
        "when": datetime.now().strftime("%Y-%m-%d"),
        "mark": _mark(values),
    }
    save_settings(connection_checks=checks)


def forget(service_id: str) -> None:
    checks = _checks()
    if checks.pop(service_id, None) is not None:
        save_settings(connection_checks=checks)


def _day(date: datetime) -> str:
    return f"{date.day} {date:%b %Y}"


def _expiry(service_id: str) -> tuple[int, str] | None:
    """(days left, date) for an Instagram token saved in the app."""
    if service_id != "instagram":
        return None
    saved = keys.saved_at("INSTAGRAM_ACCESS_TOKEN")
    if not saved:
        return None
    end = saved + timedelta(days=INSTAGRAM_DAYS)
    return (end - datetime.now().astimezone()).days, _day(end)


@dataclass(frozen=True)
class Status:
    state: str  # "ok", "warn", "bad", "new" (not tested) or "off" (not set up)
    label: str
    detail: str


def status(service_id: str) -> Status:
    """What the card says now. Nothing is sent."""
    item = service(service_id)
    values = {name: keys.value(name) for name in item.names}
    missing = [field.label for field in item.fields if not values[field.name]]
    if len(missing) == len(item.fields):
        return Status("off", "Not set up", "")
    if missing:
        return Status("warn", "Not finished", f"Still needed: {', '.join(missing)}.")
    check = _checks().get(service_id)
    if not isinstance(check, dict) or check.get("mark") != _mark(values):
        return Status("new", "Not tested yet", "A key is set. Press Test to check it (free).")
    try:
        when = _day(datetime.strptime(str(check.get("when")), "%Y-%m-%d"))
    except ValueError:
        when = "earlier"
    text = f"{check.get('text', '')} Tested {when}."
    state = check.get("state")
    if state == "bad":
        return Status("bad", "Problem", text)
    expiry = _expiry(service_id)
    if expiry:
        days, date = expiry
        if days <= RENEW_DAYS:
            ended = days < 0
            return Status(
                "bad" if ended else "warn",
                "Expired" if ended else "Renew soon",
                f"The token {'ended' if ended else 'ends'} around {date}. "
                "Create a new one and press Change key.",
            )
        text += f" Renew it before {date}."
    if state == "ok":
        return Status("ok", "Connected", text)
    return Status("warn", "Check this", text)
