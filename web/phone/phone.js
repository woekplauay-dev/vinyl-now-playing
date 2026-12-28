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
  const KEEP = 12;         // seconds of sound held on the phone
  const RATE = 16000;      // samples a second to send: plenty to name a song
  let socket, stream, audio, source, recorder, reviving, lock, wait = 1000;
  let blocks = [];         // the latest sound, in pieces
  let lastReport = 0, loudest = 0;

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

  const STAY = 'Leave this page open near your speakers. Plug your phone in for long sessions.';

  function show(m) { // what the relay says is happening
    cover(m.type === 'song' && m.cover);
    if (m.type === 'song') screen(m.title, m.artist + '. ' + STAY, 'Stop listening', true);
    else if (m.type === 'listening') screen('Finding your song…', STAY, 'Stop listening', true);
    else screen('Ready for a record', 'I can’t hear any music yet. ' + STAY, 'Stop listening', true);
  }

  function cover(url) {
    $('cover').style.backgroundImage = url ? 'url("' + encodeURI(url) + '")' : '';
  }
  const noCode = () => screen('Scan the code on your TV', 'Open What’s Playing? on your TV, then point your phone’s camera at the code.', '');

  function stop() {
    on = false;
    if (socket) {
      if (socket.readyState === 1) socket.send('{"type":"stop"}');
      socket.close();
    }
    cover('');
    blocks = [];
    if (stream) stream.getTracks().forEach(t => t.stop());
    if (audio) audio.close();
    if (lock) lock.release().catch(() => {});
    socket = stream = audio = source = recorder = lock = null;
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
        show({});
      } else if (m.type === 'record') {
        sendClip(m.seconds, ws);
      } else if (m.type === 'song' || m.type === 'listening' || m.type === 'waiting') {
        show(m);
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

  function keep(block) {
    let sum = 0;
    for (const v of block) sum += v * v;
    loudest = Math.max(loudest, sum / block.length);
    blocks.push(block);
    if (blocks.length * block.length > KEEP * audio.sampleRate) blocks.shift();
    if (performance.now() - lastReport > 950) report();
  }

  const decibels = power => 10 * Math.log10(Math.max(power, 1e-12)); // 0 is the loudest

  // Sends the last few seconds of sound, made smaller first.
  async function sendClip(seconds, ws) {
    const rate = audio.sampleRate, size = blocks.length ? blocks[0].length : 0;
    const recent = blocks.slice(-Math.ceil(seconds * rate / (size || 1)));
    if (recent.length * size < 3 * rate) return;
    const length = recent.length * size / rate;
    const maker = new OfflineAudioContext(1, Math.floor(length * RATE), RATE);
    const buffer = maker.createBuffer(1, recent.length * size, rate);
    recent.forEach((b, i) => buffer.getChannelData(0).set(b, i * size));
    const source = maker.createBufferSource();
    source.buffer = buffer;
    source.connect(maker.destination);
    source.start();
    const small = (await maker.startRendering()).getChannelData(0);
    // Use the full range, since a phone hears a room quietly.
    let peak = 1e-4;
    for (const v of small) peak = Math.max(peak, Math.abs(v));
    const out = new DataView(new ArrayBuffer(small.length * 2));
    small.forEach((v, i) => out.setInt16(i * 2, v / peak * 32000, true));
    if (on && ws === socket && ws.readyState === 1) ws.send(out.buffer);
  }

  async function openMicrophone() {
    if (stream) stream.getTracks().forEach(t => { t.onended = null; t.stop(); });
    // These clean up speech, but they damage music.
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false }
    });
    if (!audio) return stream.getTracks().forEach(t => t.stop()); // stopped meanwhile
    stream.getAudioTracks()[0].onended = revive;
    if (source) source.disconnect();
    blocks = [];
    source = audio.createMediaStreamSource(stream);
    if (recorder) source.connect(recorder);
  }

  async function start() {
    $('go').disabled = true;
    const AudioCtx = window.AudioContext || window.webkitAudioContext;
    audio = new AudioCtx(); // must be created during the tap
    try {
      await openMicrophone();
    } catch (e) {
      audio.close();
      audio = null;
      if (e.name === 'NotAllowedError') screen('The microphone is blocked', 'Allow the microphone for this page in your browser’s settings, then try again.', 'Try again');
      else screen('No microphone found', 'Another app may be using it. Close that app, then try again.', 'Try again');
      return;
    }
    on = true;
    await audio.resume();
    await audio.audioWorklet.addModule('/web/phone/recorder.js');
    recorder = new AudioWorkletNode(audio, 'recorder', { channelCount: 1, channelCountMode: 'explicit' });
    recorder.port.onmessage = e => { if (on) keep(e.data); };
    source.connect(recorder).connect(audio.destination);
    audio.onstatechange = () => { // iPhones interrupt the page while other apps play
      if (on && audio && audio.state !== 'running') audio.resume().catch(() => {});
    };
    screen('Connecting…', 'Looking for your TV.', 'Stop listening', true);
    connect();
    stayAwake();
  }

  // Turns the microphone back on after the phone has taken it away.
  async function revive() {
    if (!on || reviving) return;
    reviving = true;
    try {
      await audio.resume();
      const track = stream.getAudioTracks()[0];
      if (track.readyState !== 'live' || track.muted) await openMicrophone();
      if (on && audio.state !== 'running') throw new Error('no sound');
    } catch {
      if (!document.hidden) pause(); // else try again when the page is next open
    } finally {
      reviving = false;
    }
  }

  // Called as sound arrives, not by a timer: phones slow timers when locked.
  function report() {
    const db = decibels(loudest);
    loudest = 0;
    lastReport = performance.now();
    $('pulse').style.transform = 'scale(' + (1 + Math.max(0, Math.min(1, (db + 70) / 55)) * 0.3).toFixed(3) + ')';
    // A real microphone is never perfectly silent: the phone has muted it, as it
    // may while something else uses the sound. It comes back by itself.
    const muted = db <= -119 || (stream && stream.getAudioTracks()[0].muted);
    if (socket && socket.readyState === 1) socket.send(muted ? '{"type":"hold"}' : JSON.stringify({ level: Math.round(db) }));
    if (muted) blocks = [];
  }

  $('go').onclick = () => {
    if (!on) return start();
    stop();
    screen('Stopped', 'The TV is no longer listening through this phone.', 'Start listening');
  };

  document.addEventListener('visibilitychange', () => {
    if (document.hidden || !on) return;
    stayAwake();
    revive();
  });

  window.addEventListener('hashchange', () => location.reload());

  if (!code && !store.get()) noCode();
  else if (!navigator.mediaDevices) screen('This browser can’t use the microphone', 'Open the link in Chrome or Safari instead.', '');
})();
