// Works out the projects from live data. A project is one Space: its lead session, and the
// sessions and shells under the lead. Pure: it reads nothing from the app itself.

import { resolvedParents, subRowName } from "./grouping.js";
import { leadPanes, tabLabel } from "./tab-names.js";
import { agentsWithWaitingAsIdle, waitingAsIdle } from "./waiting.js";

const isCoordinatorLabel = (labels) => labels?.["fleet.role"] === "coordinator";

// The inbox writes a count as its label's text. A label that holds other text still counts as one.
function countOf(label) {
  if (!label) return 0;
  const count = Number.parseInt(label, 10);
  return Number.isNaN(count) ? 1 : count;
}

function statusOf(raw) {
  if (raw === "error") return "blocked";
  return raw === "working" || raw === "blocked" || raw === "done" ? raw : "rest";
}

function makeNode(fields) {
  const labels = fields.labels ?? {};
  return {
    tab: null, tabIndex: Infinity, pane: null, terminal: null, program: null,
    ...fields,
    status: statusOf(fields.status),
    hasError: fields.status === "error",
    labels,
    needs: countOf(labels["inbox.needs-you"]),
    findings: countOf(labels["inbox.findings"]),
    prs: countOf(labels["inbox.prs"]),
    stop: labels["inbox.stop"] ?? null,
    kids: [],
  };
}

// The name someone gave a session: its tab's, or its pane's when the tab holds several sessions.
function givenName(tab, pane, program, hasTabToItself) {
  if (!hasTabToItself) return pane?.name;
  return tab.named && tab.name !== program?.name ? tab.name : null;
}

// One row for each agent in a pane of the Space, and one for each tab that holds no agent.
// Together they reach every tab of the Space.
function nodesInTabs(space, { agentsByTab, panesByTab, leads, terminalOf, names }) {
  return space.tabs.flatMap((tab) => {
    const place = { tab: tab.id, tabIndex: tab.index };
    const lead = leads.get(tab.id);
    const inPanes = panesByTab.get(tab.id) ?? [];
    const running = (agentsByTab.get(tab.id) ?? []).filter((a) => !a.program?.shell);
    // An agent that has not reported a status yet is missing from agents().
    const silent = inPanes.filter((p) => p.terminal && p.program?.agent && !running.some((a) => a.address === p.terminal))
      .map((p) => ({ address: p.terminal, pane: p.pane, program: p.program, status: "idle" }));
    const found = [...running, ...silent];
    if (found.length) {
      return found.map((a) => {
        const terminal = terminalOf.get(a.address) ?? { address: a.address, program: a.program };
        const kind = isCoordinatorLabel(terminal.labels) ? "coordinator" : "session";
        const given = givenName(tab, inPanes.find((p) => p.pane === a.pane), a.program, found.length === 1);
        const name = subRowName(given ? { ...terminal, name: given } : terminal, names.has(a.address) ? names : new Map([[a.address, tabLabel(tab, lead)]]));
        return makeNode({ id: a.address, kind, name, ...place, pane: a.pane, terminal: a.address, program: a.program, status: a.status, labels: terminal.labels });
      });
    }
    const kind = lead ? "shell" : "tab";
    return [makeNode({ id: tab.id, kind, name: tabLabel(tab, lead), ...place, pane: lead?.pane ?? null, terminal: lead?.terminal ?? null, program: lead?.program ?? null })];
  });
}

const earlierTab = (a, b) => a.tabIndex - b.tabIndex;
const isRunning = (node) => node.kind === "coordinator" || node.kind === "session";

// The session a project opens. `nodes` are in tab order, so the first that fits is in the earliest tab.
// A session with no tab never leads.
function pickLead(nodes, parentOf) {
  const above = (node) => {
    const parent = parentOf.get(node.id);
    return parent ? [parent, ...above(parent)] : [];
  };
  const isOutermost = (node) => !above(node).some((n) => n.tab);
  const inTabs = nodes.filter((n) => n.tab);
  const coordinators = inTabs.filter((n) => n.kind === "coordinator");
  const metas = coordinators.filter((n) => nodes.some((k) => k.kind === "coordinator" && above(k).includes(n)));
  return metas.find((n) => !above(n).some((up) => metas.includes(up)))
    ?? coordinators.find(isOutermost)
    ?? inTabs.find((n) => isRunning(n) && isOutermost(n))
    ?? inTabs[0]
    ?? null;
}

// The order under a session: its sessions, then its shells, then its coordinators.
const KID_ORDER = { session: 0, shell: 1, tab: 1, coordinator: 2 };

export const areInOneGroup = (a, b) => KID_ORDER[a.kind] === KID_ORDER[b.kind];

function linkKids(nodes, lead, parentOf) {
  for (const node of nodes) node.kids = [];
  for (const node of nodes) if (node !== lead) (parentOf.get(node.id) ?? lead).kids.push(node);
  for (const node of nodes) node.kids.sort((a, b) => KID_ORDER[a.kind] - KID_ORDER[b.kind]);
}

