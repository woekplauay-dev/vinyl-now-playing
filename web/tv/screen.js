(function () {
  'use strict';
  var RECORD = 325; // radius, on the 1600 x 900 drawing
  var ARM = { cx: 1230, cy: 372, px: 1530, py: 85, arm: 403 };
  var $ = function (id) { return document.getElementById(id); };
  var now = null;       // the record being shown
  var syncedAt = 0;     // when now.seconds was correct
  var loads = 0;
  var shownPicture = null;

  function clock(s) {
    s = Math.max(0, Math.floor(s));
    return Math.floor(s / 60) + ':' + ('0' + s % 60).slice(-2);
  }

  function canvas(w, h) {
    var c = document.createElement('canvas');
    c.width = w; c.height = h;
    return c;
  }

  function loadImage(url) {
    return new Promise(function (done) {
      if (!url) return done(null);
      var img = new Image();
      img.crossOrigin = 'anonymous';
      img.onload = function () { done(img); };
      img.onerror = function () { done(null); };
      img.src = url;
    });
  }

  // Average colour, darkened until white text is easy to read on it.
  function tintOf(img) {
    var c = canvas(8, 8), x = c.getContext('2d'), sum = [0, 0, 0];
    x.drawImage(img, 0, 0, 8, 8);
    var d = x.getImageData(0, 0, 8, 8).data;
    for (var i = 0; i < d.length; i += 4) for (var k = 0; k < 3; k++) sum[k] += d[i + k] / 64;
    var grey = (sum[0] + sum[1] + sum[2]) / 3; // averaging dulls colours: restore some
    sum = sum.map(function (v) { return Math.max(0, Math.min(255, grey + (v - grey) * 1.6)); });
    var light = 0.3 * sum[0] + 0.59 * sum[1] + 0.11 * sum[2];
    var scale = Math.min(0.75, 44 / Math.max(1, light));
    return sum.map(function (v) { return Math.round(v * scale); });
  }

  function square(img) { // centre crop
    var s = Math.min(img.width, img.height);
    return [(img.width - s) / 2, (img.height - s) / 2, s, s];
  }

  // Draws the picture, the blur and the tint once per record, so nothing has
  // to be blurred while the record turns.
  function paintBackground(img) {
    var W = 1280, H = 720, x = $('back').getContext('2d');
    x.imageSmoothingQuality = 'high';
    if (!img) {
      x.fillStyle = '#26262b';
      x.fillRect(0, 0, W, H);
      return;
    }
    // Blur by shrinking to a few pixels and enlarging in steps. Start from the
    // picture on the left with its right edge mirrored to fill the screen.
    var box = square(img), src = canvas(256, 144), y = src.getContext('2d');
    y.imageSmoothingQuality = 'high';
    y.drawImage(img, box[0], box[1], box[2], box[3], 0, 0, 144, 144);
    y.translate(256, 0); y.scale(-1, 1);
    y.drawImage(img, box[0] + box[2] * 0.9, box[1], box[2] * 0.1, box[3], 0, 0, 112, 144);
    [[64, 36], [20, 12], [80, 45], [320, 180]].forEach(function (s) {
      var c = canvas(s[0], s[1]), z = c.getContext('2d');
      z.imageSmoothingQuality = 'high';
      z.drawImage(src, 0, 0, s[0], s[1]);
      src = c;
    });
    x.drawImage(src, 0, 0, W, H);

    // The sharp picture on the left, fading out to the right and downwards.
    var p = canvas(H, H), q = p.getContext('2d'), g;
    q.imageSmoothingQuality = 'high';
    q.drawImage(img, box[0], box[1], box[2], box[3], 0, 0, H, H);
    q.globalCompositeOperation = 'destination-in';
    g = q.createLinearGradient(H * 0.55, 0, H, 0);
    g.addColorStop(0, '#000'); g.addColorStop(1, 'rgba(0,0,0,0)');
    q.fillStyle = g; q.fillRect(0, 0, H, H);
    g = q.createLinearGradient(0, H * 0.4, 0, H * 0.72);
    g.addColorStop(0, '#000'); g.addColorStop(1, 'rgba(0,0,0,0)');
    q.fillStyle = g; q.fillRect(0, 0, H, H);
    x.drawImage(p, 0, 0);

    var t = tintOf(img).join(',');
    g = x.createLinearGradient(0, H * 0.28, 0, H);
    g.addColorStop(0, 'rgba(' + t + ',0)');
    g.addColorStop(0.4, 'rgba(' + t + ',.5)');
    g.addColorStop(1, 'rgba(' + t + ',.9)');
    x.fillStyle = g;
    x.fillRect(0, 0, W, H);
  }

  function paintVinyl(tracks) {
    var c = $('vinyl'), x = c.getContext('2d'), m = c.width / 2, r, v;
    x.clearRect(0, 0, c.width, c.width);
    x.save();
    x.beginPath(); x.arc(m, m, m - 1, 0, 7); x.clip();
    x.fillStyle = '#0b0b0c'; x.fillRect(0, 0, c.width, c.width);
    for (r = m * 0.39; r < m * 0.985; r += 1.15) {
      v = Math.round(12 + Math.random() * 22);
      x.strokeStyle = 'rgb(' + v + ',' + v + ',' + v + ')';
      x.beginPath(); x.arc(m, m, r, 0, 7); x.stroke();
    }
    if (x.createConicGradient) { // light on the grooves; missing on old browsers
      var g = x.createConicGradient(3.9, m, m);
      [[0, 0], [.05, .05], [.1, .24], [.17, .04], [.25, 0], [.42, 0], [.5, .05], [.6, .17], [.68, .03], [.8, 0], [1, 0]]
        .forEach(function (s) { g.addColorStop(s[0], 'rgba(255,240,225,' + s[1] + ')'); });
      x.fillStyle = g; x.fillRect(0, 0, c.width, c.width);
    }
    // Gaps between tracks, where they would be on this side.
    var at = 0;
    x.strokeStyle = 'rgba(5,5,5,.85)'; x.lineWidth = m * 0.011;
    tracks.slice(0, -1).forEach(function (t) {
      at += t.seconds;
      x.beginPath(); x.arc(m, m, m * Needle.radiusAt(tracks, at), 0, 7); x.stroke();
    });
    x.restore();
  }

  function paintCover(img) {
    ['label', 'cover'].forEach(function (id) {
      var c = $(id), x = c.getContext('2d'), b;
      x.fillStyle = '#6b6b73'; x.fillRect(0, 0, c.width, c.height);
      if (!img) return;
      b = square(img);
      x.drawImage(img, b[0], b[1], b[2], b[3], 0, 0, c.width, c.height);
    });
  }

  // record: what to show; at: seconds from the start of the side.
  function show(record, at) {
    var same = now && now.record === record;
    if (!same && now && JSON.stringify(now.record) === JSON.stringify(record)) same = true;
    if (same) { // only the time has been checked: ignore tiny differences
      if (Math.abs(seconds() - at) > 1.5) seek(at);
      return Promise.resolve();
    }
    var mine = ++loads, asked = performance.now();
    return Promise.all([loadImage(record.artistPhoto), loadImage(record.cover)]).then(function (pics) {
      if (mine !== loads) return; // another record was chosen meanwhile
      var picture = record.artistPhoto || record.cover;
      // Tracks of unknown length still need room on the record.
      now = {
        record: record, side: record.side,
        timed: record.tracks.every(function (t) { return t.seconds; }),
        tracks: record.tracks.map(function (t) { return { title: t.title, seconds: t.seconds || 240 }; })
      };
      syncedAt = asked - at * 1000;
      if (picture !== shownPicture) paintBackground(pics[0] || pics[1]);
      shownPicture = picture;
      paintCover(pics[1]);
      paintVinyl(now.tracks);
      $('artist').textContent = record.artist;
      $('name').textContent = record.album;
      $('facts').textContent = [record.year, record.genre, record.label].filter(Boolean).join(', ');
      $('bar').textContent = '';
      now.tracks.forEach(function (t) {
        var s = document.createElement('span');
        s.style.flex = t.seconds + ' 1 0';
        s.appendChild(document.createElement('i'));
        $('bar').appendChild(s);
      });
      tick();
    });
  }

  function seek(s) { syncedAt = performance.now() - s * 1000; tick(); }

  function seconds() { return (performance.now() - syncedAt) / 1000; }

  function setText(id, text) { if ($(id).textContent !== text) $(id).textContent = text; }

  function tick() {
    if (!now) return;
    var tracks = now.tracks, total = Needle.sideLength(tracks), s = Math.min(seconds(), total);
    var at = Needle.trackAt(tracks, s), track = tracks[at.index], next = tracks[at.index + 1];
    document.body.className = (now.side && s >= total ? 'stopped ' : '') +
      (now.side ? '' : 'no-side ') + (now.timed ? '' : 'no-times');
    $('arm').style.transform = 'rotate(' + Needle.armAngle(ARM, RECORD * Needle.radiusAt(tracks, s)).toFixed(3) + 'deg)';
    setText('title', track.title);
    $('title').className = track.title.length > 44 ? 'longer' : track.title.length > 24 ? 'long' : '';
    setText('place', !now.side ? '' : now.record.guessed ?
      'Track ' + (now.record.before + at.index + 1) + ' of ' + now.record.songs :
      'Side ' + now.side + ', track ' + (at.index + 1) + ' of ' + tracks.length);
    setText('nextTitle', next ? next.title : now.record.last ? 'End of the album' : 'Flip the record');
    setText('elapsed', clock(at.elapsed) + ' of ' + clock(track.seconds));
    setText('left', now.side ? clock(total - s) + (now.record.guessed ? ' left on this side, roughly' : ' left on side ' + now.side) : '');
    [].forEach.call($('bar').querySelectorAll('i'), function (e, i) {
      var part = i < at.index ? 1 : i > at.index ? 0 : at.elapsed / track.seconds;
      e.style.transform = 'scaleX(' + part + ')';
    });
  }

  // A heading and a line of detail, for when no record is showing.
  function message(heading, detail, qr) {
    now = null;
    loads++;
    document.body.className = qr ? 'message scan' : 'message';
    setText('heading', heading);
    setText('detail', detail || '');
    if (!qr) return;
    var c = $('code'), n = qr.length, cell = 12, x = c.getContext('2d');
    c.width = c.height = n * cell;
    x.fillStyle = '#fff'; x.fillRect(0, 0, c.width, c.width);
    x.fillStyle = '#000';
    qr.forEach(function (row, r) {
      for (var i = 0; i < n; i++) if (row[i] === '1') x.fillRect(i * cell, r * cell, cell, cell);
    });
  }

  function background(url) {
    var mine = loads;
    return loadImage(url).then(function (img) {
      if (shownPicture === null && !(now && mine !== loads)) paintBackground(img);
    });
  }

  window.Screen = {
    show: show, message: message, background: background,
    seconds: seconds, seek: seek,
    current: function () { return now; }
  };
  setInterval(tick, 1000);
})();
