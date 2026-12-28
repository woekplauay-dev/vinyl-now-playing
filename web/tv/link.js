// Keeps the TV connected to the relay and shows what the relay says.
(function () {
  'use strict';
  if (location.search === '?sample') {
    var s = document.createElement('script');
    s.src = '/web/tv/sample.js';
    document.body.appendChild(s);
    return;
  }

  var key = null, socket = null, wait = 1000, lostTimer = null;
  // Kept in a cookie, as the TV app has no other storage: reopening the app soon
  // after closing it brings the record back.
  var saved = /(?:^|; )tv=([\w-]+)/.exec(document.cookie);
  if (saved) key = saved[1];

  var away = false, helpUntil = 0;

  function hint() {
    var help = Date.now() < helpUntil;
    var e = document.getElementById('hint');
    if (help) e.textContent = 'Left or right: change song. OK: choose an album. Down: connect a phone.';
    else if (away) e.textContent = 'Phone not connected. Open its page, or press Down for a new code.';
    e.className = help || away ? 'on' : '';
  }

  function help() {
    helpUntil = Date.now() + 7000;
    hint();
    setTimeout(hint, 7100);
  }

  function tell(m) { if (socket && socket.readyState === 1) socket.send(JSON.stringify(m)); }

  function handle(m) {
    if (m.type === 'results') return Find.results(m.albums);
    if (m.type === 'problem') return Find.problem();
    away = m.away;
    hint();
    if (m.type === 'welcome') {
      key = m.key;
      document.cookie = 'tv=' + key + '; path=/tv; max-age=3600; SameSite=Strict' + (location.protocol === 'https:' ? '; Secure' : '');
    } else if (m.type === 'scan') {
      if (m.paused) Screen.message('Listening paused', 'Open the page on your phone again, scan this code, or press OK to choose an album.', m.qr);
      else Screen.message('Scan to listen', 'Or press OK on the remote to choose an album without your phone.', m.qr);
    } else if (m.type === 'song') {
      Screen.show(m.record, m.seconds);
      Find.chosen();
    } else if (m.type === 'listening') {
      if (m.trying) Screen.message('Still listening…', 'I don’t recognise this one yet. Moving your phone closer to the speakers can help.');
      else Screen.message('Listening…', 'Finding your song. This takes about ten seconds.');
    } else if (m.type === 'waiting') {
      Screen.message('Phone connected', 'Put a record on, or choose an album on your phone or with OK on the remote.');
    }
  }

  function connect() {
    socket = new WebSocket(location.origin.replace(/^http/, 'ws') + '/socket/tv');
    socket.onopen = function () {
      wait = 1000;
      clearTimeout(lostTimer);
      lostTimer = null;
      socket.send(JSON.stringify({ type: 'hello', key: key }));
    };
    socket.onmessage = function (e) { handle(JSON.parse(e.data)); };
    socket.onclose = function (e) {
      if (e.code === 4000) {
        Screen.message('Open on another screen', 'Close this one, or reopen it to use it here.');
        return;
      }
      // Say nothing about a short dropout.
      if (!lostTimer) lostTimer = setTimeout(function () {
        Screen.message('Reconnecting…', 'If this stays here, check the TV’s internet connection.');
      }, 5000);
      setTimeout(connect, wait);
      wait = Math.min(wait * 2, 15000);
    };
  }

  // The TV remote: left and right change the song, OK chooses an album, down
  // shows the code.
  document.addEventListener('keydown', function (e) {
    var used = true, playing = !document.body.classList.contains('message');
    if (Find.open()) used = Find.key(e);
    else if (e.key === 'Enter') { if (!e.repeat) Find.show(tell); }
    else if (playing && e.key === 'ArrowLeft') { tell({ type: 'skip', by: -1 }); help(); }
    else if (playing && e.key === 'ArrowRight') { tell({ type: 'skip', by: 1 }); help(); }
    else if (e.key === 'ArrowDown') tell({ type: 'code' });
    else if (e.key === 'ArrowUp') help();
    else used = false;
    if (used) e.preventDefault();
  });

  // The free host sleeps after 15 minutes without messages.
  setInterval(function () {
    if (socket && socket.readyState === 1) socket.send('{"type":"awake"}');
  }, 240000);

  Screen.background('/web/tv/sample/artist1.jpg');
  connect();
})();
