"""Looks songs up: Shazam for the name, MusicBrainz for the vinyl track list,
iTunes for a song's length when there is no track list."""

import asyncio
import io
import logging
import math
import os
import re
import time
import unicodedata
import wave
from urllib.parse import urlsplit

import aiohttp
from shazamio import Shazam

from listener import Match, Side

APPLE = "https://itunes.apple.com/"
LONGEST_SIDE = 26 * 60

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


def in_order(tracks):
    """Make a release out of (title, seconds) in album order.

    Shops don't say where the sides split, so share the music out evenly.
    """
    known = [s for _, s in tracks if s]
    if not known:
        return None
    average = sum(known) / len(known)
    tracks = [(t, s or average) for t, s in tracks]
    total = sum(s for _, s in tracks)
    sides = max(2, 2 * math.ceil(total / 2 / LONGEST_SIDE))
    media, at = [{"format": "Vinyl", "tracks": []}], 0.0
    counts = {}
    for title, seconds in tracks:
        letter = chr(65 + min(sides - 1, 25, int((at + seconds / 2) / total * sides)))
        counts[letter] = counts.get(letter, 0) + 1
        media[0]["tracks"].append(
            {"number": f"{letter}{counts[letter]}", "title": title, "length": seconds * 1000})
        at += seconds
    return {"media": media, "guessed": True}


def album_side(release, letter=None, track=0):
    """One side of a release; the first if not said."""
    sides = sides_of(release)
    if not sides:
        return None
    letter = letter if letter in sides else next(iter(sides))
    if not 0 <= track < len(sides[letter]):
        return None
    labels = [(x.get("label") or {}).get("name") for x in release.get("label-info", [])]
    return Side(sides[letter], letter, track, next(filter(None, labels), ""), release,
                bool(release.get("guessed")))


def neighbour(side, by, position):
    """The song before or after the one at this position, across sides."""
    order = [(k, i) for k, v in sides_of(side.release).items() for i in range(len(v))]
    index, elapsed = side.at(position)
    here = order.index((side.letter, index))
    if by < 0 and elapsed > 5:
        by += 1  # like any player: back to the start of this song first
    return order[max(0, min(len(order) - 1, here + by))]


def find_side(release, title):
    for letter, tracks in sides_of(release).items():
        for i, (name, _) in enumerate(tracks):
            if simple(name) == simple(title):
                return album_side(release, letter, i)
    return None


