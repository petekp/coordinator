// A row's right-click menu in the projects list: rename, recolor, close, and "Make lead".

import { hc, openOverlay, run, setShared, shared, terminals } from "herdr";
import { COUNT, LABEL, indexOf, palette } from "./colors.js";
import { FRAME_HEIGHT, HEADING_HEIGHT, ITEM_HEIGHT, RULE_HEIGHT, SWATCH_HEIGHT, closeMenu, heading, item, menuFrame, menuIcon, rule, swatches } from "./menu-parts.js";
import { canLead } from "./projects.js";
import { PALETTE } from "./tile.js";

const WIDTH = 220;
const SWATCHES_ACROSS = 6;

const colorsHeight = (count) => HEADING_HEIGHT + Math.ceil(count / SWATCHES_ACROSS) * SWATCH_HEIGHT + RULE_HEIGHT;

// `isLead`: the row stands for its project, not for a session.
export function openRowMenu({ project, node, depth }) {
  const isLead = depth === 0;
  if (!isLead && !node.tab) return;
  const sharesTab = project.nodes.filter((n) => n.tab === node.tab).length > 1;
  const terminal = node.kind === "shell" ? null : node.terminal;
  const mayLead = canLead(project, node.id);
  const hasExtraItem = isLead ? !project.named : mayLead;
  const colors = isLead ? PALETTE.length : terminal ? COUNT : 0;
  openOverlay({
    mod: "coordinator-agents", kind: "popup", at: "pointer", width: WIDTH,
    height: FRAME_HEIGHT + (hasExtraItem ? 3 : 2) * ITEM_HEIGHT + (colors ? colorsHeight(colors) : 0),
    props: { view: "projects", menu: {
      kind: "row", isLead, space: project.id, name: project.name, isNamed: project.named, tab: node.tab, pane: node.pane,
      terminal, sharesTab, canLead: mayLead,
    } },
  });
}

export class RowMenu {
  constructor(menu) {
    this.menu = menu;
  }

  render(t) {
    return menuFrame(t, this.menu.isLead ? this.projectItems(t) : this.sessionItems(t));
  }

  command(t, id, icon, label, command, args) {
    return item(t, { id, icon: menuIcon(t, icon), label, click: () => { closeMenu(); run(command, args); } });
  }

  projectItems(t) {
    const { space, name, isNamed } = this.menu;
    const colors = shared("space.colors") ?? {};
    return [
      this.command(t, "rename", "square-pen", "Rename project", "space.rename", { id: space }),
      ...(isNamed ? [] : [this.command(t, "keep-name", "check", `Keep the name ${name}`, "space.rename", { id: space, name })]),
      heading(t, "Color"),
      swatches(t, PALETTE.map((key) => t[key].slice(0, 7)), PALETTE.indexOf(colors[space]), (i) => setShared("space.colors", { ...shared("space.colors"), [space]: PALETTE[i] })),
      rule(t),
      this.command(t, "close", "x", "Close project", "space.close", { id: space }),
    ];
  }

  // A tab split into several sessions renames and closes only the pane of the row.
  sessionItems(t) {
    const { tab, pane, terminal, sharesTab } = this.menu;
    const color = indexOf(terminals().find((x) => x.address === terminal)?.labels?.[LABEL]);
    return [
      sharesTab
        ? this.command(t, "rename", "square-pen", "Rename", "pane.rename", { pane })
        : this.command(t, "rename", "square-pen", "Rename", "tab.rename", { id: tab }),
      ...(this.menu.canLead ? [this.command(t, "make-lead", "layers", "Make lead", "tab.move", { id: tab, index: 1 })] : []),
      ...(terminal ? [heading(t, "Color"), swatches(t, palette(t), color, (i) => hc(["label", terminal, `${LABEL}=${i}`])), rule(t)] : []),
      sharesTab
        ? this.command(t, "close", "x", "Close", "pane.close", { pane })
        : this.command(t, "close", "x", "Close", "tab.close", { id: tab }),
    ];
  }
}
