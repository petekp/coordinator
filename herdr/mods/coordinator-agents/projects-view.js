// The projects list: the sidebar's one list in a layout that gives this mod `"view": "projects"`.
// Each project is a Space. Its row opens its lead session, and the lead's coordinators sit below.
// Spaces with nothing running sit behind one line at the end. See empty-spaces.js.

import { Background, PathBuilder, div } from "gpui-kit";
import { ScrollHandle, h_flex, v_flex } from "gpui-base";
import { agents, focused, panes, props, run, spaces, terminals, theme } from "herdr";
import { besideRow, besideTile, projectCard, waitingCard } from "./project-cards.js";
import { emptyLine, emptyRow } from "./empty-spaces.js";
import { IconMenu } from "./icon-menu.js";
import { MachineStrip } from "./machine-strip.js";
import { markElement } from "./project-marks.js";
import { runJobs, startJobs } from "./project-jobs.js";
import { OtherMachines, isOnAwayMachine } from "./project-machines.js";
import { plusButton, projectRow } from "./project-row.js";
import { openTo, projectMark, rowsOf, shownRow, toggleCount, toggleEveryCount, toggleEveryProject, toggleProject, waits } from "./project-rows.js";
import { buildProjects, findNode } from "./projects.js";
import { RowDrag } from "./row-drag.js";
import { RowMenu, openRowMenu } from "./row-menu.js";
import { narrow, toggleSidebar } from "./sidebar.js";
import { ProjectMenu, SessionMenu, openProjectMenu } from "./start-menus.js";
import { programsOn } from "./start-programs.js";
import { projectIcon } from "./tile.js";

const FOLDS = "projects.folds";
const CARD_CLOSE_MS = 300;
const LIST_PADDING = 8;
const FADE_HEIGHT = 28;
const LIST_END_SPACE = FADE_HEIGHT + 12;

const MENUS = { icon: IconMenu, session: SessionMenu, project: ProjectMenu, row: RowMenu };

// The sidebar's list, or one of its popup menus when the props name one.
export function initProjects(view, cx) {
  const menu = props().menu;
  if (!menu) {
    view.projects = new ProjectsList(view, cx);
    return;
  }
  const shown = new MENUS[menu.kind](menu, cx);
  view.projects = { render: () => shown.render(theme()) };
}

// `bg` takes only a plain color, so a gradient is painted on a shape that fills its box.
const fullBox = () => PathBuilder.fill().move_to(0, 0).line_to("100%", 0).line_to("100%", "100%").line_to(0, "100%").close().build();

function savedFolds() {
  try { return new Map(JSON.parse(localStorage.getItem(FOLDS) ?? "[]")); } catch { return new Map(); }
}

// Shows a session: its pane, its tab when that holds no terminal, or its Space when that lists no tab.
// A session with no pane opens in a peek.
export function openNode(project, node) {
  if (node.pane) run("pane.focus", { pane: node.pane });
  else if (node.tab) run("tab.select", { id: node.tab });
  else if (node.terminal) run("terminal.peek", { terminal: node.terminal });
  else run("space.select", { id: project.id });
}

// `scroll_to_item` stops as soon as the whole item shows, which leaves a row at the bottom under the
// fade. The item reaches below its row by the fade's height, and the rows after it do not move.
function withFadeSpace(row) {
  return v_flex().flex_none().pb(FADE_HEIGHT).mb(-FADE_HEIGHT).child(row);
}

class ProjectsList {
  constructor(view, cx) {
    this.view = view;
    this.machines = new OtherMachines(cx);
    this.machineStrip = new MachineStrip(cx);
    this.drag = new RowDrag(this);
    programsOn(null);
    this.scroll = ScrollHandle.new();
    // Rows the person opened or folded by hand. See project-rows.js.
    this.hand = savedFolds();
    this.pointed = null;
    this.pointedCount = null;
    this.isEmptyOpen = false;
    this.keepInView = null;
    this.card = null;
    this.cardTurn = 0;
    startJobs(this, cx);
  }

  // Every Space, the empty ones too.
  readSpaces() {
    const every = agents();
    return buildProjects({ spaces: spaces(), agents: every, terminals: terminals(), panes: panes(), names: this.view.names(every) });
  }

  read() {
    return this.readSpaces().filter((p) => !p.isEmpty);
  }

