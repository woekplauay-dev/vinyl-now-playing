import unittest

from listener import FIRST_CLIP, FLIP_WAIT, MAX_MISSES, QUIET_WAIT, Listener, Match, Side
from music import album_side, clean, find_side, in_order, neighbour, parse_match, sides_of, simple


def track(number, title, ms=200_000):
    return {"number": number, "title": title, "length": ms}


RUMOURS = {
    "label-info": [{"label": {"name": "Warner"}}],
    "media": [{"format": '12" Vinyl', "tracks": [
        track("A1", "Second Hand News", 173_000), track("A2", "Dreams", 257_000),
        track("B1", "The Chain", 271_000), track("B2", "I Don’t Want to Know", None)]}],
}


class NamesTest(unittest.TestCase):
    def test_store_additions_are_dropped(self):
        for given, wanted in {
            "Led Zeppelin IV (Remastered)": "Led Zeppelin IV",
            "Dreams - 2004 Remaster": "Dreams",
            "Rumours (Super Deluxe Edition)": "Rumours",
            "Time (Clock of the Heart)": "Time (Clock of the Heart)",
            "Ob-La-Di, Ob-La-Da": "Ob-La-Di, Ob-La-Da",
            "(Remastered)": "(Remastered)",
        }.items():
            self.assertEqual(clean(given), wanted)

    def test_same_song_written_differently(self):
        self.assertEqual(simple("I Don't Want to Know"), simple("I Don’t want to know (Remastered)"))
        self.assertEqual(simple("Rock & Roll"), simple("Rock and Roll"))
        self.assertEqual(simple("[Led Zeppelin IV]"), simple("Led Zeppelin IV"))
        self.assertNotEqual(simple("夜"), simple("朝"))
        self.assertTrue(simple("???"))


class ReleaseTest(unittest.TestCase):
    def test_finds_the_side(self):
        side = find_side(RUMOURS, "I Don't Want To Know (Remastered)")
        self.assertEqual((side.letter, side.playing, side.label), ("B", 1, "Warner"))
        self.assertAlmostEqual(side.tracks[1][1], 701 / 3)  # the average
        self.assertIsNone(find_side(RUMOURS, "Silver Springs"))

    def test_unusable_releases(self):
        self.assertEqual(sides_of({"media": [{"format": "CD", "tracks": [track("1", "x")]}]}), {})
        self.assertEqual(sides_of({"media": [{"format": "Vinyl", "tracks": [track("1", "x")]}]}), {})
        self.assertEqual(sides_of({"media": [{"format": "Vinyl", "tracks": [track("A1", "x", None)]}]}), {})

    def test_album_order_without_sides(self):
        self.assertIsNone(in_order([("x", None)]))
        ten = in_order([(str(i), 240.0) for i in range(10)])
        self.assertEqual([len(t) for t in sides_of(ten).values()], [5, 5])
        double = in_order([(str(i), 240.0) for i in range(20)])
        self.assertEqual(list(sides_of(double)), ["A", "B", "C", "D"])
        side = find_side(ten, "7")
        self.assertEqual((side.letter, side.playing, side.guessed), ("B", 2, True))

    def test_skipping(self):
        side = album_side(RUMOURS)
        self.assertEqual(neighbour(side, 1, 3), ("A", 1))
        self.assertEqual(neighbour(side, -1, 3), ("A", 0))
        self.assertEqual(neighbour(side, 1, 200), ("B", 0))
        self.assertEqual(neighbour(side, -1, 200), ("A", 1))   # restarts the song
        self.assertEqual(neighbour(album_side(RUMOURS, "B"), -1, 3), ("A", 1))
        self.assertEqual(neighbour(album_side(RUMOURS, "B", 1), 1, 300), ("B", 1))

    def test_answers_from_shazam(self):
        self.assertIsNone(parse_match({"matches": []}))
        found = parse_match({"matches": [{"offset": 49.7}], "track": {
            "title": "Dreams (Remastered)", "subtitle": "Fleetwood Mac",
            "sections": [{"metadata": [{"title": "Released", "text": "1977"}]}, {}]}})
        self.assertEqual((found.title, found.offset, found.year), ("Dreams", 49.7, "1977"))


