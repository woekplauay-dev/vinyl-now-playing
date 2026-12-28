// Made-up records for testing the screen without a phone: open /tv?sample
(function () {
'use strict';
var SAMPLES = [
  {
    artist: 'Marisol Vane', album: 'Amber Season', year: '1978', genre: 'Soul',
    label: 'Tidewater Records', guessed: false, before: 0, songs: 10, last: false, side: 'A', seconds: 560,
    artistPhoto: '/web/tv/sample/artist1.jpg', cover: '/web/tv/sample/cover1.jpg',
    tracks: [
      { title: 'Golden Hour, Again', seconds: 252 },
      { title: 'Honey on the Radio', seconds: 228 },
      { title: 'Slow Burning Sun', seconds: 305 },
      { title: 'Velvet Room', seconds: 197 },
      { title: 'Say It Softly', seconds: 281 }
    ]
  },
  {
    artist: 'Noa Lind', album: 'Blue Hours', year: '1984', genre: 'Synth-pop',
    label: 'Northlight', guessed: false, before: 0, songs: 10, last: false, side: 'B', seconds: 250,
    artistPhoto: '/web/tv/sample/artist2.jpg', cover: '/web/tv/sample/cover2.jpg',
    tracks: [
      { title: 'Neon Weather', seconds: 214 },
      { title: 'Last Train North', seconds: 246 },
      { title: 'A Much Longer Song Title to Check It Still Fits', seconds: 233 },
      { title: 'Glass City', seconds: 262 },
      { title: 'Morning Never Came', seconds: 298 }
    ]
  },
  { // no artist photo, and missing details
    artist: 'Noa Lind', album: 'Blue Hours', year: '', genre: '', label: '',
    guessed: false, before: 0, songs: 10, last: false, side: 'A', seconds: 20, artistPhoto: '', cover: '/web/tv/sample/cover2.jpg',
    tracks: [{ title: 'Quiet Signal', seconds: 201 }, { title: 'Undertow', seconds: 190 }]
  }
];

var $ = function (id) { return document.getElementById(id); };
var sample = 0, hintTimer, testing = false;

function hint(text, ms) {
  $('hint').textContent = text;
  $('hint').className = 'on';
  clearTimeout(hintTimer);
  if (ms) hintTimer = setTimeout(function () { $('hint').className = ''; }, ms);
}

function smoothness() {
  if (testing) return;
  testing = true;
  hint('Checking how smoothly it spins…');
  var frames = 0, slowest = 0, start = performance.now(), last = start;
  requestAnimationFrame(function step(t) {
    if (frames++) slowest = Math.max(slowest, t - last);
    last = t;
    if (t - start < 5000) return requestAnimationFrame(step);
    testing = false;
    hint(Math.round(frames / ((t - start) / 1000)) + ' frames a second, slowest frame ' +
      Math.round(slowest) + ' ms', 30000);
  });
}

function jump(by) {
  var tracks = Screen.current().tracks, i = Needle.trackAt(tracks, Screen.seconds()).index + by;
  i = Math.max(0, Math.min(tracks.length - 1, i));
  Screen.seek(Needle.sideLength(tracks.slice(0, i)));
}

document.addEventListener('keydown', function (e) {
  var n = SAMPLES.length;
  if (!Screen.current()) return;
  if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
    sample = (sample + (e.key === 'ArrowRight' ? 1 : n - 1)) % n;
    Screen.show(SAMPLES[sample], SAMPLES[sample].seconds);
  } else if (e.key === 'ArrowDown') jump(1);
  else if (e.key === 'ArrowUp') jump(-1);
  else if (e.key === 'Enter' && !e.repeat) smoothness();
  else return;
  e.preventDefault();
});

Screen.show(SAMPLES[0], SAMPLES[0].seconds).then(function () {
  hint('Sample record. Left or right: change album. Up or down: change song. OK: check smoothness.', 12000);
});
})();