  // The session on screen. A tab with several keeps the last one that had the keyboard, so its row
  // stays marked while a mod pane beside it, such as the inbox, has it.
  onScreen(projects) {
    const now = focused();
    const nodes = projects.flatMap((p) => p.nodes);
    const inTab = nodes.filter((n) => n.tab && n.tab === now?.tab);
    const active = now?.terminal && nodes.find((n) => n.terminal === now.terminal);
    const node = active || inTab.find((n) => n.id === this.viewed) || inTab[0] || projects.find((p) => p.id === now?.space)?.lead;
    this.viewed = node?.id ?? null;
    return this.viewed;
  }

  setFolds(hand) {
    if (hand === this.hand) return;
    const known = new Set(this.shownProjects.flatMap((p) => [p.id, ...p.nodes.map((n) => n.id)]));
    this.hand = new Map([...hand].filter(([key]) => known.has(key) || isOnAwayMachine(key)));
    localStorage.setItem(FOLDS, JSON.stringify([...this.hand]));
  }

  // `isEvery`, an Option-click, folds or opens every project. The clicked one stays in view.
  toggleProject(project, isEvery, cx) {
    this.setFolds(isEvery ? toggleEveryProject(this.shownProjects, project, this.hand) : toggleProject(project, this.hand));
    if (isEvery) this.keepInView = project.lead.id;
    cx.notify();
  }

  toggleCount({ project, node }, isEvery, cx) {
    this.setFolds(isEvery ? toggleEveryCount(this.shownProjects, project, node, this.hand) : toggleCount(project, node, this.hand));
    if (isEvery) this.keepInView = node.id;
    cx.notify();
  }

  toggleEmpty(cx) {
    this.isEmptyOpen = !this.isEmptyOpen;
    cx.notify();
  }

  open(project, node, cx) {
    this.card = null;
    openNode(project, node);
    cx.notify();
  }

  point(id, hovered, cx) {
    if (hovered) this.pointed = id;
    else if (this.pointed === id) this.pointed = null;
    if (!hovered && this.pointedCount === id) this.pointedCount = null;
    cx.notify();
  }

  // Which row's count the pointer is on. Its outline is smaller than the part that takes the
  // pointer, so `hover` on the outline alone would miss the edges.
  pointCount(id, hovered, cx) {
    if (hovered) this.pointedCount = id;
    else if (this.pointedCount === id) this.pointedCount = null;
    cx.notify();
  }

  // Opens a card while the pointer is on its row or on the card, and closes it a moment after.
  keepCard(key, hovered, cx) {
    if (!hovered && this.card !== key) return;
    const turn = ++this.cardTurn;
    if (hovered) this.card = key;
    else cx.timer.after(CARD_CLOSE_MS, (cx) => {
      if (turn !== this.cardTurn) return;
      this.card = null;
      cx.notify();
    });
    cx.notify();
  }

  // Going to a session by any route opens the rows that hide it and scrolls to its row.
  // `onScreen` can also be a Space with nothing running.
  followScreen(projects, onScreen, isRail) {
    if (!onScreen) return false;
    const isFirstLook = !this.followed;
    const moved = this.followed !== onScreen;
    this.followed = onScreen;
    const found = moved && !isFirstLook && !isRail && findNode(projects, onScreen);
    if (found) this.setFolds(openTo(found.project, onScreen, this.hand));
    return moved;
  }

  render() {
    const t = theme();
    const isRail = narrow();
    const every = this.readSpaces();
    const projects = every.filter((p) => !p.isEmpty);
    const empty = every.filter((p) => p.isEmpty);
    this.shownProjects = projects;
    runJobs(this, projects);
    const onScreen = this.onScreen(projects) ?? empty.find((s) => s.id === focused()?.space)?.id ?? null;
    const moved = this.followScreen(projects, onScreen, isRail);
    if (moved && empty.some((s) => s.id === onScreen)) this.isEmptyOpen = true;
    const { items, shownAt, keptAt = -1 } = isRail ? this.railItems(t, projects, onScreen) : this.listItems(t, projects, onScreen, empty);
    const scrollTo = keptAt >= 0 ? keptAt : moved ? shownAt : -1;
    if (scrollTo >= 0) {
      items[scrollTo] = withFadeSpace(items[scrollTo]);
      this.scroll.scroll_to_item(scrollTo);
    }
    this.keepInView = null;
    const machineStrip = this.machineStrip.render(t, every, isRail);
    return v_flex().size_full().min_h(0).bg(t.chrome).text_size(14)
      .child(this.header(t, isRail))
      .child(div().relative().flex_1().min_h(0)
        .child(v_flex().id("projects-list").size_full().px(LIST_PADDING).pb(LIST_END_SPACE).overflow_y_scrollbar().mode("always").track_scroll(this.scroll)
          .on_scroll_wheel((_e, cx) => cx.notify())
          .on_mouse_up("left", (_e, cx) => { this.drag.clear(); cx.notify(); })
          .on_size_change((_size, cx) => cx.notify())
          .children(items))
        .when(this.hasMoreBelow(), (el) => el.child(this.fade(t))))
      .when(Boolean(machineStrip), (el) => el.child(machineStrip))
      .when(isRail, (el) => el.child(this.widen(t)));
  }

