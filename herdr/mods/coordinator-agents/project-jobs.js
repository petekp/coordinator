// The work the projects list does out of sight, because the layout has no other list to do it:
// naming tabs that scripts open, giving sessions and projects their colors, publishing the order
// `agent.next` follows, and answering the keys bound to this mod.

import { agents, focused, nextCommand, setAgentOrder, setShared, shared, spaces, terminals } from "herdr";
import { drawNewProjects } from "./new-project-icon.js";
import { IconJobs } from "./project-icons.js";
import { isOnAwayMachine } from "./project-machines.js";
import { projectBeside, rowAt, sessionOrder } from "./project-rows.js";
import { toggleSidebar } from "./sidebar.js";
import { openProjectMenu } from "./start-menus.js";
import { RETRY_MS, tabRequestRetryDue } from "./tab-requests.js";
import { PALETTE } from "./tile.js";

const HOME_SPACE = "~";
// Where the plus beside "Projects" sits, for a menu opened from the keyboard.
const NEW_PROJECT_Y = 62;

// Each new Space takes the color fewest have. A closed one's color is dropped, and one on a
// machine that is away keeps it.
function colorSpaces() {
  const all = spaces();
  const saved = shared("space.colors") ?? {};
  const ids = new Set(all.map((s) => s.id));
  const isGone = (id) => !ids.has(id) && !isOnAwayMachine(id);
  const colors = Object.fromEntries(Object.entries(saved).filter(([id]) => !isGone(id)));
  const uses = (color) => Object.values(colors).filter((c) => c === color).length;
  const uncolored = all.filter((s) => !colors[s.id] && s.name !== HOME_SPACE);
  for (const s of uncolored) colors[s.id] = PALETTE.reduce((best, color) => (uses(color) < uses(best) ? color : best));
  if (uncolored.length || Object.keys(saved).some(isGone)) setShared("space.colors", colors);
}

export function startJobs(list, cx) {
  const { view } = list;
  view.pendingColors = new Map();
  view.sentTabRequestSteps = new Map();
  list.icons = new IconJobs(cx);
  cx.timer.every(RETRY_MS / 3, (cx) => {
    if (tabRequestRetryDue(view.sentTabRequestSteps, Date.now())) cx.notify();
  });
  cx.spawn(async (cx) => {
    for (;;) {
      answerKey(list, await nextCommand(), cx);
    }
  });
}

export function runJobs(list, projects) {
  drawNewProjects();
  list.icons.run();
  list.view.applyTabRequests(terminals());
  list.view.ensureColors(agents());
  colorSpaces();
  setAgentOrder(sessionOrder(projects));
}

function answerKey(list, command, cx) {
  const projects = list.read();
  const onScreen = projects.find((p) => p.id === focused()?.space);
  const openLead = (project) => { if (project) list.open(project, project.lead, cx); };
  if (command === "new-project") {
    openProjectMenu(NEW_PROJECT_Y);
    return;
  }
  if (command === "fold-sidebar") {
    toggleSidebar();
    return;
  }
  if (command === "project-next" || command === "project-prev") {
    openLead(projectBeside(projects, onScreen?.id, command === "project-next" ? 1 : -1));
    return;
  }
  const [, kind, digit] = /^(project|row)-([1-9])$/.exec(command) ?? [];
  if (kind === "project") openLead(projects[digit - 1]);
  if (kind === "row" && onScreen) {
    const node = rowAt(onScreen, list.hand, Number(digit));
    if (node) list.open(onScreen, node, cx);
  }
}
