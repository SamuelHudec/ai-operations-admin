"""MusicBridge: reply in-thread with the Spotify <-> Apple Music counterpart of a posted track.

Runs as a Slack Socket Mode app (no public URL needed).
Env: SLACK_BOT_TOKEN, SLACK_APP_TOKEN, SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET,
     CHANNEL_ID (default C0AKY4466RZ), MARKET (default CZ).
"""
import logging
import os
import re
import time

import requests
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

log = logging.getLogger("musicbridge")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

CHANNEL_ID = os.environ.get("CHANNEL_ID", "C0AKY4466RZ")
MARKET = os.environ.get("MARKET", "CZ")
SPOTIFY_ID = os.environ["SPOTIFY_CLIENT_ID"]
SPOTIFY_SECRET = os.environ["SPOTIFY_CLIENT_SECRET"]

URL_RE = re.compile(r"https?://(open\.spotify\.com|music\.apple\.com)[^\s<>|]+")
ARTIST_SPLIT_RE = re.compile(r",|&| feat\.? | ft\.? ", re.I)
TIMEOUT = 10

_token = {"value": None, "exp": 0.0}


def spotify_token() -> str:
    if _token["value"] and time.time() < _token["exp"] - 60:
        return _token["value"]
    r = requests.post(
        "https://accounts.spotify.com/api/token",
        data={"grant_type": "client_credentials"},
        auth=(SPOTIFY_ID, SPOTIFY_SECRET),
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    d = r.json()
    _token.update(value=d["access_token"], exp=time.time() + d.get("expires_in", 3600))
    return _token["value"]


def first_artist(name: str) -> str:
    return ARTIST_SPLIT_RE.split(name or "")[0].strip()


def spotify_to_apple(url: str) -> str | None:
    m = re.search(r"track/([A-Za-z0-9]+)", url)
    if not m:
        return None
    r = requests.get(
        f"https://api.spotify.com/v1/tracks/{m.group(1)}",
        params={"market": MARKET},
        headers={"Authorization": f"Bearer {spotify_token()}"},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    t = r.json()
    title, artist = t.get("name"), (t.get("artists") or [{}])[0].get("name")
    if not (title and artist):
        return None
    log.info("Track: %s - %s", title, artist)
    r = requests.get(
        "https://itunes.apple.com/search",
        params={"term": f"{title} {artist}", "media": "music", "entity": "song",
                "limit": 1, "country": MARKET},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    res = r.json().get("results") or []
    return res[0].get("trackViewUrl") if res else None


def apple_to_spotify(url: str) -> str | None:
    m = re.search(r"[?&]i=(\d+)", url) or re.search(r"/song/[^/]+/(\d+)", url)
    if not m:
        return None
    r = requests.get("https://itunes.apple.com/lookup",
                     params={"id": m.group(1), "country": MARKET}, timeout=TIMEOUT)
    r.raise_for_status()
    res = r.json().get("results") or []
    if not res:
        return None
    title, artist = res[0].get("trackName"), first_artist(res[0].get("artistName"))
    if not (title and artist):
        return None
    log.info("Track: %s - %s", title, artist)
    r = requests.get(
        "https://api.spotify.com/v1/search",
        params={"q": f"track:{title} artist:{artist}", "type": "track",
                "limit": 1, "market": MARKET},
        headers={"Authorization": f"Bearer {spotify_token()}"},
        timeout=TIMEOUT,
    )
    r.raise_for_status()
    items = r.json().get("tracks", {}).get("items") or []
    return items[0]["external_urls"]["spotify"] if items else None


app = App(token=os.environ["SLACK_BOT_TOKEN"])


@app.event("message")
def on_message(event, client):
    if event.get("channel") != CHANNEL_ID:
        return
    if event.get("bot_id") or event.get("subtype"):  # bots, edits, joins, etc.
        return
    if event.get("thread_ts") and event["thread_ts"] != event.get("ts"):  # ignore thread replies
        return
    m = URL_RE.search(event.get("text") or "")
    if not m:
        return
    url = m.group(0)
    is_spotify = "spotify.com" in url
    log.info("Found URL: %s", url)
    try:
        converted = spotify_to_apple(url) if is_spotify else apple_to_spotify(url)
    except requests.RequestException as e:
        log.warning("API error: %s", e)
        return
    if not converted:
        log.info("No counterpart found")
        return
    emoji, platform = (":apple:", "Apple Music") if is_spotify else (":green_heart:", "Spotify")
    client.chat_postMessage(
        channel=event["channel"],
        thread_ts=event["ts"],
        text=f"{emoji} Also available on {platform}:\n{converted}",
        unfurl_links=False,
    )
    log.info("Posted %s", converted)


if __name__ == "__main__":
    SocketModeHandler(app, os.environ["SLACK_APP_TOKEN"]).start()
