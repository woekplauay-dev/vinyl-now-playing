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
  try { key = sessionStorage.getItem('tv'); } catch (e) { /* storage is off */ }

  function handle(m) {
    var hint = document.getElementById('hint');
    if (m.away) hint.textContent = 'Phone not connected. Open its page to carry on listening.';
    hint.className = m.away ? 'on' : '';
    if (m.type === 'welcome') {
      key = m.key;
      try { sessionStorage.setItem('tv', key); } catch (e) { /* storage is off */ }
    } else if (m.type === 'scan') {
      if (m.paused) Screen.message('Listening paused', 'Open the page on your phone again, or scan this code.', m.qr);
      else Screen.message('Scan to listen', 'Your phone becomes the microphone. Then put a record on.', m.qr);
    } else if (m.type === 'song') {
      Screen.show(m.record, m.seconds);
    } else if (m.type === 'listening') {
      if (m.trying) Screen.message('Still listening…', 'I don’t recognise this one yet. Moving your phone closer to the speakers can help.');
      else Screen.message('Listening…', 'Finding your song. This takes about ten seconds.');
    } else if (m.type === 'waiting') {
      if (m.finished) Screen.message('Side ' + m.finished + ' is finished', 'Flip the record, or put on another one.');
      else Screen.message('Phone connected', 'Leave your phone near the speakers and put a record on.');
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
    socket.onclose = function () {
      // Say nothing about a short dropout.
      if (!lostTimer) lostTimer = setTimeout(function () {
        Screen.message('Reconnecting…', 'If this stays here, check the TV’s internet connection.');
      }, 5000);
      setTimeout(connect, wait);
      wait = Math.min(wait * 2, 15000);
    };
  }

  // The free host sleeps after 15 minutes without messages.
  setInterval(function () {
    if (socket && socket.readyState === 1) socket.send('{"type":"awake"}');
  }, 240000);

  Screen.background('/web/tv/sample/artist1.jpg');
  connect();
})();
