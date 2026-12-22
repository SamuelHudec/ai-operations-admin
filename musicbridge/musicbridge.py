"""MusicBridge: reply in-thread with the Spotify <-> Apple Music counterpart of a posted track.

Runs as a Slack Socket Mode app (no public URL needed).
Env: SLACK_BOT_TOKEN, SLACK_APP_TOKEN, SPOTIFY_CLIENT_ID, SPOTIFY_CLIENT_SECRET,
     CHANNEL_ID (required), MARKET (ISO country code, default US).
"""
import logging
import os
import re
import time
import unicodedata
from difflib import SequenceMatcher

import requests
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

log = logging.getLogger("musicbridge")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

CHANNEL_ID = os.environ["CHANNEL_ID"]
MARKET = os.environ.get("MARKET", "US")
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


# Suffix words that mean a different recording. "Remaster" is deliberately not one.
VERSION_RE = re.compile(
    r"\b(live|acoustic|remix|rmx|mix|edit|instrumental|karaoke|cover|demo|a ?cappella|"
    r"orchestral|unplugged|sped up|slowed|reprise|session)\b")
SUFFIX_RE = re.compile(r"\([^)]*\)|\[[^\]]*\]|\s[-\u2013]\s.*$")
ARTIST_SEP_RE = re.compile(r"\s*(?:,|&|\+|\b(?:and|feat|ft|with)\b\.?)\s*", re.I)


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").casefold()
    s = "".join(c for c in s if not unicodedata.combining(c))
    return " ".join(re.sub(r"[^\w\s]", "", s).split())


def similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, norm(a), norm(b)).ratio()


def split_title(title: str) -> tuple[str, set[str]]:
    """Return the bare title and the version words found in its suffixes."""
    versions = set(VERSION_RE.findall(norm(" ".join(SUFFIX_RE.findall(title)))))
    return SUFFIX_RE.sub(" ", title).strip() or title, versions


def artist_matches(wanted: str, credited: str) -> bool:
    """True if wanted is one of the credited artists ("Queen" in "Queen & David Bowie")."""
    w, c = ("|" + "|".join(norm(p) for p in ARTIST_SEP_RE.split(x or "") if norm(p)) + "|"
            for x in (wanted, credited))
    return len(w) > 2 and w in c


def best_apple_match(track: dict, candidates: list[dict]) -> dict | None:
    """Pick the same recording, or None if every candidate is another song or version."""
    title, versions = split_title(track["name"])
    artists = [a["name"] for a in track["artists"]]
    album = split_title(track.get("album", {}).get("name") or "")[0]
    best, best_score = None, 0.0
    for c in candidates:
        c_title, c_versions = split_title(c.get("trackName") or "")
        title_sim = similarity(title, c_title)
        if title_sim < 0.8 or c_versions != versions or not c.get("trackViewUrl"):
            continue
        if not any(artist_matches(a, c.get("artistName")) for a in artists):
            continue
        diff = abs(track.get("duration_ms", 0) - c.get("trackTimeMillis", 0)) / 1000
        score = (2 * title_sim + 2 * max(0.0, 1 - diff / 15)
                 + similarity(album, split_title(c.get("collectionName") or "")[0]))
        if score > best_score:
            best, best_score = c, score
    return best


def itunes(path: str, **params) -> list[dict]:
    r = requests.get(f"https://itunes.apple.com/{path}",
                     params={**params, "country": MARKET}, timeout=TIMEOUT)
    r.raise_for_status()
    return r.json().get("results") or []


def apple_album_tracks(artist: str, album: str) -> list[dict]:
    """Tracks of the artist's albums named like `album`.

    Song search often omits the original recording, so go through the discography.
    """
    found = itunes("search", term=artist, media="music", entity="musicArtist", limit=5)
    artist_id = next((a["artistId"] for a in found
                      if norm(a.get("artistName")) == norm(artist)), None)
    if not artist_id or not album:
        return []
    wanted = split_title(album)[0]
    ranked = sorted(
        ((similarity(wanted, split_title(a["collectionName"])[0]), a["collectionId"])
         for a in itunes("lookup", id=artist_id, entity="album", limit=200)
         if a.get("collectionName")), reverse=True)
    ids = [str(i) for sim, i in ranked[:3] if sim >= 0.8]
    return itunes("lookup", id=",".join(ids), entity="song", limit=200) if ids else []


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
    candidates = itunes("search", term=f"{split_title(title)[0]} {artist}",
                        media="music", entity="song", limit=200)
    try:
        candidates += apple_album_tracks(artist, t.get("album", {}).get("name") or "")
    except requests.RequestException as e:
        log.warning("Album lookup failed, using search results only: %s", e)
    match = best_apple_match(t, candidates)
    if not match:
        return None
    log.info("Matched: %s - %s (%s)", match["trackName"], match["artistName"],
             match.get("collectionName"))
    return match["trackViewUrl"]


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
