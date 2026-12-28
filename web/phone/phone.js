// Turns this phone into the TV's microphone.
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const store = {
    get: () => { try { return sessionStorage.getItem('phone'); } catch { return null; } },
    set: v => { try { sessionStorage.setItem('phone', v); } catch { /* storage is off */ } }
  };
  let code = location.hash.slice(1);
  let on = false;          // the person wants us to listen
  let socket, stream, audio, meter, timer, lock, wait = 1000;

  // The code works once, so take it out of the address and history.
  if (code) history.replaceState(null, '', location.pathname);

  function screen(heading, detail, button, quiet) {
    $('heading').textContent = heading;
    $('detail').textContent = detail;
    $('go').hidden = !button;
    $('go').textContent = button || '';
    $('go').className = quiet ? 'quiet' : '';
    $('go').disabled = false;
  }

  const listening = () => screen('Listening', 'Leave this page open near your speakers. Plug your phone in for long sessions.', 'Stop listening', true);
  const noCode = () => screen('Scan the code on your TV', 'Open What’s Playing? on your TV, then point your phone’s camera at the code.', '');

  function stop() {
    on = false;
    clearInterval(timer);
    if (socket) socket.close();
    if (stream) stream.getTracks().forEach(t => t.stop());
    if (audio) audio.close();
    if (lock) lock.release().catch(() => {});
    socket = stream = audio = lock = null;
    $('pulse').style.transform = '';
  }

  function pause() {
    if (!on) return;
    stop();
    screen('Listening paused', 'Your phone stopped the microphone, so the TV can’t hear the record.', 'Carry on listening');
  }

  async function stayAwake() {
    if (!on || lock || !navigator.wakeLock || document.hidden) return;
    try {
      lock = await navigator.wakeLock.request('screen');
      lock.onrelease = () => { lock = null; };
    } catch { /* low battery: the phone may lock, which pause() covers */ }
  }

  function connect() {
    const ws = socket = new WebSocket(location.origin.replace(/^http/, 'ws') + '/socket/phone');
    ws.onopen = () => ws.send(JSON.stringify({ code: code, key: store.get() }));
    ws.onmessage = e => {
      const m = JSON.parse(e.data);
      if (m.type === 'paired') {
        store.set(m.key);
        code = '';
        wait = 1000;
        listening();
      } else if (m.type === 'expired') {
        stop();
        screen('That code has been used', 'Scan the new code on your TV to connect again.', '');
      }
    };
    ws.onclose = e => {
      if (!on || ws !== socket) return;
      if (e.code === 4000) { // this page was opened again in another tab
        stop();
        return screen('Listening in another tab', 'You can close this one.', '');
      }
      screen('Reconnecting…', 'Checking the connection to your TV.', 'Stop listening', true);
      setTimeout(() => { if (on && ws === socket) connect(); }, wait);
      wait = Math.min(wait * 2, 15000);
    };
  }

  function level() { // loudness in dB, where 0 is the loudest possible
    const data = new Float32Array(meter.fftSize);
    meter.getFloatTimeDomainData(data);
    let sum = 0;
    for (const v of data) sum += v * v;
    return 10 * Math.log10(Math.max(sum / data.length, 1e-12));
  }

  async function start() {
    $('go').disabled = true;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    audio = new AudioCtx(); // must be created during the tap
    try {
      // These clean up speech, but they damage music.
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false }
      });
    } catch (e) {
      audio.close();
      audio = null;
      if (e.name === 'NotAllowedError') screen('The microphone is blocked', 'Allow the microphone for this page in your browser’s settings, then try again.', 'Try again');
      else screen('No microphone found', 'Another app may be using it. Close that app, then try again.', 'Try again');
      return;
    }
    on = true;
    await audio.resume();
    meter = audio.createAnalyser();
    meter.fftSize = 16384; // about 0.35 s, so readings overlap and miss nothing
    audio.createMediaStreamSource(stream).connect(meter);
    stream.getAudioTracks()[0].onended = pause;
    screen('Connecting…', 'Looking for your TV.', 'Stop listening', true);
    connect();
    stayAwake();
    let ticks = 0, loudest = -120;
    timer = setInterval(() => {
      if (audio.state !== 'running') return; // the phone has taken the microphone
      const db = level();
      loudest = Math.max(loudest, db);
      $('pulse').style.transform = 'scale(' + (1 + Math.max(0, Math.min(1, (db + 60) / 50)) * 0.3).toFixed(3) + ')';
      if (++ticks % 4) return; // report once a second
      if (socket && socket.readyState === 1) socket.send(JSON.stringify({ level: Math.round(loudest) }));
      loudest = -120;
    }, 250);
  }

  $('go').onclick = () => {
    if (!on) return start();
    stop();
    screen('Stopped', 'The TV is no longer listening through this phone.', 'Start listening');
  };

  document.addEventListener('visibilitychange', () => {
    if (document.hidden || !on) return;
    stayAwake();
    // Some phones silently stop the microphone while the page is hidden.
    const track = stream && stream.getAudioTracks()[0];
    if (!track || track.readyState !== 'live' || track.muted) return pause();
    audio.resume().then(() => { if (on && audio.state !== 'running') pause(); }, pause);
  });

  window.addEventListener('hashchange', () => location.reload());

  if (!code && !store.get()) noCode();
  else if (!navigator.mediaDevices) screen('This browser can’t use the microphone', 'Open the link in Chrome or Safari instead.', '');
})();
