// The projects list's two menus that start something: a session or shell in a project, and a
// new project. Each opens beside the sidebar, next to the plus that was pressed.

import { InputState } from "gpui-base";
import { div } from "gpui-kit";
import { closeOverlay, machines, notify, openOverlay, props, run } from "herdr";
import { icon } from "./icon.js";
import { NOTHING_SENT, PRIVATE_FOLDER, iconDrawers, newProjectNote, scriptNames } from "./icon-programs.js";
import { FIELD_HEIGHT, FRAME_HEIGHT, HEADING_HEIGHT, ITEM_HEIGHT, NOTE_LINE_HEIGHT, NOTE_PADDING, RULE_HEIGHT, closeMenu, field, heading, item, menuFrame, menuIcon, note, rule } from "./menu-parts.js";
import { expectProject, setWantsIcon, wantsIcon } from "./new-project-icon.js";
import { isPrivate } from "./private-folders.js";
import { sidebarWidth } from "./sidebar.js";
import { folderOn, knownProgramsOn, programsOn } from "./start-programs.js";

const WIDTH = 220;
const NEW_PROJECT_FOLDER = "~/Code";
const MOST_PROGRAMS = 8;
// About how many characters of the note under "Draw an icon" fit on a line.
const NOTE_LINE_LENGTH = 33;
// From the sidebar's edge to the menu, and from the middle of the plus up to the menu's top.
const MENU_GAP = 4;
const ABOVE_PLUS = 14;

const readyMachines = () => machines().filter((m) => m.layout === "ready").map((m) => m.name);
const programsHeight = (programs) => Math.max(programs.length, 1) * ITEM_HEIGHT;

function openBeside(y, height, menu) {
  openOverlay({
    mod: "coordinator-agents", kind: "popup", at: { x: sidebarWidth() + MENU_GAP, y: Math.max(8, y - ABOVE_PLUS) },
    width: WIDTH, height, props: { view: "projects", menu },
  });
}

// `y`: how far down the window the plus is.
export async function openSessionMenu(project, y) {
  const programs = knownProgramsOn(project.machine).length ? knownProgramsOn(project.machine) : await programsOn(project.machine);
  const shells = project.nodes.filter((n) => n.kind === "shell" && n.pane).map((n) => ({ name: n.name, pane: n.pane }));
  const height = FRAME_HEIGHT + 2 * HEADING_HEIGHT + FIELD_HEIGHT + RULE_HEIGHT + programsHeight(programs) + (shells.length + 1) * ITEM_HEIGHT;
  openBeside(y, height, { kind: "session", space: project.id, name: project.name, folder: project.folder, programs, shells });
}

export async function openProjectMenu(y) {
  const programs = knownProgramsOn(null).length ? knownProgramsOn(null) : await programsOn(null);
  const names = readyMachines();
  const hasOtherMachines = names.some(Boolean);
  const drawers = iconDrawers();
  const iconHeight = drawers.length ? RULE_HEIGHT + ITEM_HEIGHT + Math.ceil(newProjectNote(drawers, true).length / NOTE_LINE_LENGTH) * NOTE_LINE_HEIGHT + NOTE_PADDING : 0;
  const height = FRAME_HEIGHT + 3 * HEADING_HEIGHT + 2 * FIELD_HEIGHT + iconHeight + Math.max(programsHeight(programs), hasOtherMachines ? MOST_PROGRAMS * ITEM_HEIGHT : 0)
    + (hasOtherMachines ? HEADING_HEIGHT + names.length * ITEM_HEIGHT : 0);
  openBeside(y, height, { kind: "project", programs, drawers });
}

function focusWhenShown(input, cx) {
  input.focus();
  cx.timer.after(600, () => input.focus());
}

const programItems = (t, programs, start) => (programs.length
  ? programs.map((p) => item(t, { id: `start-${p.key}`, icon: icon(p, 16, t.muted) ?? div().size(16), label: p.name, click: () => start(p) }))
  : [div().px(8).pb(6).text_size(12).text_color(t.dim).child("No agent programs found.")]);

export class SessionMenu {
  constructor(menu, cx) {
    this.menu = menu;
    this.name = InputState.new({ placeholder: "Name (optional)" });
    focusWhenShown(this.name, cx);
  }

