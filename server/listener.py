"""Decides when to identify the music and where the needle is.

No network or clock access, so it can be tested directly. Times are in seconds.
"""

from dataclasses import dataclass, field

SOUND = -65        # dB level that counts as music: phones hear a room quietly
CLIP = 10          # longest recording to identify
FIRST_CLIP = 8     # shorter for a new song, to show something sooner
STOPPED = 20       # this much quiet means the record has stopped
RECHECK = 90       # longest time between checks while a song is playing
MAX_MISSES = 4     # failed checks in a row before a song is taken off the screen


@dataclass(frozen=True)
class Match:
    title: str
    artist: str
    offset: float            # where in the song the recording began
    album: str = ""
    year: str = ""
    label: str = ""
    genre: str = ""
    cover: str = ""
    photo: str = ""
    isrc: str = ""
    album_id: str = ""


@dataclass
class Side:
    """Tracks the needle passes over in one go. letter is "" when unknown."""
    tracks: list             # of (title, seconds or None)
    letter: str = ""
    playing: int = 0
    label: str = ""
    release: object = field(default=None, repr=False)

    def start_of(self, index):
        return sum(seconds or 0 for _, seconds in self.tracks[:index])

    def length(self):
        return self.start_of(len(self.tracks))


class Listener:
    def __init__(self):
        self.last_sound = None
        self.sound_start = None
        self.next_check = 0.0
        self.misses = 0
        self.failures = 0
        self.match = None
        self.side = None
        self.started = 0.0     # when the current song would have begun

    def hearing(self, now):
        return self.last_sound is not None and now - self.last_sound < STOPPED

    def hear(self, level, now):
        """Note how loud it is. Call about once a second."""
        if level <= SOUND:
            return
        if self.last_sound is None or now - self.last_sound > 1.8:
            # Sound after a gap: probably a new song, so check it soon.
            if not self.hearing(now):
                self.forget()
            self.sound_start = now
            self.next_check = now + FIRST_CLIP
        self.last_sound = now

    def clip_seconds(self, now):
        """How much to record now, or 0 if it isn't time to check."""
        if self.last_sound is None or now - self.last_sound > 1.8 or now < self.next_check:
            return 0
        return min(CLIP, max(FIRST_CLIP, int(now - self.sound_start)))

    def forget(self):
        self.match = self.side = None
        self.misses = 0

    def missed(self, now):
        self.failures = 0
        self.misses += 1
        self.next_check = now + min(30, 4 * self.misses)
        if self.misses >= MAX_MISSES:
            self.match = self.side = None

    def failed(self, now):
        """The recogniser could not be reached: says nothing about the song."""
        self.next_check = now + min(60, 5 * 2 ** self.failures)
        self.failures += 1

    def heard(self, match, side, recorded_from, now):
        """A song was identified in a recording that began at recorded_from."""
        self.match, self.side = match, side
        self.misses = self.failures = 0
        self.started = recorded_from - match.offset
        self.plan(now)

    def plan(self, now):
        """Check again just after this song should end, or sooner."""
        wait = 40
        if self.side and (length := self.side.tracks[self.side.playing][1]):
            left = self.started + length - now
            wait = min(RECHECK, left + FIRST_CLIP + 2) if left > 0 else 15
        self.next_check = now + max(15, wait)

    def position(self, now):
        """Seconds from the start of the side to the needle."""
        return max(0.0, self.side.start_of(self.side.playing) + now - self.started)

    def side_finished(self, now):
        """Did the music stop close to the end of a known side?"""
        if not (self.side and self.side.letter and self.last_sound is not None):
            return False
        return self.position(self.last_sound) > self.side.length() - 25
