"""Decides when to identify the music and where the needle is.

No network or clock access, so it can be tested directly. Times are in seconds.
"""

from dataclasses import dataclass, field

SOUND = -65        # dB level that counts as music: phones hear a room quietly
CLIP = 10          # longest recording to identify
FIRST_CLIP = 8     # shorter for a new song, to show something sooner
STOPPED = 20       # this much quiet means the record has stopped
FLIP_WAIT = 1800   # how long a finished side stays up, for the record to be flipped
QUIET_WAIT = 180   # how long a side stays up when we listen but hear nothing
RECHECK = 90       # longest time between checks while a song is playing
LIFTED = 5         # this much quiet means the needle was lifted
TOLERANCE = 15     # how far a song may start from where the track list says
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
    release: object = field(default=None, repr=False)  # the whole album
    guessed: bool = False    # the order is known, but not where the sides split

    def start_of(self, index):
        return sum(seconds or 0 for _, seconds in self.tracks[:index])

    def length(self):
        return self.start_of(len(self.tracks))

    def at(self, position):
        """(track, seconds into it) at this many seconds into the side."""
        for i in reversed(range(len(self.tracks))):
            if i == 0 or position >= self.start_of(i):
                return i, max(0.0, position - self.start_of(i))


class Listener:
    def __init__(self):
        self.last_sound = None
        self.sound_start = None
        self.next_check = 0.0
        self.misses = 0
        self.failures = 0
        self.match = None
        self.side = None
        self.fresh = True      # may be a different record from the one shown
        self.quiet_from = 0.0  # when the current quiet began, if it is quiet
        self.held = None       # while paused: whether music was playing before
        self.started = 0.0     # when the current song would have begun

    def hold(self, now):
        """The phone's microphone is off for now: this says nothing about the record."""
        if self.held is None:
            self.held = self.hearing(now)

    def release(self, now):
        """The microphone is back."""
        if self.held:
            self.last_sound = self.sound_start = now
            self.next_check = now + FIRST_CLIP
        if self.held is not None:
            self.quiet_from = now
        self.held = None

    def on_record(self, now):
        """Is a side we know still playing, as far as we can tell?"""
        return bool(self.side and self.side.letter and not self.fresh
                    and self.position(now) < self.side.length())

    def fits(self, match, recorded_from):
        """Could this song, which isn't on the record shown, be a new record?

        Phones play sound too. A record can't change mid-song without a quiet
        gap, so anything else that starts there came from somewhere else.
        """
        if not self.on_record(recorded_from + TOLERANCE):
            return True
        began = self.position(recorded_from) - match.offset
        return any(abs(began - self.side.start_of(i)) < TOLERANCE
                   for i in range(1, len(self.side.tracks)))

    def ignore(self, now):
        """Heard something that isn't the record: keep the record and look again."""
        self.misses = self.failures = 0
        self.next_check = now + 20

    def hearing(self, now):
        if self.held is not None:
            return self.held
        return self.last_sound is not None and now - self.last_sound < STOPPED

    def hear(self, level, now):
        """Note how loud it is. Call about once a second."""
        if level <= SOUND:
            return
        if self.last_sound is None or now - self.last_sound > 1.8:
            # Sound after a gap: probably a new song, so check it soon.
            self.sound_start = now
            self.next_check = now + FIRST_CLIP
        if self.last_sound is None or now - self.last_sound > LIFTED:
            self.fresh = True
        self.last_sound = self.quiet_from = now

    def clip_seconds(self, now):
        """How much to record now, or 0 if it isn't time to check."""
        if self.last_sound is None or now - self.last_sound > 1.8 or now < self.next_check:
            return 0
        return min(CLIP, max(FIRST_CLIP, int(now - self.sound_start)))

    def kept(self, now):
        """Should the album we know stay on screen?

        Albums play in order, so it can be followed without hearing it.
        """
        if not (self.side and self.side.letter):
            return False
        over = self.started - self.side.start_of(self.side.playing) + self.side.length()
        if now > over + FLIP_WAIT:
            return False
        listening = self.held is None and self.last_sound is not None
        if listening and now - self.quiet_from > QUIET_WAIT:
            return self.quiet_from > over - 25  # quiet is normal once a side ends
        return True

    def play(self, match, side, elapsed, now):
        """Show this song as playing: the person says so."""
        self.match, self.side = match, side
        self.misses = self.failures = 0
        self.fresh = False
        self.started = now - elapsed
        self.quiet_from = now
        self.next_check = now + 45

    def missed(self, now):
        if self.on_record(now):  # talking, or a video on the phone
            return self.ignore(now)
        self.failures = 0
        self.misses += 1
        self.next_check = now + min(30, 4 * self.misses)
        if self.misses >= MAX_MISSES and not self.kept(now):
            self.match = self.side = None

    def failed(self, now):
        """The recogniser could not be reached: says nothing about the song."""
        self.next_check = now + min(60, 5 * 2 ** self.failures)
        self.failures += 1

    def heard(self, match, side, recorded_from, now):
        """A song was identified in a recording that began at recorded_from."""
        self.match, self.side = match, side
        self.misses = self.failures = 0
        self.fresh = False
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
