// The marks of the projects list: a row's state at its right end, and a folded project's tile,
// which holds one dot for each of its coordinators.

import { div, svg } from "gpui-kit";
import { h_flex } from "gpui-base";
import { STOP_ICON } from "./inbox-labels.js";
import { mix, spaceColor } from "./tile.js";

const solid = (color) => color.slice(0, 7);

// `stop`: why the inbox plugin says the session stopped. It takes the mark's place.
export function markElement(t, mark, { id, stop = null } = {}) {
  if (stop) return h_flex().id(`stop-${id}`).w(13).flex_none().justify_center().tooltip(stop.replace(/^!\s*/, ""))
    .child(svg(STOP_ICON).size(12).text_color(t.dim));
  const dot = () => div().size(7).mx(3).flex_none().rounded(4);
  // A slow fade stays smooth at the app's ~30 fps animation rate.
  if (mark === "working") return dot().bg(t.working).loop("opacity", { from: 0.25, to: 1, period: 1700 });
  if (mark === "waiting") return dot().border(1.5).border_color(t.dim);
  if (mark === "done") return div().size(5).mx(4).flex_none().rounded(3).bg(mix(solid(t.chrome), solid(t.done), 0.5));
  return dot();
}

const TILE = 20;
const STEP = 6;
const DOT = 4;
const RING = 5;
// More rows of dots than this would not fit in the tile.
const MOST_DOTS = 9;
const URGENCY = { waiting: 3, working: 2, done: 1, rest: 0 };

const mostUrgentFirst = (marks) => [...marks].sort((a, b) => URGENCY[b] - URGENCY[a]).slice(0, MOST_DOTS);

export function dotsTile(t, project, tileMarks) {
  const marks = tileMarks.length > MOST_DOTS ? mostUrgentFirst(tileMarks) : tileMarks;
  const fitsTwoAcross = marks.length <= 4 && marks.length !== 3;
  const across = fitsTwoAcross ? Math.min(2, marks.length) : 3;
  const down = Math.ceil(marks.length / across);
  const color = { working: t.working, done: `${solid(t.done)}a0`, rest: `${solid(t.foreground)}38` };
  return div().relative().size(TILE).flex_none().rounded(TILE * 0.28).bg(mix(spaceColor(t, project.id), solid(t.chrome), 0.7))
    .children(marks.map((mark, i) => {
      const size = mark === "waiting" ? RING : DOT;
      const x = TILE / 2 + ((i % across) - (across - 1) / 2) * STEP;
      const y = TILE / 2 + (Math.floor(i / across) - (down - 1) / 2) * STEP;
      const dot = div().absolute().left(x - size / 2).top(y - size / 2).size(size).rounded(size / 2);
      return mark === "waiting" ? dot.border(1.2).border_color(t.muted) : dot.bg(color[mark]);
    }));
}
