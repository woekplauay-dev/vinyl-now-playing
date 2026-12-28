// Album search with the TV remote. It has its own keyboard, because not every
// TV has one installed.
(function () {
  'use strict';
  var $ = function (id) { return document.getElementById(id); };
  var KEYS = 'abcdefghijklmnopqrstuvwxyz0123456789'.split('').concat(['Space', 'Delete', 'Close']);
  var COLS = 6;
  var text = '', send = null, timer = null, open = false, choosing = false, tries = 0;
  var albums = [], front = 0; // what was found, and which sleeve is at the front
  var spot = { list: 'keys', i: 0 }; // what the remote is on

  KEYS.forEach(function (k) {
    var b = document.createElement('div');
    b.textContent = k;
    if (k.length > 1) b.className = 'wide';
    $('keys').appendChild(b);
  });

  function move(list, i) {
    var old = document.querySelector('#keys .at');
    if (old) old.classList.remove('at');
    spot = { list: list, i: i };
    if (list === 'keys') $('keys').children[i].classList.add('at');
    else flick(i);
    look();
  }

  function look() {
    $('find').className = !open ? '' : 'on' + (albums.length ? ' full' : '') + (spot.list === 'albums' ? ' browsing' : '');
  }

  // Bring one sleeve to the front of the crate.
  function flick(to) {
    front = to;
    [].forEach.call($('albums').children, function (e, i) {
      var depth = i - front;
      e.className = depth < 0 ? (depth === -1 ? 'gone' : '') : depth < 5 ? 'd' + depth : '';
      if (depth > -2 && depth < 7 && !e.firstChild) { // load covers a little ahead
        var img = new Image();
        img.alt = '';
        img.src = albums[i].cover.replace('100x100', '600x600');
        e.appendChild(img);
      }
    });
    var a = albums[front];
    $('count').textContent = (front + 1) + ' of ' + albums.length;
    $('pickTitle').textContent = a.title;
    $('pickTitle').className = a.title.length > 22 ? 'long' : '';
    $('pickArtist').textContent = a.artist;
    $('pickFacts').textContent = [a.year, a.songs + ' songs'].filter(Boolean).join(', ');
  }

  function status(s) { $('found').textContent = s; }

  function search(delay) {
    clearTimeout(timer);
    timer = setTimeout(function () {
      status('Searching…');
      send({ type: 'search', text: text.trim() });
    }, delay);
  }

  function setText(t) {
    text = t.slice(0, 60);
    $('typed').textContent = text || 'Artist, album or song';
    $('typed').className = text ? '' : 'empty';
    clearTimeout(timer);
    if (text.trim().length < 3) return;
    tries = 0;
    search(900); // once they stop typing
  }

  function press(k) {
    if (k === 'Close') hide();
    else if (k === 'Delete') setText(text.slice(0, -1));
    else if (k === 'Space') { if (text && text.slice(-1) !== ' ') setText(text + ' '); }
    else setText(text + k);
  }

  function results(found) {
    if (!open || choosing) return;
    albums = found;
    $('albums').textContent = '';
    status(albums.length ? '' : 'Nothing found. Try just the artist or the album name.');
    albums.forEach(function (a, i) {
      var sleeve = document.createElement('div');
      sleeve.style.zIndex = albums.length - i;
      $('albums').appendChild(sleeve);
    });
    if (albums.length) flick(0);
    if (spot.list === 'albums') move('keys', COLS - 1);
    look();
  }

  function key(e) {
    var name = e.key, i = spot.i;
    if (name === 'Escape') hide();
    else if (choosing) { /* wait for the record */ }
    else if (name === 'Enter') {
      if (e.repeat) return true;
      if (spot.list === 'keys') press(KEYS[i]);
      else {
        choosing = true;
        clearTimeout(timer);
        status('Putting it on…');
        send({ type: 'choose', id: albums[i].id });
      }
    } else if (spot.list === 'albums') {
      if (name === 'ArrowRight' && i < albums.length - 1) move('albums', i + 1);
      else if (name === 'ArrowLeft' && i > 0) move('albums', i - 1);
      else if (name === 'ArrowLeft' || name === 'ArrowUp') move('keys', COLS - 1);
    } else if (name === 'ArrowLeft' || name === 'ArrowRight') {
      var last = i >= 36 ? 38 : i - i % COLS + COLS - 1; // the end of this row
      if (name === 'ArrowRight' && i === last) { if (albums.length) move('albums', front); }
      else if (name === 'ArrowRight') move('keys', i + 1);
      else if (i !== 36 && i % COLS !== 0) move('keys', i - 1);
      else if (i > 36) move('keys', i - 1);
    } else if (name === 'ArrowDown') {
      if (i < 30) move('keys', i + COLS);
      else if (i < 36) move('keys', 36 + Math.floor((i - 30) / 2)); // wide keys
    } else if (name === 'ArrowUp') {
      if (i >= 36) move('keys', 30 + (i - 36) * 2);
      else if (i >= COLS) move('keys', i - COLS);
    } else if (name === 'Backspace') press('Delete');
    else if (name === ' ') press('Space');
    else if (name.length === 1) setText(text + name); // a real keyboard
    else return false;
    return true;
  }

  function show(sender) {
    send = sender;
    open = true;
    choosing = false;
    albums = [];
    $('albums').textContent = '';
    status('Albums appear here as you type.');
    setText('');
    move('keys', 0);
  }

  function hide() {
    clearTimeout(timer);
    open = false;
    albums = [];
    look();
    $('albums').textContent = '';
  }

  window.Find = {
    show: show, key: key, results: results,
    open: function () { return open; },
    chosen: function () { if (open && choosing) hide(); },
    problem: function () {
      if (!open) return;
      if (!choosing && ++tries < 4) return search(2500); // it is often just busy
      choosing = false;
      status('The album search isn’t answering. Press a letter or an album to try again.');
    }
  };
})();
