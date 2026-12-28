// Works out where the needle is. No page access, so it can be tested alone.
(function (root) {
  // Recorded area of an LP, as fractions of the record's radius.
  var OUTER = 0.965, INNER = 0.415;

  function sideLength(tracks) {
    return tracks.reduce(function (sum, t) { return sum + t.seconds; }, 0);
  }

  // Which track is playing at this many seconds into the side.
  function trackAt(tracks, seconds) {
    var start = 0, i = 0;
    while (i < tracks.length - 1 && seconds >= start + tracks[i].seconds) {
      start += tracks[i].seconds;
      i++;
    }
    return { index: i, start: start, elapsed: Math.min(seconds - start, tracks[i].seconds) };
  }

  function radiusAt(tracks, seconds) {
    var part = Math.max(0, Math.min(1, seconds / sideLength(tracks)));
    return OUTER - (OUTER - INNER) * part;
  }

  // Arm angle in degrees that puts the needle tip at this distance from the
  // centre. g: record centre (cx, cy), arm pivot (px, py), arm length.
  function armAngle(g, distance) {
    var dx = g.cx - g.px, dy = g.cy - g.py, d = Math.sqrt(dx * dx + dy * dy);
    var turn = Math.acos((d * d + g.arm * g.arm - distance * distance) / (2 * d * g.arm));
    return (Math.atan2(dy, dx) - turn) * 180 / Math.PI;
  }

  root.Needle = {
    sideLength: sideLength, trackAt: trackAt, radiusAt: radiusAt, armAngle: armAngle
  };
})(typeof module === 'undefined' ? window : module.exports);
