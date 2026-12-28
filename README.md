# What's Playing?

Shows the record you're playing on your TV: a spinning record, a needle that
follows the side, the artist and the album details.

**So far:** the TV screen, running on made-up sample records. Next come the phone
page (scan a QR code to use your phone as the microphone) and song recognition.

## TV app

`app/` is an Android TV app (Android 8 or newer). The screen itself is a web page
in `app/src/main/assets/`. Every push builds `whats-playing.apk`, found under the run in
GitHub's **Actions** tab.

To install over Wi-Fi, with USB debugging on:

    adb connect <TV address>:5555
    adb install -r whats-playing.apk

Turn USB debugging off again afterwards.

Remote buttons in this test version: left/right changes album, up/down changes
song, OK measures how smoothly the TV draws.

## Development

    python3 -m http.server -d app/src/main/assets   # view the screen in a browser
    node --test test/*.test.js

The font is Inter Tight (SIL Open Font License, see `inter-tight-LICENSE.txt`).
