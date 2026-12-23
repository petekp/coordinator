// The line at the end of the projects list for Spaces with nothing running in them, and their rows
// when it is open. Such a Space can hold a mod's pane, so it is closed only by hand.

import { div, svg } from "gpui-kit";
import { h_flex } from "gpui-base";
import { run } from "herdr";
import { plusButton } from "./project-row.js";
import { openSessionMenu } from "./start-menus.js";

const LINE_HEIGHT = 30;
const ROW_HEIGHT = 28;
const ROW_INDENT = 36;

function groupLine(t, list, count) {
  const isOpen = list.isEmptyOpen;
  return h_flex().id("empty-spaces").h(LINE_HEIGHT).pl(7).pr(8).gap(9).flex_none().items_center().rounded(8)
    .text_size(12.5).text_color(t.dim).cursor_pointer().hover((s) => s.bg(t.hover).text_color(t.muted))
    .on_click((_e, cx) => list.toggleEmpty(cx))
    .child(h_flex().size(20).flex_none().items_center().justify_center()
      .child(svg(`mods/workspace-chrome/chevron-${isOpen ? "down" : "right"}.svg`).size(10).text_color(t.dim)))
    .child(div().flex_none().child("Nothing running"))
    .child(h_flex().h(14).px(4).rounded(4).border(1).border_color(t.border).items_center().text_size(10.5).child(String(count)));
}

function closeButton(t, space) {
  return h_flex().id(`close-${space.id}`).size(20).flex_none().items_center().justify_center().rounded(5).text_color(t.dim).cursor_pointer()
    .hover((s) => s.bg(t.hover).text_color(t.foreground)).tooltip(`Close ${space.name}`)
    .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
    .on_click((_e, cx) => { cx.stop_propagation(); run("space.close", { id: space.id }); })
    .child(svg("mods/workspace-chrome/x.svg").size(11));
}

function emptyRow(t, list, space, isOn) {
  const key = `empty-${space.id}`;
  return h_flex().id(key).h(ROW_HEIGHT).pl(ROW_INDENT).pr(8).gap(8).flex_none().items_center().rounded(8)
    .text_size(13.5).text_color(isOn ? t.foreground : t.muted).cursor_pointer()
    .when(isOn, (el) => el.bg(t.selected))
    .when(!isOn, (el) => el.hover((s) => s.bg(t.hover)))
    .on_hover((hovered, cx) => list.point(key, hovered, cx))
    .on_click((_e, cx) => list.open(space, space.lead, cx))
    .child(h_flex().flex_1().min_w(0).gap(8).items_center()
      .child(div().id(`name-${key}`).flex_shrink(1).min_w(0).truncate().tooltip(space.name).child(space.name))
      .when(Boolean(space.machine), (el) => el.child(div().flex_none().text_size(11.5).text_color(t.dim).child(space.machine ?? ""))))
    .when(list.pointed === key, (el) => el
      .child(plusButton(t, list, `add-${space.id}`, "New session or shell", (y) => openSessionMenu(space, y)).size(20).rounded(5))
      .child(closeButton(t, space)));
}

export function emptySpaceItems(t, list, empty) {
  if (!empty.length) return [];
  const rows = list.isEmptyOpen ? empty.map((s) => emptyRow(t, list, s, s.id === list.emptyOnScreen)) : [];
  return [groupLine(t, list, empty.length), ...rows];
}
