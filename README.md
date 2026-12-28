# What's Playing?

Shows the record you're playing on your TV: a spinning record, a needle that
follows the side, the artist and the album details.

The TV shows a QR code. Scanning it turns a phone into the microphone, and the
relay asks it for a short recording when a new song may have started.

- **Song, cover and artist photo:** Shazam, through the unofficial
  [ShazamIO](https://github.com/shazamio/ShazamIO). Only a fingerprint of the
  recording goes to Shazam, and recordings aren't kept.
- **Album order:** Apple's catalogue. The sides are estimated until
  [MusicBrainz](https://musicbrainz.org) supplies those of a vinyl release, which
  may be a different pressing from yours.
- **By hand:** the phone page can search for an album, and choose or skip songs,
  with or without the microphone. The TV remote can do the same: OK searches for an
  album, left and right change the song, and down shows the code.
- **Without the phone:** the TV follows the album to the end of the side.
- **Other sound:** once the side is known, songs that don't fit it are ignored, so
  the phone can play something else. The record is found again afterwards.

## Parts

- `server/`: the relay that links a phone to a TV. It names the songs and keeps nothing on disk.
- `web/tv/`: the TV screen. Open `/tv?sample` to see made-up records.
- `web/phone/`: the page a phone opens after scanning the code.
- `app/`: the Android TV app (Android 8 or newer). It opens the relay's `/tv` page.

## Hosting

`render.yaml` sets up the relay on Render's free plan: in Render choose
**New > Blueprint** and pick this repo. Pushes then update the relay and the screen.

Put the relay's address in `relay-url.txt`. GitHub Actions then builds
`whats-playing.apk`, found under the run in the **Actions** tab.

## Development

    pip install -r server/requirements.txt
    python server/app.py                  # then open http://localhost:8080/tv
    (cd server && python -m unittest)
    node --test test/*.test.js

The font is Inter Tight (SIL Open Font License, see `web/inter-tight-LICENSE.txt`).
