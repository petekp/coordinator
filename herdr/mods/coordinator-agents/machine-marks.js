// The marks in a machine's row and details: an icon with a number in the row, a ring for each
// reading, a square for each slot, and the icon of whoever holds a slot.

import { PathBuilder, div, svg } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { ROW_ICON, SLOT_ICON_GAP, READING_ICON_GAP } from "./machine-slots.js";
import { projectIcon } from "./tile.js";

const RING = 46;
const RING_WIDTH = 3.5;
const RADIUS = 20;
const OUTER = RADIUS + RING_WIDTH / 2;
const INNER = RADIUS - RING_WIDTH / 2;
// Past this the arc's round ends would overlap.
const MOST_ARC_PERCENT = 97;
const SQUARE = 20;

const iconFile = (name) => `mods/coordinator-agents/machine-icons/${name}.svg`;
// Percentages of the ring's box, so the arc grows with the window's zoom.
const share = (length) => `${(length / RING) * 100}%`;

// The point at `radius` from the ring's center, `angle` clockwise from its top.
const at = (radius, angle) => [share(RING / 2 + radius * Math.sin(angle)), share(RING / 2 - radius * Math.cos(angle))];
const [outer, inner, end] = [OUTER, INNER, RING_WIDTH / 2].map(share);

// The inner edge runs the other way round, which leaves the middle empty.
function wholeRing() {
  return PathBuilder.fill()
    .move_to(...at(OUTER, 0)).arc_to(outer, outer, 0, false, true, ...at(OUTER, Math.PI)).arc_to(outer, outer, 0, false, true, ...at(OUTER, 0)).close()
    .move_to(...at(INNER, 0)).arc_to(inner, inner, 0, false, false, ...at(INNER, Math.PI)).arc_to(inner, inner, 0, false, false, ...at(INNER, 0)).close()
    .build();
}

// The first `percent` of the ring, clockwise from the top, with round ends.
function arc(percent) {
  const turn = (2 * Math.PI * percent) / 100;
  const isLarge = percent > 50;
  return PathBuilder.fill()
    .move_to(...at(OUTER, 0))
    .arc_to(outer, outer, 0, isLarge, true, ...at(OUTER, turn))
    .arc_to(end, end, 0, false, true, ...at(INNER, turn))
    .arc_to(inner, inner, 0, isLarge, false, ...at(INNER, 0))
    .arc_to(end, end, 0, false, true, ...at(OUTER, 0))
    .close().build();
}

function painted(percent, color) {
  const path = percent >= 100 ? wholeRing() : arc(Math.min(percent, MOST_ARC_PERCENT));
  return globalThis.window.paint_path(path, color).absolute().top(0).left(0).size_full();
}

export function ring(colors, { name, icon, value, label, about, percent, tone }) {
  const isFilled = percent !== null && percent > 0;
  const needsColor = tone === "watch" || tone === "bad";
  return v_flex().id(`ring-${name}`).flex_1().min_w(0).items_center().tooltip(`${name}: ${about}`)
    .child(div().relative().size(RING).mb(5).flex_none()
      .child(painted(100, colors.track))
      .when(isFilled, (el) => el.child(painted(percent, colors[tone])))
      .child(h_flex().absolute().top(0).left(0).size_full().items_center().justify_center()
        .child(svg(iconFile(icon)).size(16).text_color(needsColor && !isFilled ? colors[tone] : colors.label))))
    .child(div().font_medium().text_color(tone === "unread" ? colors.quiet : colors.strong).child(value))
    .child(div().text_size(11).text_color(colors.quiet).child(label));
}

// One part of a row: words, or an icon with its number. Only the number takes the tone's color. Words alone may be cut short.
export function rowMark(colors, { text, tone, icon, value, isSlot }) {
  if (!icon) return div().min_w(0).truncate().text_color(colors[tone]).child(text);
  return h_flex().flex_none().items_center().gap(isSlot ? SLOT_ICON_GAP : READING_ICON_GAP).text_color(colors[tone])
    .child(svg(iconFile(icon)).size(ROW_ICON).flex_none().text_color(colors.quiet))
    .child(value);
}

// The project's icon, or the first letter of the name when the holder is in no project here.
function holderIcon(t, colors, { project, name }, size) {
  if (project) return projectIcon(t, project, size);
  return h_flex().size(size).flex_none().items_center().justify_center().rounded(size * 0.28).bg(colors.track)
    .text_size(size * 0.6).font_semibold().text_color(colors.label).child([...name][0].toUpperCase());
}

const square = (id) => h_flex().id(id).size(SQUARE).flex_none().items_center().justify_center().rounded(6);

export function slotLine(t, colors, { icon, label, count, holders, free }) {
  const taken = holders.map((h, i) => square(`slot-${label}-${i}`).bg(colors.taken).tooltip(h.about).child(holderIcon(t, colors, h, 16)));
  const open = Array.from({ length: free }, (_, i) => square(`free-${label}-${i}`).border(1).border_dashed().border_color(colors.outline).tooltip("Free"));
  return h_flex().h(24).gap(9).items_center()
    .child(div().size(14).flex_none().when(icon !== null, (el) => el.child(svg(iconFile(icon)).size(14).text_color(colors.quiet))))
    .child(div().flex_1().min_w(0).truncate().child(label))
    .child(h_flex().flex_none().gap(5).text_color(colors.value).children(count === null ? [...taken, ...open] : [count]));
}
