// A row's right-click menu in the projects list: rename, recolor, close, "Make lead" and "Copy session reference".

import { hc, home, notify, openOverlay, panes, run, setShared, shared, terminals } from "herdr";
import { openIconMenu } from "./icon-menu.js";
import { COUNT, LABEL, indexOf, palette } from "./colors.js";
import { FRAME_HEIGHT, HEADING_HEIGHT, ITEM_HEIGHT, RULE_HEIGHT, SWATCH_HEIGHT, closeMenu, heading, item, menuFrame, menuIcon, rule, swatches } from "./menu-parts.js";
import { canLead } from "./projects.js";
import { sessionReference } from "./session-reference.js";
import { PALETTE } from "./tile.js";

const WIDTH = 220;
const SWATCHES_ACROSS = 6;
// Host names by machine name, which the coordinator-pane mod looks up.
const HOSTS_KEY = "coordinator.machine-hosts";
const THIS_COMPUTER = "";

const colorsHeight = (count) => HEADING_HEIGHT + Math.ceil(count / SWATCHES_ACROSS) * SWATCH_HEIGHT + RULE_HEIGHT;

// `isLead`: the row stands for its project. When the project holds more, the menu also has
// the lead session's own items.
export function openRowMenu({ project, node, depth }) {
  const isLead = depth === 0;
  if (!isLead && !node.tab) return;
  const terminal = node.kind === "shell" ? null : node.terminal;
  const mayLead = canLead(project, node.id);
  const hasExtraItem = isLead ? !project.named : mayLead;
  const hasLeadItems = isLead && Boolean(node.tab) && project.nodes.length > 1;
  const colors = isLead ? PALETTE.length : terminal ? COUNT : 0;
  openOverlay({
    mod: "coordinator-agents", kind: "popup", at: "pointer", width: WIDTH,
    height: FRAME_HEIGHT + (2 + (hasExtraItem ? 1 : 0) + (isLead ? 1 : 0) + (terminal ? 1 : 0)) * ITEM_HEIGHT + (colors ? colorsHeight(colors) : 0)
      + (hasLeadItems ? HEADING_HEIGHT + 2 * ITEM_HEIGHT + RULE_HEIGHT : 0),
    props: { view: "projects", menu: {
      kind: "row", isLead, space: project.id, name: project.name, isNamed: project.named, tab: node.tab, pane: node.pane,
      terminal, session: node.name, hasLeadItems, canLead: mayLead,
    } },
  });
}

// Reads the tab when an item is clicked, since panes can open and close while the menu is up.
// Null when the session's pane is gone.
function placeNow({ tab, pane }) {
  if (!pane) return { tab, terminals: [] };
  const now = panes().find((p) => p.pane === pane);
  return now ? { tab: now.tab, terminals: panes().filter((p) => p.tab === now.tab && p.terminal) } : null;
}

// The list shows the pane's name for a session that shares its tab with others, else the tab's.
function renameSession(menu) {
  const place = placeNow(menu);
  if (!place) return;
  const hasOtherSessions = place.terminals.filter((p) => p.program?.agent).length > 1;
  if (hasOtherSessions) run("pane.rename", { pane: menu.pane });
  else run("tab.rename", { id: place.tab });
}

// Closes the tab only when the session is alone in it, so a shell split beside it stays open.
function closeSession(menu) {
  const place = placeNow(menu);
  if (!place) return;
  const isSession = Boolean(menu.terminal);
  if (isSession && place.terminals.length > 1) run("pane.close", { pane: menu.pane });
  else run("tab.close", { id: place.tab });
}

export class RowMenu {
  constructor(menu) {
    this.menu = menu;
  }

  render(t) {
    return menuFrame(t, this.menu.isLead ? this.projectItems(t) : this.sessionItems(t));
  }

  action(t, id, icon, label, act) {
    return item(t, { id, icon: menuIcon(t, icon), label, click: () => { closeMenu(); act(); } });
  }

  copyItems(t) {
    if (!this.menu.terminal) return [];
    const copy = (_e, cx) => {
      const { session, terminal, name: project } = this.menu;
      const folder = panes().find((p) => p.terminal === terminal)?.cwd;
      const host = shared(HOSTS_KEY)?.[THIS_COMPUTER];
      cx.write_to_clipboard(sessionReference({ session, terminal, project, folder, home: home(), host }));
      closeMenu();
      notify({ title: "Copied", body: `Paste it into another agent to point it at ${session}.` });
    };
    return [item(t, { id: "copy-session-reference", icon: menuIcon(t, "terminal"), label: "Copy session reference", click: copy })];
  }

  command(t, id, icon, label, command, args) {
    return this.action(t, id, icon, label, () => run(command, args));
  }

  projectItems(t) {
    const { space, name, isNamed, session, hasLeadItems } = this.menu;
    const colors = shared("space.colors") ?? {};
    return [
      this.command(t, "rename", "square-pen", "Rename project", "space.rename", { id: space }),
      ...(isNamed ? [] : [this.command(t, "keep-name", "check", `Keep the name ${name}`, "space.rename", { id: space, name })]),
      this.action(t, "icon", "square", "Icon…", () => openIconMenu({ space, name })),
      ...(hasLeadItems ? [] : this.copyItems(t)),
      heading(t, "Color"),
      swatches(t, PALETTE.map((key) => t[key].slice(0, 7)), PALETTE.indexOf(colors[space]), (i) => setShared("space.colors", { ...shared("space.colors"), [space]: PALETTE[i] })),
      rule(t),
      ...(hasLeadItems ? [
        heading(t, session),
        this.action(t, "rename-session", "square-pen", "Rename session", () => renameSession(this.menu)),
        ...this.copyItems(t),
        this.action(t, "close-session", "x", "Close session", () => closeSession(this.menu)),
        rule(t),
      ] : []),
      this.command(t, "close", "x", "Close project", "space.close", { id: space }),
    ];
  }

  sessionItems(t) {
    const { tab, terminal } = this.menu;
    const color = indexOf(terminals().find((x) => x.address === terminal)?.labels?.[LABEL]);
    return [
      this.action(t, "rename", "square-pen", "Rename", () => renameSession(this.menu)),
      ...this.copyItems(t),
      ...(this.menu.canLead ? [this.command(t, "make-lead", "layers", "Make lead", "tab.move", { id: tab, index: 1 })] : []),
      ...(terminal ? [heading(t, "Color"), swatches(t, palette(t), color, (i) => hc(["label", terminal, `${LABEL}=${i}`])), rule(t)] : []),
      this.action(t, "close", "x", "Close", () => closeSession(this.menu)),
    ];
  }
}
