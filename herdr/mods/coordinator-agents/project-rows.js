// What the projects list shows of each project: folding, marks, and what the number keys open.
// Pure: `hand` is what the person folded by hand, a map from a row's fold key to true (every
// child shown) or false (none shown).

import { areInOneGroup, below, canLead, canSwap, pathTo } from "./projects.js";

export { below };

// A project keeps its fold when its lead changes.
export const foldKey = (project, node) => (node === project.lead ? project.id : node.id);

const isCoordinator = (node) => node.kind === "coordinator";
const shownByDefault = (project, node) => (node === project.lead ? node.kids.filter(isCoordinator) : []);

export function shownKids(project, node, hand) {
  const choice = hand.get(foldKey(project, node));
  if (choice === true) return node.kids;
  if (choice === false) return [];
  return shownByDefault(project, node);
}

// A project's rows, top to bottom, its lead first. `hidden` holds every session a row keeps out of
// sight, at any depth, and `count` how many of its own children it hides. `extra` is how many it
// shows beyond its default, which a click on its count puts away again.
// `isLined`: the row hangs on a tree line. `isLastLined`: the line ends there.
export function rowsOf(project, hand) {
  const rows = [];
  const add = (node, depth, isLastLined) => {
    const kids = shownKids(project, node, hand);
    const usual = shownByDefault(project, node);
    const away = node.kids.filter((k) => !kids.includes(k));
    rows.push({
      node, project, depth, kids, count: away.length, extra: kids.filter((k) => !usual.includes(k)).length,
      hidden: away.flatMap((k) => [k, ...below(k)]),
      isLined: depth > 0 && !isCoordinator(node), isLastLined,
    });
    const lastLined = kids.findLast((k) => !isCoordinator(k));
    for (const kid of kids) add(kid, depth + 1, kid === lastLined);
  };
  add(project.lead, 0, false);
  return rows;
}

function withFold(hand, key, choice) {
  const next = new Map(hand);
  if (choice === null) next.delete(key);
  else next.set(key, choice);
  return next;
}

const isOpen = (project, hand) => shownKids(project, project.lead, hand).length > 0;
const hidesSome = (project, node, hand) => shownKids(project, node, hand).length < node.kids.length;

// The project's tile folds everything away, then goes back to what shows by default.
export function toggleProject(project, hand) {
  const hasDefault = shownByDefault(project, project.lead).length > 0;
  return withFold(hand, project.id, isOpen(project, hand) ? false : hasDefault ? null : true);
}

// A row's count shows every child, then goes back to what shows by default.
export function toggleCount(project, node, hand) {
  return withFold(hand, foldKey(project, node), hidesSome(project, node, hand) ? true : null);
}

// Folds or opens every project, to match the one clicked.
export function toggleEveryProject(projects, clicked, hand) {
  const wasOpen = isOpen(clicked, hand);
  return projects.filter((p) => p.lead.kids.length > 0 && isOpen(p, hand) === wasOpen)
    .reduce((next, p) => toggleProject(p, next), hand);
}

// Opens or puts away the children behind every row's count, to match the one clicked.
export function toggleEveryCount(projects, project, node, hand) {
  const didHide = hidesSome(project, node, hand);
  return projects.flatMap((p) => p.nodes.map((n) => [p, n]))
    .filter(([p, n]) => n.kids.length > 0 && hidesSome(p, n, hand) === didHide)
    .reduce((next, [p, n]) => toggleCount(p, n, next), hand);
}

// Opens every row that hides the session. They stay open.
export function openTo(project, id, hand) {
  const path = pathTo(project, id);
  if (!path) return hand;
  const steps = [...path, project.nodes.find((n) => n.id === id)];
  return path.reduce((opened, node, i) => (shownKids(project, node, opened).includes(steps[i + 1])
    ? opened
    : withFold(opened, foldKey(project, node), true)), hand);
}

// The row to mark as on screen: the session's own, or the one that hides it.
export function shownRow(rows, id) {
  return rows.find((r) => r.node.id === id) ?? rows.find((r) => r.hidden.some((n) => n.id === id)) ?? null;
}

