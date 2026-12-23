// The cards beside the projects list: the sessions a row hides that wait on the person, and,
// next to the narrow sidebar, the rows of the project the pointer is on.

import { div } from "gpui-kit";
import { Popup, h_flex, v_flex } from "gpui-base";
import { projectRow } from "./project-row.js";
import { rowsOf, shownRow, waits } from "./project-rows.js";

const WAITING_WIDTH = 236;
const PROJECT_WIDTH = 258;
const PADDING = 6;
// From a row's right edge to the card.
const GAP = 11;

export const waitingCard = (row) => `waiting-${row.node.id}`;
export const projectCard = (project) => `project-${project.id}`;

function whatItAsks(node) {
  if (node.hasError) return "error";
  if (node.status === "blocked") return "permission";
  if (node.needs > 0) return node.needs === 1 ? "1 question" : `${node.needs} questions`;
  return "stopped";
}

// Hangs the card off the right edge of a `relative` row, its top `up` points above the row's.
function beside(list, key, up, content) {
  return div().absolute().right(-GAP).top(-up)
    .child(Popup.new(`card-${key}`, div().size(0)).anchor("top_left").when(list.card === key, (el) => el.content(content())));
}

const frame = (t, list, key, width) => v_flex().id(`card-body-${key}`).w(width).p(PADDING).rounded(10).bg(t.popover)
  .border(1).border_color(t.border).shadow_lg().text_size(13.5).text_color(t.foreground)
  .on_hover((hovered, cx) => list.keepCard(key, hovered, cx));

export function besideRow(t, list, row) {
  const key = waitingCard(row);
  return beside(list, key, 4, () => frame(t, list, key, WAITING_WIDTH)
    .child(div().px(8).pt(3).pb(4).text_size(11.5).text_color(t.dim).child("Waiting on you"))
    .children(row.hidden.filter(waits).map((node) => h_flex().id(`waiting-${node.id}`).h(28).pl(7).pr(8).gap(8).items_center().rounded(8)
      .cursor_pointer().hover((s) => s.bg(t.hover))
      .on_click((_e, cx) => { cx.stop_propagation(); list.open(row.project, node, cx); })
      .child(div().flex_1().min_w(0).truncate().child(node.name))
      .child(div().flex_none().text_size(11.5).text_color(t.dim).child(whatItAsks(node))))));
}

export function besideTile(t, list, project, onScreen) {
  const key = projectCard(project);
  return beside(list, key, 7, () => {
    const rows = rowsOf(project, list.hand);
    const on = shownRow(rows, onScreen);
    return frame(t, list, key, PROJECT_WIDTH).children(rows.map((row) => projectRow(t, list, row, { isOn: row === on })));
  });
}