  start(program) {
    const { space, folder } = this.menu;
    run("tab.new", { name: this.name.value().trim() || undefined, space, folder: folder || undefined, argv: program?.run });
    closeMenu();
  }

  render(t) {
    const { name, programs, shells } = this.menu;
    return menuFrame(t, [
      heading(t, `New session in ${name}`),
      field(t, this.name),
      ...programItems(t, programs, (p) => this.start(p)),
      rule(t),
      heading(t, "Shells"),
      ...shells.map((s) => item(t, { id: `shell-${s.pane}`, icon: menuIcon(t, "terminal"), label: s.name, click: () => { run("pane.focus", { pane: s.pane }); closeMenu(); } })),
      item(t, { id: "new-shell", icon: menuIcon(t, "plus"), label: "New shell", click: () => this.start(null) }),
    ]);
  }
}

export class ProjectMenu {
  constructor(menu, cx) {
    this.programs = menu.programs;
    this.drawers = menu.drawers;
    this.machine = null;
    this.name = InputState.new({ placeholder: "Name" });
    this.folder = InputState.new({ value: NEW_PROJECT_FOLDER });
    // Why this folder's project sends nothing, or null.
    this.whyNothing = null;
    this.folder.on("change", (_e, cx) => this.checkFolder(cx));
    this.checkFolder(cx);
    focusWhenShown(this.name, cx);
  }

  // For the line under "Draw an icon", which `start` keeps to. The folder is checked again before anything is sent.
  checkFolder(cx) {
    const { machine } = this;
    const folder = this.folder.value();
    cx.spawn(async (cx) => {
      const whyNothing = await isPrivate(machine, [folder.trim()]).then((is) => (is ? PRIVATE_FOLDER : null), () => NOTHING_SENT);
      const isCurrent = machine === this.machine && folder === this.folder.value();
      if (!isCurrent) return;
      this.whyNothing = whyNothing;
      cx.notify();
    });
  }

  choose(machine, cx) {
    this.machine = machine;
    this.checkFolder(cx);
    cx.spawn(async (cx) => {
      const programs = await programsOn(machine);
      if (this.machine !== machine) return;
      this.programs = programs;
      cx.notify();
    });
    cx.notify();
  }

  // The name is always given, so the project does not take a new name when its folder changes.
  async start(program) {
    if (this.isStarting) return;
    this.isStarting = true;
    const typed = this.name.value().trim();
    const name = typed || "New project";
    const { machine } = this;
    const { overlay } = props();
    try {
      const folder = await folderOn(machine, this.folder.value());
      if (wantsIcon() && this.drawers.length && !this.whyNothing) expectProject({ shownName: name, name: typed, folder, machine, programs: scriptNames(this.drawers) });
      run("space.new", { name, folder: folder || undefined, tab: name, argv: program.run, machine: machine ?? "" });
      closeOverlay(overlay);
    } catch (e) {
      this.isStarting = false;
      notify({ title: "The project didn't start", body: String(e.message ?? e), level: "error" });
    }
  }

  iconItems(t) {
    if (!this.drawers.length) return [];
    const isOnThisComputer = !this.machine;
    const isChosen = wantsIcon();
    const sent = this.whyNothing ?? newProjectNote(this.drawers, isOnThisComputer);
    return [
      rule(t),
      item(t, { id: "draw-icon", icon: menuIcon(t, "square-pen"), label: "Draw an icon", isChosen, click: (_e, cx) => { setWantsIcon(!isChosen); cx.notify(); } }),
      note(t, isChosen ? sent : NOTHING_SENT),
    ];
  }

  render(t) {
    const names = readyMachines();
    const machineItems = names.some(Boolean) ? [heading(t, "Machine"), ...names.map((machine) => item(t, {
      id: `on-${machine ?? "local"}`, icon: menuIcon(t, machine ? "server" : "monitor"), label: machine ?? "This computer",
      isChosen: machine === this.machine, click: (_e, cx) => this.choose(machine, cx),
    }))] : [];
    return menuFrame(t, [
      heading(t, "New project"),
      field(t, this.name),
      heading(t, "Folder"),
      field(t, this.folder),
      ...machineItems,
      ...this.iconItems(t),
      heading(t, "Start its lead session with"),
      ...programItems(t, this.programs, (p) => this.start(p)),
    ]);
  }
}