class Music:
    def __init__(self):
        self.shazam = Shazam()
        self.http = aiohttp.ClientSession(
            headers=AGENT, trust_env=True, timeout=aiohttp.ClientTimeout(total=15))
        self.turn = asyncio.Lock()   # MusicBrainz allows one request a second
        self.last_ask = 0.0
        self.releases = {}           # albums looked up -> releases already fetched
        self.answers = {}            # what Apple said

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

    async def find_releases(self, album, artist, vinyl=True):
        quoted = [re.sub(r'(["\\])', r"\\\1", v) for v in (album, artist)]
        found = await self.musicbrainz(
            "release", limit=25,
            query=f'release:"{quoted[0]}" AND artist:"{quoted[1]}"'
                  + (" AND format:*Vinyl" if vinyl else ""))
        return [r for r in found.get("releases", []) if simple(r["title"]) == simple(album)]

    async def vinyl_release(self, match, title, count):
        """A vinyl release of this album that has this song, or None.

        count is how many songs the album should have, or 0 if not known.
        """
        if not match.album:
            return None
        key = (simple(match.artist), simple(match.album), count)
        if key not in self.releases:
            wanted = await self.find_releases(match.album, match.artist)
            # Prefer the same number of songs, then an official first pressing.
            wanted.sort(key=lambda r: (
                abs(sum(m.get("track-count", 0) for m in r.get("media", [])) - count) if count else 0,
                r.get("status") != "Official", r.get("date") or "9999"))
            if len(self.releases) > 200:
                self.releases.clear()
            self.releases[key] = [r["id"] for r in wanted[:3]]
        tried = self.releases[key]
        for i, release in enumerate(tried):
            if isinstance(release, str):
                release = tried[i] = await self.musicbrainz(
                    f"release/{release}", inc="recordings+labels")
            if find_side(release, title):
                return release
        return None

    async def any_release(self, match, title):
        """The album's order from a CD or download, when Apple doesn't have it."""
        if not match.album:
            return None
        wanted = await self.find_releases(match.album, match.artist, vinyl=False)
        wanted.sort(key=lambda r: (r.get("status") != "Official", r.get("date") or "9999"))
        for found in wanted[:2]:
            release = await self.musicbrainz(f"release/{found['id']}", inc="recordings")
            order = in_order([
                (t["title"], (t.get("length") or 0) / 1000 or None)
                for m in release.get("media", []) for t in m.get("tracks", [])])
            if order and find_side(order, title):
                return order
        return None

    async def apple(self, path, **params):
        """Ask Apple's catalogue. It turns some requests away, so try again."""
        key = (path, *sorted(params.items()))
        if key in self.answers:
            return self.answers[key]
        for attempt in range(4):
            if attempt:
                await asyncio.sleep(attempt * 0.7)
            try:
                async with self.http.get(APPLE + path, params=params) as r:
                    if r.status == 200:
                        found = (await r.json(content_type=None)).get("results", [])
                        if len(self.answers) > 200:
                            self.answers.clear()
                        self.answers[key] = found
                        return found
            except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, AttributeError):
                pass
        raise ConnectionError("Apple's catalogue is not answering")

    async def album(self, album_id):
        """An album from Apple: (details as a Match, release)."""
        found = await self.apple("lookup", id=album_id, entity="song", limit=200)
        about = next((r for r in found if r.get("wrapperType") == "collection"), None)
        songs = sorted((r for r in found if r.get("kind") == "song"),
                       key=lambda r: (r.get("discNumber") or 1, r.get("trackNumber") or 0))
        if not about or not songs:
            return None
        cover = about.get("artworkUrl100") or ""
        release = in_order(
            [(r["trackName"], (r.get("trackTimeMillis") or 0) / 1000 or None) for r in songs])
        return release and (Match(
            title=clean(songs[0]["trackName"]), artist=about.get("artistName") or "", offset=0.0,
            album=clean(about.get("collectionName") or ""),
            year=(about.get("releaseDate") or "")[:4],
            genre=about.get("primaryGenreName") or "", cover=cover, album_id=str(album_id),
        ), release)

    async def search(self, text):
        """Albums matching an artist, album or song name."""
        answers = await asyncio.gather(
            self.apple("search", term=text, media="music", entity="album", limit=15),
            self.apple("search", term=text, media="music", entity="song", limit=15),
            return_exceptions=True)
        if all(isinstance(a, Exception) for a in answers):
            raise answers[0]
        albums, songs = ([] if isinstance(a, Exception) else a for a in answers)
        # Albums with a song of that name, then albums of that name; or the other
        # way round when an album is what was typed.
        words = simple(text)
        named = [a for a in albums if simple(a.get("collectionName") or "") in words]
        out = {}
        for r in named + songs + albums:
            title = r.get("collectionName") or ""
            if not r.get("collectionId") or (r.get("trackCount") or 0) < 4:
                continue  # a single
            out.setdefault(r["collectionId"], {
                "id": str(r["collectionId"]), "title": title,
                "artist": r.get("collectionArtistName") or r.get("artistName") or "",
                "year": (r.get("releaseDate") or "")[:4], "songs": r.get("trackCount"),
                "cover": r.get("artworkUrl100") or "",
            })
        # Records are usually the standard album, so list special editions after.
        special = re.compile(r"deluxe|expanded|box set|\blive\b", re.I)
        return sorted(out.values(), key=lambda a: bool(special.search(a["title"])))[:12]

    async def artist_photo(self, match):
        """Shazam's photo of the artist, if it can be found."""
        try:
            found = await asyncio.wait_for(self.shazam.search_tracks_via_itunes(
                f"{match.artist} {match.title}", limit=1,
                proxy=os.environ.get("HTTPS_PROXY")), 15)
            return (found[0].get("images") or {}).get("background") or "" if found else ""
        except Exception as e:
            log.info("No artist photo: %s", type(e).__name__)
            return ""

    async def album_order(self, match):
        """The side holding this song, using Apple's order; or the song alone."""
        if match.album_id:
            try:
                found = await self.album(match.album_id)
                if found and (side := find_side(found[1], match.title)):
                    return side
            except ConnectionError as e:
                log.warning("No album order: %s", e)
        return Side([(match.title, None)])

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