// Where a dragged row lands when it is dropped on another, or null where it can't go. `over` is
// the row to draw the line on: `isAfter` puts it below that row, else above.
// A drop never changes which session leads. "Make lead" does that.
export function dropPlace(from, to, hand) {
  if (from.node.id === to.node.id) return null;
  const isProject = from.depth === 0;
  const target = isProject ? to.project : to.node;
  if (isProject ? !canSwap(from.project, to.project) : !canSwapSessions(from, to)) return null;
  const isAfter = isProject ? target.index > from.project.index : target.tabIndex > from.node.tabIndex;
  const rows = rowsOf(to.project, hand);
  const first = rows.findIndex((r) => r.node === (isProject ? to.project.lead : to.node));
  const next = rows.findIndex((r, i) => i > first && r.depth <= rows[first].depth);
  const last = next < 0 ? rows.length - 1 : next - 1;
  return {
    over: rows[isAfter ? last : first].node.id,
    isAfter,
    command: isProject ? "space.move" : "tab.move",
    args: isProject ? { id: from.project.id, index: target.index } : { id: from.node.tab, index: target.tabIndex },
  };
}

function canSwapSessions(from, to) {
  if (from.project.id !== to.project.id) return false;
  const parentId = (row) => pathTo(row.project, row.node.id)?.at(-1)?.id;
  const areSiblings = to.depth > 0 && parentId(from) === parentId(to) && areInOneGroup(from.node, to.node);
  const haveOwnTabs = Boolean(from.node.tab && to.node.tab) && from.node.tab !== to.node.tab;
  const wouldLead = to.node.tabIndex < to.project.lead.tabIndex && canLead(from.project, from.node.id);
  return areSiblings && haveOwnTabs && !wouldLead;
}

export const waits = (node) => node.needs > 0 || node.status === "blocked" || Boolean(node.stop);
const works = (node) => node.status === "working";

function ownMark(node, isLead) {
  if (node.status === "blocked") return "waiting";
  if (works(node)) return "working";
  if (node.needs > 0 && (isLead || isCoordinator(node))) return "waiting";
  return node.status === "done" ? "done" : "rest";
}

// A row's mark: "waiting", "working", "done" or "rest". A hidden session that waits comes first.
// A row at rest shows the work below it: all of it for the lead, only the hidden part for the rest.
export function rowMark(node, isLead, hidden) {
  if (hidden.some(waits)) return "waiting";
  const own = ownMark(node, isLead);
  const isResting = own === "done" || own === "rest";
  return isResting && (isLead ? below(node) : hidden).some(works) ? "working" : own;
}

// The marks inside a folded project's tile, one for each coordinator. Empty when it has none.
export const tileMarks = (project) => project.lead.kids.filter(isCoordinator)
  .map((k) => ([k, ...below(k)].some(waits) ? "waiting" : rowMark(k, false, below(k))));

// The one mark the narrow sidebar gives a project.
export const projectMark = (project) => ([project.lead, ...below(project.lead)].some(waits)
  ? "waiting"
  : rowMark(project.lead, true, below(project.lead)));

// The questions a row's number counts: its own and those of the sessions it hides.
export const questions = (row) => row.hidden.reduce((sum, n) => sum + n.needs, row.node.needs);

// The Nth row under a project, counting from 1. Its lead has the project's own key.
export const rowAt = (project, hand, n) => rowsOf(project, hand)[n]?.node ?? null;

// The project `by` places after the one on screen, going round at the ends.
export function projectBeside(projects, id, by) {
  if (!projects.length) return null;
  const at = projects.findIndex((p) => p.id === id);
  const from = at < 0 && by > 0 ? -1 : Math.max(at, 0);
  return projects[(from + by + projects.length) % projects.length];
}

// Every running session in the order the list has them, hidden ones too.
export const sessionOrder = (projects) => projects.flatMap((p) => [p.lead, ...below(p.lead)])
  .filter((n) => n.pane && (n.kind === "coordinator" || n.kind === "session"))
  .map((n) => n.id);
