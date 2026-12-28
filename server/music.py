"""Looks songs up: Shazam for the name, MusicBrainz for the vinyl track list,
iTunes for a song's length when there is no track list."""

import asyncio
import io
import logging
import os
import re
import time
import unicodedata
import wave
from urllib.parse import urlsplit

import aiohttp
from shazamio import Shazam

from listener import Match, Side

log = logging.getLogger("music")
RATE = 16000
AGENT = {"User-Agent": "NowPlayingScreen/1.0"}
# Words that stores add to names, which the record itself doesn't have.
EXTRAS = r"(remaster|deluxe|edition|version|anniversary|expanded|bonus|mono|stereo|feat\.?|ft\.?|with )"


def clean(name):
    """Drop store additions: "Led Zeppelin IV (Remastered)" -> "Led Zeppelin IV"."""
    short = re.sub(rf"\s*[(\[][^)\]]*{EXTRAS}[^)\]]*[)\]]", "", name, flags=re.I)
    short = re.sub(rf"\s+-\s+[^-]*{EXTRAS}[^-]*$", "", short, flags=re.I)
    return short.strip() or name


def simple(name):
    """Comparable form of a name: no accents, punctuation or additions."""
    text = unicodedata.normalize("NFKD", clean(name)).casefold().replace("&", "and")
    text = "".join(c for c in text if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", "", text) or text.strip()


def to_wav(pcm):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return out.getvalue()


def parse_match(answer):
    song, matches = answer.get("track"), answer.get("matches")
    if not song or not song.get("title") or not matches:
        return None
    details = {
        item.get("title"): item.get("text") or ""
        for section in song.get("sections", [])
        for item in section.get("metadata") or []
    }
    images = song.get("images") or {}
    return Match(
        title=clean(song["title"]),
        artist=song.get("subtitle") or "",
        offset=float(matches[0].get("offset") or 0),
        album=clean(details.get("Album", "")),
        year=details.get("Released", "")[-4:],
        label=details.get("Label", ""),
        genre=(song.get("genres") or {}).get("primary") or "",
        cover=images.get("coverarthq") or images.get("coverart") or "",
        photo=images.get("background") or "",
        isrc=song.get("isrc") or "",
        album_id=str(song.get("albumadamid") or ""),
    )


def sides_of(release):
    """Split a MusicBrainz release into {letter: [(title, seconds)]}."""
    sides = {}
    for medium in release.get("media", []):
        if "vinyl" not in (medium.get("format") or "").lower():
            continue
        for track in medium.get("tracks", []):
            found = re.fullmatch(r"([A-Z]{1,2})[\s.-]?\d*", (track.get("number") or "").upper())
            if not found:
                return {}
            ms = track.get("length") or (track.get("recording") or {}).get("length")
            sides.setdefault(found[1], []).append((track["title"], ms / 1000 if ms else None))
    known = [s for tracks in sides.values() for _, s in tracks if s]
    if not known:
        return {}
    average = sum(known) / len(known)  # stands in for the odd missing length
    return {k: [(t, s or average) for t, s in v] for k, v in sides.items()}


def find_side(release, title):
    for letter, tracks in sides_of(release).items():
        for i, (name, _) in enumerate(tracks):
            if simple(name) == simple(title):
                labels = [(x.get("label") or {}).get("name") for x in release.get("label-info", [])]
                return Side(tracks, letter, i, next(filter(None, labels), ""), release)
    return None


class Music:
    def __init__(self):
        self.shazam = Shazam()
        self.http = aiohttp.ClientSession(
            headers=AGENT, trust_env=True, timeout=aiohttp.ClientTimeout(total=15))
        self.turn = asyncio.Lock()   # MusicBrainz allows one request a second
        self.last_ask = 0.0
        self.releases = {}           # (artist, album) -> releases already fetched

    async def close(self):
        await self.shazam.close()
        await self.http.close()

    async def recognise(self, pcm):
        # Only a fingerprint of the sound is sent to Shazam, not the recording.
        answer = await asyncio.wait_for(
            self.shazam.recognize(to_wav(pcm), proxy=os.environ.get("HTTPS_PROXY")), 12)
        return parse_match(answer)

    async def musicbrainz(self, path, **params):
        for attempt in range(6):
            async with self.turn:
                await asyncio.sleep(max(0, self.last_ask + 1.1 - time.monotonic()))
                try:
                    async with self.http.get(
                        f"https://musicbrainz.org/ws/2/{path}", params={**params, "fmt": "json"}
                    ) as r:
                        found = await r.json(content_type=None)
                        if r.status == 200 and "error" not in found:
                            return found
                except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
                    pass
                finally:
                    self.last_ask = time.monotonic()
            await asyncio.sleep(1 + attempt)  # it is often briefly too busy
        raise ConnectionError("MusicBrainz is not answering")

    async def vinyl_side(self, match):
        """The side of a vinyl release that holds this song, or None."""
        if not match.album:
            return None
        key = (simple(match.artist), simple(match.album))
        if key not in self.releases:
            quoted = [re.sub(r'(["\\])', r"\\\1", v) for v in (match.album, match.artist)]
            found = await self.musicbrainz(
                "release", limit=25,
                query=f'release:"{quoted[0]}" AND artist:"{quoted[1]}" AND format:*Vinyl')
            wanted = [r for r in found.get("releases", []) if simple(r["title"]) == key[1]]
            # Prefer an official first pressing.
            wanted.sort(key=lambda r: (r.get("status") != "Official", r.get("date") or "9999"))
            if len(self.releases) > 200:
                self.releases.clear()
            self.releases[key] = [r["id"] for r in wanted[:3]]
        tried = self.releases[key]
        for i, release in enumerate(tried):
            if isinstance(release, str):
                release = tried[i] = await self.musicbrainz(
                    f"release/{release}", inc="recordings+labels")
            if side := find_side(release, match.title):
                return side
        return None

    async def song_alone(self, match):
        """A one-song "side", for when the real side isn't known."""
        seconds = None
        if match.album_id:
            try:
                async with self.http.get(
                    "https://itunes.apple.com/lookup",
                    params={"id": match.album_id, "entity": "song", "limit": 200},
                ) as r:
                    for song in (await r.json(content_type=None)).get("results", []):
                        if simple(song.get("trackName") or "") == simple(match.title):
                            seconds = song["trackTimeMillis"] / 1000
                            break
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, KeyError) as e:
                log.warning("No song length: %s", type(e).__name__)
        return Side([(match.title, seconds)])

    async def picture(self, url, limit=3_000_000):
        """Fetch a cover or photo from Apple, which hosts Shazam's pictures."""
        parts = urlsplit(url)
        if parts.scheme != "https" or not (parts.hostname or "").endswith(".mzstatic.com"):
            return None
        try:
            async with self.http.get(url, allow_redirects=False) as r:
                if r.status != 200 or r.content_type not in ("image/jpeg", "image/png", "image/webp"):
                    return None
                body = b""
                async for part in r.content.iter_chunked(65536):
                    body += part
                    if len(body) > limit:
                        return None
                return r.content_type, body
        except (aiohttp.ClientError, asyncio.TimeoutError):
            return None
