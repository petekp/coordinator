// One row of the projects list: a project (its lead session), a coordinator, or a session or
// shell on a tree line. `list` is the ProjectsList that holds the folds and what the pointer is on.

import { div, svg } from "gpui-kit";
import { h_flex } from "gpui-base";
import { settings } from "herdr";
import { INBOX_COUNTS } from "./inbox-labels.js";
import { iconPath, isDrawing } from "./project-icons.js";
import { dotsTile, markElement } from "./project-marks.js";
import { questions, rowMark, tileMarks, waits } from "./project-rows.js";
import { openRowMenu } from "./row-menu.js";
import { openSessionMenu } from "./start-menus.js";
import { projectIcon } from "./tile.js";

const ROW_HEIGHT = 34;
const LINED_ROW_HEIGHT = 26;
const COORDINATOR_INDENT = 36;
const LINED_INDENT = 58;
const GUIDE_LEFT = 39.25;
const GUIDE_ARM = 10;
const GUIDE_MIDDLE = 13.75;
const GUIDE_STROKE = 1.5;

const chevron = (open) => `mods/workspace-chrome/chevron-${open ? "down" : "right"}.svg`;

function inboxNumbers(t, row) {
  const counts = [questions(row), row.node.findings, row.node.prs];
  const isDark = settings().dark !== false;
  const parts = INBOX_COUNTS.map(([, onDark, onLight], i) => ({ count: counts[i], color: isDark ? onDark : onLight })).filter((p) => p.count > 0);
  if (!parts.length) return null;
  return h_flex().flex_none().gap(5).text_size(11.5).children(parts.flatMap((p, i) => [
    ...(i ? [div().text_color(t.dim).child("·")] : []),
    div().text_color(p.color).child(String(p.count)),
  ]));
}

// The count of hidden children, or a chevron that hides the ones a click brought out.
// The part that takes the click is larger than the outline it draws.
function countBadge(t, list, row) {
  if (!row.count && !row.extra) return null;
  const { id } = row.node;
  const hidesAWait = row.hidden.some(waits);
  const isBright = hidesAWait || list.pointedCount === id;
  const label = row.count ? String(row.count) : svg(chevron(true)).size(8).text_color(t.dim);
  return h_flex().id(`count-${id}`).flex_none().h(26).px(5).mx(-5).items_center().cursor_pointer()
    .text_color(hidesAWait ? t.foreground : t.dim).hover((s) => s.text_color(t.foreground))
    .tooltip(row.count ? `Show ${row.count} more` : `Hide ${row.extra}`)
    .on_hover((hovered, cx) => list.pointCount(id, hovered, cx))
    .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
    .on_click((e, cx) => { cx.stop_propagation(); list.toggleCount(row, e.modifiers.alt, cx); })
    .child(h_flex().h(14).px(4).rounded(4).border(1).border_color(isBright ? t.dim : t.border).items_center().text_size(10.5).child(label));
}

// A folded project shows its coordinators' dots, unless it has its own icon.
// Pointing at a project that has anything under it turns its tile into a chevron that folds it.
function projectTile(t, list, row, isPointed) {
  const { project, node } = row;
  const isOpen = row.kids.length > 0;
  const canFold = node.kids.length > 0;
  const hasIcon = Boolean(iconPath(project.id)) || isDrawing(project.id);
  const marks = isOpen || hasIcon ? [] : tileMarks(project);
  if (!canFold) return projectIcon(t, project, 20);
  return h_flex().id(`fold-${project.id}`).size(20).flex_none().items_center().justify_center().rounded(5.6)
    .hover((s) => s.bg(t.hover))
    .on_mouse_down("left", (_e, cx) => cx.stop_propagation())
    .on_click((e, cx) => { cx.stop_propagation(); list.toggleProject(project, e.modifiers.alt, cx); })
    .child(isPointed
      ? svg(chevron(isOpen)).size(11).text_color(t.muted)
      : marks.length ? dotsTile(t, project, marks) : projectIcon(t, project, 20));
}

// `open` gets how far down the window the press was, since a click does not say.
export function plusButton(t, list, id, tip, open) {
  return h_flex().id(id).flex_none().items_center().justify_center().text_color(t.dim).cursor_pointer()
    .hover((s) => s.bg(t.hover).text_color(t.foreground)).tooltip(tip)
    .on_mouse_down("left", (e, cx) => { cx.stop_propagation(); list.pressedAt = e.position.y; })
    .on_click((_e, cx) => { cx.stop_propagation(); open(list.pressedAt); })
    .child(svg("mods/workspace-chrome/plus.svg").size(13));
}

function treeLines(t, isLast) {
  const stroke = () => div().absolute().left(GUIDE_LEFT).top(0).border_color(t.input);
  const arm = stroke().h(GUIDE_MIDDLE).w(GUIDE_ARM).border_b(GUIDE_STROKE);
  return isLast
    ? [arm.border_l(GUIDE_STROKE).rounded_bl(6)]
    : [arm, stroke().bottom(0).border_l(GUIDE_STROKE)];
}

function nameCell(t, list, row, name) {
  const { node, project } = row;
  const word = row.depth === 0 ? project.machine : node.kind === "shell" && name !== "shell" ? "shell" : null;
  const parts = [word ? div().flex_none().text_size(11.5).text_color(t.dim).child(word) : null, inboxNumbers(t, row), countBadge(t, list, row)];
  return h_flex().flex_1().min_w(0).gap(8).items_center()
    .child(div().id(`name-${node.id}`).flex_shrink(1).min_w(0).truncate().tooltip(name).child(name))
    .children(parts.filter(Boolean));
}

// `isOn`: the row on screen, or the one that hides it.
// `card`: the key of the card that pointing at the row opens, if it has one.
// `canDrag`: the row can be dragged to a new place.
export function projectRow(t, list, row, { isOn, card = null, canDrag = false }) {
  const { node, project, depth, isLined } = row;
  const isLead = depth === 0;
  const isPointed = list.pointed === node.id;
  const indent = isLead ? 7 : isLined ? LINED_INDENT : COORDINATOR_INDENT;
  return h_flex()
    .id(`row-${node.id}`)
    .relative()
    .h(isLined ? LINED_ROW_HEIGHT : ROW_HEIGHT)
    .pl(indent)
    .pr(8)
    .gap(9)
    .flex_none()
    .items_center()
    .rounded(8)
    .text_size(isLined ? 13.5 : 14)
    .text_color(isOn || waits(node) ? t.foreground : t.muted)
    .cursor_pointer()
    .when(isOn, (el) => el.bg(t.selected))
    .when(!isOn, (el) => el.hover((s) => s.bg(t.hover)))
    .on_hover((hovered, cx) => {
      list.point(node.id, hovered, cx);
      if (card) list.keepCard(card, hovered, cx);
    })
    .on_click((_e, cx) => { if (list.drag.takeClick()) list.open(project, node, cx); })
    .on_mouse_down("right", () => openRowMenu(row))
    .when(canDrag, (el) => list.drag.attach(el, t, row))
    .when(isLined, (el) => el.children(treeLines(t, row.isLastLined)))
    .when(isLead, (el) => el.child(projectTile(t, list, row, isPointed)))
    .child(nameCell(t, list, row, isLead ? project.name : node.name))
    .when(isLead && isPointed, (el) => el.child(plusButton(t, list, `add-${project.id}`, "New session or shell", (y) => openSessionMenu(project, y)).size(20).rounded(5)))
    .child(markElement(t, rowMark(node, isLead, row.hidden), { id: node.id, stop: node.stop }));
}
