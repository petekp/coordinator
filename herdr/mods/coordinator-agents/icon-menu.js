// The menu that gives a project its own icon: what the icon shows, and a logo for it to follow.

import { InputState } from "gpui-base";
import { openOverlay } from "herdr";
import { findIconDrawers, iconDrawers, readersOf, scriptNames } from "./icon-programs.js";
import { FIELD_HEIGHT, FRAME_HEIGHT, HEADING_HEIGHT, ITEM_HEIGHT, NOTE_LINE_HEIGHT, NOTE_PADDING, RULE_HEIGHT, closeMenu, field, heading, item, menuFrame, menuIcon, note, rule } from "./menu-parts.js";
import { askForLogo, askToDraw, askToRemove, iconOf } from "./project-icons.js";

const WIDTH = 280;
const NOTE_HEIGHT = 2 * NOTE_LINE_HEIGHT + NOTE_PADDING;

const popup = (menu) => ({
  mod: "coordinator-agents", kind: "popup", at: "pointer", width: WIDTH,
  height: FRAME_HEIGHT + HEADING_HEIGHT + FIELD_HEIGHT + 2 * ITEM_HEIGHT + NOTE_HEIGHT + (menu.hasIcon ? RULE_HEIGHT + ITEM_HEIGHT : 0),
  props: { view: "projects", menu },
});

export function openIconMenu({ space, name }) {
  const now = iconOf(space);
  openOverlay(popup({ kind: "icon", space, name, subject: now?.subject ?? "", logo: now?.logo ?? null, drawers: iconDrawers(), hasIcon: Boolean(now) }));
}

const fileName = (path) => path.split("/").pop();

export class IconMenu {
  constructor(menu, cx) {
    this.menu = menu;
    this.subject = InputState.new({ value: menu.subject, placeholder: "What it shows, such as a red kite" });
    this.subject.focus();
    cx.timer.after(600, () => this.subject.focus());
    cx.spawn(async (cx) => {
      const found = await findIconDrawers();
      if (!found.length) return;
      this.menu = { ...this.menu, drawers: found };
      cx.notify();
    });
  }

  draw() {
    const subject = this.subject.value().trim();
    if (!subject) return;
    askToDraw(this.menu.space, { subject, logo: this.menu.logo, programs: scriptNames(this.menu.drawers) });
    closeMenu();
  }

  remove() {
    askToRemove(this.menu.space);
    closeMenu();
  }

  // The list opens the file picker and then this menu again, with what was typed.
  pickLogo() {
    askForLogo(popup({ ...this.menu, subject: this.subject.value() }));
    closeMenu();
  }

  render(t) {
    const { name, logo, drawers, hasIcon } = this.menu;
    return menuFrame(t, [
      heading(t, `Icon for ${name}`),
      field(t, this.subject),
      item(t, { id: "icon-logo", icon: menuIcon(t, "file-text"), label: logo ? `Follows ${fileName(logo)}` : "Follow a logo…", isChosen: Boolean(logo), click: () => this.pickLogo() }),
      item(t, { id: "icon-draw", icon: menuIcon(t, "check"), label: hasIcon ? "Draw it again" : "Draw it", click: () => this.draw() }),
      note(t, drawers.length ? `Sent to ${readersOf(drawers)}. About a minute.` : "Drawing needs agy, Codex or Claude Code on this computer."),
      ...(hasIcon ? [rule(t), item(t, { id: "icon-remove", icon: menuIcon(t, "x"), label: "Remove icon", click: () => this.remove() })] : []),
    ]);
  }
}