// Each node's parent among the running sessions of the same Space.
function parentsAmong(nodes, terminalParent) {
  const running = new Map(nodes.filter(isRunning).map((n) => [n.terminal, n]));
  return new Map(nodes.map((n) => [n.id, running.get(terminalParent.get(n.terminal))]).filter(([, parent]) => parent));
}

// Live terminals with no pane, such as an agent's helper sessions. Each goes in its parent's Space.
function parkedNodes(live, terminalParent, spaceOfTerminal, names) {
  const placed = new Set(spaceOfTerminal.keys());
  const bySpace = new Map();
  for (const t of live) {
    if (placed.has(t.address)) continue;
    let up = terminalParent.get(t.address);
    while (up && !placed.has(up)) up = terminalParent.get(up);
    if (!up) continue;
    const isAgent = Boolean(t.program?.agent || isCoordinatorLabel(t.labels));
    const kind = !isAgent ? "shell" : isCoordinatorLabel(t.labels) ? "coordinator" : "session";
    // A parked session reports to its parent, so its finished turn is not news here.
    const own = waitingAsIdle(t.status, t);
    const status = own === "done" ? "idle" : own;
    const node = makeNode({ id: t.address, kind, name: subRowName(t, names), terminal: t.address, program: t.program, status, labels: t.labels });
    const space = spaceOfTerminal.get(up);
    bySpace.set(space, [...(bySpace.get(space) ?? []), node]);
  }
  return bySpace;
}

// Whether nothing runs in the Space: each of its panes is a mod's own, such as the inbox. A pane
// whose terminal has not loaded yet has no mod, so a project never looks empty while Herdr starts.
function isEmptySpace(space, panesByTab) {
  const inPanes = space.tabs.flatMap((tab) => panesByTab.get(tab.id) ?? []);
  return inPanes.length > 0 && inPanes.every((p) => p.mod);
}

// The projects, in Space order. `names` maps a terminal's address to the name its row shows.
export function buildProjects({ spaces, agents, terminals, panes, names = new Map() }) {
  const terminalOf = new Map(terminals.map((t) => [t.address, t]));
  const { live, parentOf: terminalParent } = resolvedParents(terminals);
  const leads = leadPanes(panes);
  const agentsByTab = Map.groupBy(agentsWithWaitingAsIdle(agents, terminals), (a) => a.tab);
  const panesByTab = Map.groupBy(panes, (p) => p.tab);
  const spaceOfTab = new Map(spaces.flatMap((s) => s.tabs.map((tab) => [tab.id, s.id])));
  const spaceOfTerminal = new Map(panes.filter((p) => p.terminal && spaceOfTab.has(p.tab)).map((p) => [p.terminal, spaceOfTab.get(p.tab)]));
  const parked = parkedNodes(live, terminalParent, spaceOfTerminal, names);
  return spaces.map((space) => {
    const shown = nodesInTabs(space, { agentsByTab, panesByTab, leads, terminalOf, names }).sort(earlierTab);
    const nodes = [...shown, ...(parked.get(space.id) ?? [])];
    const parentOf = parentsAmong(nodes, terminalParent);
    const lead = pickLead(nodes, parentOf) ?? makeNode({ id: `space:${space.id}`, kind: "tab", name: space.name });
    linkKids(nodes, lead, parentOf);
    return {
      id: space.id, name: space.name, named: space.named, machine: space.machine ?? null,
      index: space.index, folder: space.folder, lead, nodes: nodes.includes(lead) ? nodes : [lead],
      parentOf, isEmpty: isEmptySpace(space, panesByTab),
    };
  });
}

// Whether moving the session's tab to the front would make it the lead.
export function canLead(project, id) {
  const node = project.nodes.find((n) => n.id === id);
  if (!node?.tab || node === project.lead) return false;
  const moved = [...project.nodes.filter((n) => n.tab === node.tab), ...project.nodes.filter((n) => n.tab !== node.tab)];
  return pickLead(moved, project.parentOf) === node;
}

export const below = (node) => node.kids.flatMap((k) => [k, ...below(k)]);

// The rows between a project's lead and a session, the lead first. Empty for the lead itself.
export function pathTo(project, id) {
  const search = (node, path) => {
    if (node.id === id) return path;
    for (const kid of node.kids) {
      const found = search(kid, [...path, node]);
      if (found) return found;
    }
    return null;
  };
  return search(project.lead, []);
}

export function findNode(projects, id) {
  for (const project of projects) {
    const node = project.nodes.find((n) => n.id === id);
    if (node) return { project, node };
  }
  return null;
}

// Where a project may be dropped: on another project on the same machine.
export const canSwap = (a, b) => a.id !== b.id && a.machine === b.machine;
