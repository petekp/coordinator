import test from "node:test";
import assert from "node:assert/strict";
import { PlaceHistory } from "../herdr/mods/coordinator-topbar/place-history.js";

const LONG_STAY = 5000;

function browser(...panes) {
  const history = new PlaceHistory();
  let open = panes.map((pane) => ({ pane, tab: `tab-${pane.split(".")[0]}` }));
  let now = 0;
  const name = (place) => place?.pane ?? null;
  const show = (pane, stay = LONG_STAY) => {
    history.show(open.find((p) => p.pane === pane), open, now);
    now += stay;
  };
  return {
    show,
    close: (pane) => { open = open.filter((p) => p.pane !== pane); },
    back: (stay = LONG_STAY) => { const place = history.back(open, now); now += stay; return name(place); },
    forward: (stay = LONG_STAY) => { const place = history.forward(open, now); now += stay; return name(place); },
    lit: () => ({ back: history.canGoBack(open), forward: history.canGoForward(open) }),
  };
}

test("back and forward walk the places in order, and stop at each end", () => {
  const b = browser("a", "b", "c");
  assert.deepEqual(b.lit(), { back: false, forward: false });
  for (const pane of ["a", "b", "c"]) b.show(pane);
  assert.deepEqual(b.lit(), { back: true, forward: false });
  assert.equal(b.back(), "b");
  assert.deepEqual(b.lit(), { back: true, forward: true });
  assert.equal(b.back(), "a");
  assert.deepEqual(b.lit(), { back: false, forward: true });
  assert.equal(b.back(), null);
  assert.equal(b.forward(), "b");
  assert.equal(b.forward(), "c");
  assert.equal(b.forward(), null);
});

test("presses in quick succession each move one place", () => {
  const b = browser("a", "b", "c");
  for (const pane of ["a", "b", "c"]) b.show(pane);
  assert.equal(b.back(50), "b");
  assert.equal(b.back(50), "a");
  assert.equal(b.forward(50), "b");
  assert.equal(b.forward(50), "c");
});

test("going somewhere new clears the forward steps at once", () => {
  const b = browser("a", "b", "c", "d");
  for (const pane of ["a", "b", "c"]) b.show(pane);
  b.back();
  b.back();
  b.show("d", 10);
  assert.deepEqual(b.lit(), { back: true, forward: false });
  assert.equal(b.forward(LONG_STAY), null);
  assert.equal(b.back(), "a");
  assert.equal(b.forward(), "d");
  assert.equal(b.forward(), null);
});

test("a place shown for less than a second is not recorded", () => {
  const b = browser("a", "b", "c");
  b.show("a");
  b.show("b", 999);
  b.show("c", 1000);
  assert.equal(b.back(), "a");
  assert.equal(b.forward(), "c");
});

test("passing through a place and coming back keeps the forward steps", () => {
  const b = browser("a", "b", "c");
  b.show("a");
  b.show("b");
  b.back();
  b.show("c", 300);
  assert.equal(b.back(), "a");
  assert.equal(b.forward(), "b");
});

test("closed places are skipped, and a button with only closed places ahead is dim", () => {
  const b = browser("a", "b", "c");
  for (const pane of ["a", "b", "c"]) b.show(pane);
  b.close("b");
  assert.equal(b.back(), "a");
  b.close("c");
  assert.deepEqual(b.lit(), { back: false, forward: false });
});

test("a closed place between two visits to one place does not make a step that goes nowhere", () => {
  const b = browser("a", "b", "c");
  for (const pane of ["a", "b", "c", "b"]) b.show(pane);
  b.close("c");
  assert.equal(b.back(), "a");
  assert.equal(b.forward(), "b");
  assert.deepEqual(b.lit(), { back: true, forward: false });
});

test("split panes in one tab are separate places, and a closed one stands for its tab", () => {
  const b = browser("a.1", "a.2", "d");
  for (const pane of ["a.1", "a.2", "d"]) b.show(pane);
  assert.equal(b.back(), "a.2");
  assert.equal(b.back(), "a.1");
  b.forward();
  b.forward();
  b.close("a.2");
  assert.equal(b.back(0), "a.2");
  b.show("a.1");
  assert.deepEqual(b.lit(), { back: false, forward: true });
  assert.equal(b.forward(), "d");

  const used = browser("x", "a.1", "a.2", "a.3");
  used.show("x");
  used.show("a.1");
  used.close("a.1");
  used.show("a.2");
  used.show("a.3");
  assert.equal(used.back(), "a.2");

  const moved = browser("a.1", "a.2", "a.3", "d");
  moved.show("a.1");
  moved.show("d");
  moved.close("a.1");
  moved.back(0);
  moved.show("a.2");
  moved.show("a.3");
  assert.deepEqual(moved.lit(), { back: true, forward: false });

  const closed = browser("x", "a.1", "a.2", "a.3");
  for (const pane of ["x", "a.1", "a.2"]) closed.show(pane);
  closed.close("a.2");
  closed.show("a.1", 300);
  closed.show("a.3");
  assert.equal(closed.back(), "a.1");
});

test("only the latest 100 places are kept", () => {
  const panes = Array.from({ length: 120 }, (_, i) => `p${i}`);
  const b = browser(...panes);
  for (const pane of panes) b.show(pane);
  let steps = 0;
  while (b.back()) steps += 1;
  assert.equal(steps, 99);
});