  hasMoreBelow() {
    return this.scroll.offset().y + this.scroll.viewport_size().height < this.scroll.content_size().height - 1;
  }

  fade(t) {
    const chrome = t.chrome.slice(0, 7);
    const gradient = Background.linear_gradient(180, Background.stop(`${chrome}00`, 0), Background.stop(chrome, 1));
    return div().absolute().left(0).right(0).bottom(0).h(FADE_HEIGHT)
      .child(globalThis.window.paint_path(fullBox(), gradient).absolute().top(0).left(0).size_full());
  }

  header(t, isRail) {
    return h_flex().h(32).flex_none().items_center()
      .when(!isRail, (el) => el.pl(16).pr(10).child(div().flex_1().text_size(11.5).text_color(t.dim).child("Projects")))
      .when(isRail, (el) => el.justify_center())
      .child(plusButton(t, this, "new-project", "New project", openProjectMenu).size(26).rounded(6));
  }

  widen(t) {
    return h_flex().h(28).flex_none().items_center().justify_center()
      .child(div().id("widen").text_size(13).text_color(t.dim).cursor_pointer().hover((s) => s.text_color(t.foreground)).on_click(toggleSidebar).child("»"));
  }

  // The rows, with a gap after each project that shows more than one, and where the one on screen
  // and the one to keep in view are.
  listItems(t, projects, onScreen, empty) {
    const items = [];
    let shownAt = -1;
    let keptAt = -1;
    let isAfterOpenProject = false;
    for (const project of projects) {
      if (isAfterOpenProject) items.push(div().h(8).flex_none());
      const rows = rowsOf(project, this.hand);
      const on = shownRow(rows, onScreen);
      const kept = shownRow(rows, this.keepInView);
      for (const row of rows) {
        if (row === on) shownAt = items.length;
        if (row === kept) keptAt = items.length;
        const card = row.hidden.some(waits) ? waitingCard(row) : null;
        items.push(projectRow(t, this, row, { isOn: row === on, card, canDrag: true })
          .when(Boolean(card), (el) => el.child(besideRow(t, this, row))));
      }
      isAfterOpenProject = rows.length > 1;
    }
    if (empty.length) items.push(div().h(8).flex_none(), emptyLine(t, this, empty.length));
    for (const space of this.isEmptyOpen ? empty : []) {
      if (space.id === onScreen) shownAt = items.length;
      items.push(emptyRow(t, this, space, space.id === onScreen));
    }
    const machines = this.machines.rows(t);
    if (machines.length) items.push(div().h(8).flex_none(), ...machines);
    return { items, shownAt, keptAt };
  }

  // The narrow sidebar: each project's letter and one mark for everything in it.
  railItems(t, projects, onScreen) {
    const holdsScreen = (p) => p.nodes.some((n) => n.id === onScreen);
    const items = projects.map((project) => h_flex().id(`rail-${project.id}`).relative().h(34).flex_none().items_center().justify_center().gap(2).rounded(8)
      .cursor_pointer()
      .when(holdsScreen(project), (el) => el.bg(t.selected))
      .hover((s) => s.bg(holdsScreen(project) ? t.selected : t.hover))
      .on_hover((hovered, cx) => this.keepCard(projectCard(project), hovered, cx))
      .on_click((_e, cx) => this.open(project, project.lead, cx))
      .on_mouse_down("right", () => openRowMenu({ project, node: project.lead, depth: 0 }))
      .child(div().w(13).flex_none())
      .child(projectIcon(t, project, 20))
      .child(markElement(t, projectMark(project)))
      .child(besideTile(t, this, project, onScreen)));
    return { items: [...items, ...this.machines.railRows(t)], shownAt: projects.findIndex(holdsScreen) };
  }
}
