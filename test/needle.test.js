const test = require('node:test');
const assert = require('node:assert');
const { Needle } = require('../app/src/main/assets/needle.js');

const side = [{ seconds: 200 }, { seconds: 300 }, { seconds: 100 }];

test('finds the track and the time into it', () => {
  assert.deepEqual(Needle.trackAt(side, 0), { index: 0, start: 0, elapsed: 0 });
  assert.deepEqual(Needle.trackAt(side, 200), { index: 1, start: 200, elapsed: 0 });
  assert.deepEqual(Needle.trackAt(side, 270), { index: 1, start: 200, elapsed: 70 });
  assert.deepEqual(Needle.trackAt(side, 999), { index: 2, start: 500, elapsed: 100 });
});

test('needle moves inwards and stays on the recorded area', () => {
  const at = s => Needle.radiusAt(side, s);
  assert.ok(at(0) > at(300) && at(300) > at(600));
  assert.equal(at(600), at(5000));
  assert.equal(at(-5), at(0));
});

test('arm angle puts the tip at the requested distance', () => {
  const g = { cx: 1230, cy: 372, px: 1530, py: 85, arm: 403 };
  for (const distance of [135, 200, 313]) {
    const a = Needle.armAngle(g, distance) * Math.PI / 180;
    const x = g.px + g.arm * Math.cos(a), y = g.py + g.arm * Math.sin(a);
    assert.ok(Math.abs(Math.hypot(x - g.cx, y - g.cy) - distance) < 1e-6);
  }
});
