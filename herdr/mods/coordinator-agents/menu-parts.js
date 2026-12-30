// The pieces of the projects list's popup menus.

import { div, svg } from "gpui-kit";
import { Input, h_flex, v_flex } from "gpui-base";
import { closeOverlay, props } from "herdr";

export const ITEM_HEIGHT = 31;
export const HEADING_HEIGHT = 25;
export const FIELD_HEIGHT = 39;
export const RULE_HEIGHT = 9;
// One line of color swatches and the space below it.
export const SWATCH_HEIGHT = 32;
// Each line of a note, and the space around the note.
export const NOTE_LINE_HEIGHT = 15;
export const NOTE_PADDING = 9;
// The menu's padding and its border.
export const FRAME_HEIGHT = 12;

export const closeMenu = () => closeOverlay(props().overlay);

export const menuFrame = (t, children) => v_flex().w_full().p(5).bg(t.popover).text_size(12.8).text_color(t.foreground).children(children);

export const heading = (t, text) => div().px(8).pt(4).pb(6).text_size(11).text_color(t.dim).truncate().child(text);

export const note = (t, text) => div().px(8).pt(1).pb(8).flex_none().text_size(11).line_height(`${NOTE_LINE_HEIGHT}px`).text_color(t.dim).child(text);

export const rule = (t) => div().mx(3).my(4).h(1).bg(t.border);

export const field = (t, input) => h_flex().h(30).mx(3).mt(3).mb(6).px(8).flex_none().items_center().rounded(7).border(1).border_color(t.input).bg(t.chrome)
  .child(Input.new(input).flex_1().h_full().text_size(12.8).text_color(t.foreground));

export const menuIcon = (t, name) => svg(`mods/workspace-chrome/${name}.svg`).size(14).flex_none().text_color(t.muted);

export const item = (t, { id, icon, label, isChosen = false, click }) => h_flex().id(id).h(ITEM_HEIGHT).px(8).gap(9).rounded(7).flex_none().items_center()
  .cursor_pointer().hover((s) => s.bg(t.hover)).on_click(click)
  .child(h_flex().w(16).flex_none().justify_center().child(icon))
  .child(div().flex_1().min_w(0).truncate().child(label))
  .when(isChosen, (el) => el.child(menuIcon(t, "check")));

export const swatches = (t, colors, chosen, pick) => h_flex().px(8).pb(5).gap(8).flex_wrap().children(colors.map((color, i) => div()
  .id(`color-${i}`).size(24).rounded(6).bg(color).cursor_pointer().border(2).border_color(i === chosen ? t.foreground : color)
  .on_click(() => { pick(i); closeMenu(); })));