class ListenerTest(unittest.TestCase):
    def setUp(self):
        self.ear = Listener()

    def play(self, start, end, level=-40):
        for t in range(start, end):
            self.ear.hear(level, t)

    def side(self, playing=0):
        return Side([("One", 100.0), ("Two", 200.0)], "A", playing)

    def test_waits_for_enough_sound(self):
        self.play(100, 105)
        self.assertEqual(self.ear.clip_seconds(104), 0)
        self.play(105, 100 + FIRST_CLIP + 1)
        self.assertEqual(self.ear.clip_seconds(100 + FIRST_CLIP), FIRST_CLIP)

    def test_silence_is_never_checked(self):
        self.play(100, 200, level=-90)
        self.assertEqual(self.ear.clip_seconds(200), 0)
        self.assertFalse(self.ear.hearing(200))

    def test_needle_moves_with_the_song(self):
        self.play(0, 20)
        self.ear.heard(Match("Two", "X", 30.0), self.side(1), 10, 20)
        self.assertEqual(self.ear.position(20), 100 + 30 + 10)
        self.assertGreater(self.ear.next_check, 20)

    def test_gap_between_songs_starts_a_new_check_and_keeps_the_picture(self):
        self.play(0, 20)
        self.ear.heard(Match("One", "X", 0.0), self.side(), 0, 20)
        self.play(24, 25)
        self.assertEqual(self.ear.next_check, 24 + FIRST_CLIP)
        self.assertIsNotNone(self.ear.match)

    def test_a_known_album_stays_through_quiet(self):
        self.play(0, 20)
        self.ear.heard(Match("One", "X", 0.0), self.side(), 0, 20)
        self.assertTrue(self.ear.kept(100))
        self.assertFalse(self.ear.kept(19 + QUIET_WAIT + 1))
        self.play(300, 301)  # comes back, and may be another record
        self.assertTrue(self.ear.fits(Match("Other", "Y", 1.0), 300))

    def test_a_finished_side_waits_to_be_flipped(self):
        self.play(0, 298)
        self.ear.heard(Match("Two", "X", 0.0), self.side(1), 100, 110)
        self.assertTrue(self.ear.kept(300 + FLIP_WAIT - 1))
        self.assertFalse(self.ear.kept(300 + FLIP_WAIT + 1))

    def test_an_album_chosen_by_hand_needs_no_sound(self):
        self.ear.hold(0)
        self.ear.play(Match("One", "X", 0.0), self.side(), 0, 1000)
        self.assertTrue(self.ear.kept(2000))
        self.assertEqual(self.ear.position(1050), 50)
        self.ear.release(1500)
        self.assertTrue(self.ear.kept(1501))

    def test_song_goes_after_repeated_misses(self):
        self.ear.heard(Match("One", "X", 0.0), Side([("One", None)]), 0, 10)
        for t in range(MAX_MISSES):
            self.assertIsNotNone(self.ear.match)
            self.ear.missed(20 + t)
        self.assertIsNone(self.ear.match)


    def test_sound_from_the_phone_is_not_a_new_record(self):
        self.play(0, 20)
        self.ear.heard(Match("One", "X", 0.0), self.side(), 0, 10)
        other = lambda offset: Match("Other", "Y", offset)
        self.assertFalse(self.ear.fits(other(30.0), 50))   # began at 20 s
        self.assertTrue(self.ear.fits(other(5.0), 107))    # began as One ended
        self.assertFalse(self.ear.fits(other(30.0), 180))
        self.assertTrue(self.ear.fits(other(30.0), 290))   # the side is over
        for t in range(20, 60):
            self.ear.missed(t)
        self.assertIsNotNone(self.ear.match)

    def test_new_record_after_lifting_the_needle(self):
        self.play(0, 20)
        self.ear.heard(Match("One", "X", 0.0), self.side(), 0, 10)
        self.play(30, 40)
        self.assertTrue(self.ear.fits(Match("Other", "Y", 30.0), 32))

    def test_microphone_off_for_a_while(self):
        self.play(0, 20)
        self.ear.heard(Match("One", "X", 0.0), self.side(), 0, 10)
        self.ear.hold(20)
        self.assertTrue(self.ear.hearing(90))
        self.ear.release(90)
        self.play(90, 92)
        self.assertEqual((self.ear.match.title, self.ear.fresh), ("One", False))
        self.assertEqual(self.ear.next_check, 90 + FIRST_CLIP)


if __name__ == "__main__":
    unittest.main()
