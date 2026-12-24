import test from "node:test";
import assert from "node:assert/strict";
import { canLead, canSwap } from "../herdr/mods/coordinator-agents/projects.js";
import {
  dropPlace, projectBeside, projectMark, questions, rowAt, rowMark, rowsOf, sessionOrder, tileMarks, toggleCount,
} from "../herdr/mods/coordinator-agents/project-rows.js";
import { coordinator, kids, shown, studio, world } from "./helpers/projects_world.mjs";

test("a coordinator of coordinators leads its project from any tab", () => {
  const project = studio();
  assert.equal(project.lead.id, "chief");
  assert.deepEqual(kids(project.lead), ["scout", "tab-server", "web", "app"]);
  assert.deepEqual(kids(project.lead.kids[2]), ["fix"]);
});

test("the outermost coordinator of coordinators leads", () => {
  const [project] = world([{ id: "nest", tabs: [
    { address: "inner", labels: coordinator({ "fleet.parent": "outer" }) },
    { address: "leaf", labels: coordinator({ "fleet.parent": "inner" }) },
    { address: "outer", labels: coordinator() },
  ] }]);
  assert.equal(project.lead.id, "outer");
});

test("a coordinator leads the coordinators below its plain sessions", () => {
  const [project] = world([{ id: "deep", tabs: [
    { address: "aside", labels: coordinator() },
    { address: "top", labels: coordinator() },
    { address: "middle", labels: { "fleet.parent": "top" } },
    { address: "low", labels: coordinator({ "fleet.parent": "middle" }) },
  ] }]);
  assert.equal(project.lead.id, "top");
});

test("a session started from a session with no tab leads before a shell", () => {
  const [project] = world([{
    id: "hidden", tabs: [{ address: "prompt", shell: true }, { address: "worker", parent: "helper" }], parked: [{ address: "helper", parent: "prompt" }],
  }]);
  assert.equal(project.lead.id, "worker");
  assert.deepEqual(kids(project.lead).sort(), ["helper", "tab-prompt"]);
});

test("a session shows the name given to its tab, or to its pane when it shares the tab", () => {
  const [project] = world([{ id: "names", tabs: [
    { address: "one", name: "Tab name", runName: "run-name" },
    { address: "two", name: "Shared tab", paneName: "Left", beside: [{ address: "three", paneName: "Right", runName: "other-run" }, { address: "four", runName: "plain-run" }] },
  ] }]);
  const nameOf = (id) => project.nodes.find((n) => n.id === id).name;
  assert.deepEqual(["one", "two", "three", "four"].map(nameOf), ["Tab name", "Left", "Right", "plain-run"]);
});

test("a coordinator leads its delegates, and a lone session leads itself", () => {
  const [garden, note] = world([
    { id: "garden", tabs: [{ address: "seed", parent: "plan", labels: { "fleet.parent": "plan" } }, { address: "plan", labels: coordinator() }] },
    { id: "note", tabs: [{ address: "solo" }] },
  ]);
  assert.equal(garden.lead.id, "plan");
  assert.deepEqual(kids(garden.lead), ["seed"]);
  assert.equal(note.lead.id, "solo");
  assert.deepEqual(kids(note.lead), []);
});

test("of two coordinators with no parent, the earlier tab leads until the other is made the lead", () => {
  const [project] = world([{ id: "pair", tabs: [{ address: "one", labels: coordinator() }, { address: "two", labels: coordinator() }, { address: "aside" }] }]);
  assert.equal(project.lead.id, "one");
  assert.deepEqual(kids(project.lead), ["aside", "two"]);
  assert.equal(canLead(project, "two"), true);
  assert.equal(canLead(project, "aside"), false);
  assert.equal(canLead(project, "one"), false);
});

test("a coordinator whose session ended is a shell and leads nothing that runs", () => {
  const [project] = world([{ id: "ended", tabs: [
    { address: "gone", shell: true, labels: coordinator() },
    { address: "left", parent: "gone", labels: { "fleet.parent": "gone" } },
  ] }]);
  assert.equal(project.lead.id, "left");
  assert.deepEqual(project.lead.kids.map((k) => [k.id, k.kind]), [["tab-gone", "shell"]]);
});

test("a session whose parent is in another project belongs to its own project's lead", () => {
  const [north, south] = world([
    { id: "north", tabs: [{ address: "boss", labels: coordinator() }] },
    { id: "south", tabs: [{ address: "away", labels: coordinator({ "fleet.parent": "boss" }) }, { address: "helper", labels: { "fleet.parent": "boss" } }] },
  ]);
  assert.deepEqual(kids(north.lead), []);
  assert.equal(south.lead.id, "away");
  assert.deepEqual(kids(south.lead), ["helper"]);
});

test("a project with no session opens its first shell, and one with no tabs opens the Space", () => {
  const [shells, bare] = world([
    { id: "shells", tabs: [{ address: "first", shell: true }, { address: "second", shell: true }] },
    { id: "far/bare", machine: "far" },
  ]);
  assert.equal(shells.lead.id, "tab-first");
  assert.deepEqual(kids(shells.lead), ["tab-second"]);
  assert.equal(bare.lead.id, "space:far/bare");
  assert.deepEqual(shown(bare), ["space:far/bare"]);
});

test("a project is empty only when every pane in it is a mod's own", () => {
  const projects = world([
    { id: "left", tabs: [{ id: "inbox", mod: "inbox" }] },
    { id: "shell", tabs: [{ id: "notes", mod: "inbox" }, { address: "prompt", shell: true }] },
    { id: "loading", tabs: [{ id: "unread" }] },
  ]);
  assert.deepEqual(projects.filter((p) => p.isEmpty).map((p) => p.id), ["left"]);
});

test("every tab has a row that opens it", () => {
  const projects = world([
    { id: "mixed", tabs: [
      { address: "main", labels: coordinator() },
      { address: "quiet", silent: true },
      { address: "logs", shell: true, settled: true },
      { id: "tab-notes", name: "Notes" },
      { address: "child", labels: { "fleet.parent": "main" } },
    ] },
    { id: "far/plain", machine: "far", tabs: [{ id: "far/tab", name: "1" }] },
  ]);
  const reachable = projects.map((p) => {
    const everything = new Map(p.nodes.map((n) => [n.id, true]).concat([[p.id, true]]));
    return rowsOf(p, everything).map((r) => r.node.tab).sort();
  });
  assert.deepEqual(reachable, [["tab-child", "tab-logs", "tab-main", "tab-notes", "tab-quiet"], ["far/tab"]]);
});

test("an agent that has not reported a status is a session", () => {
  const [project] = world([{ id: "fresh", tabs: [{ address: "shell", shell: true }, { address: "starting", silent: true }] }]);
  assert.equal(project.lead.id, "starting");
});

test("a session with no pane sits under its parent, in its parent's project", () => {
  const [, project] = world([
    { id: "other", tabs: [{ address: "x" }] },
    { id: "home", tabs: [{ address: "boss" }], parked: [
      { address: "helper", parent: "boss", name: "read-docs", status: "done" },
      { address: "deeper", parent: "helper", name: "read-more", status: "working" },
      { address: "orphan", name: "nobody" },
    ] },
  ]);
  assert.deepEqual(kids(project.lead), ["helper"]);
  assert.deepEqual(kids(project.lead.kids[0]), ["deeper"]);
  assert.equal(project.lead.kids[0].status, "rest");
  assert.equal(canLead(project, "helper"), false);
});

test("a session that ended with an error waits, and is told apart from one that asks permission", () => {
  const [project] = world([{ id: "states", tabs: [{ address: "main" }, { address: "broken", status: "error" }, { address: "asking", status: "blocked" }] }]);
  const stateOf = (id) => project.nodes.filter((n) => n.id === id).map((n) => [n.status, n.hasError])[0];
  assert.deepEqual(stateOf("broken"), ["blocked", true]);
  assert.deepEqual(stateOf("asking"), ["blocked", false]);
});

const node = (fields = {}) => ({ kind: "session", status: "rest", needs: 0, stop: null, kids: [], ...fields });

test("a session's mark says whether it waits, works or finished", () => {
  assert.equal(rowMark(node({ status: "blocked" }), false, []), "waiting");
  assert.equal(rowMark(node({ status: "working", needs: 2 }), true, []), "working");
  assert.equal(rowMark(node({ needs: 1 }), true, []), "waiting");
  assert.equal(rowMark(node({ kind: "coordinator", needs: 1 }), false, []), "waiting");
  assert.equal(rowMark(node({ status: "done", needs: 1 }), false, []), "done");
  assert.equal(rowMark(node(), true, []), "rest");
});

test("a row shows what its hidden sessions need before its own state", () => {
  const asks = node({ needs: 1 });
  const busy = node({ status: "working" });
  assert.equal(rowMark(node({ status: "working", kids: [asks] }), false, [asks]), "waiting");
  assert.equal(rowMark(node({ status: "done", kids: [busy] }), false, [busy]), "working");
  assert.equal(rowMark(node({ kids: [busy] }), false, []), "rest");
  assert.equal(rowMark(node({ kids: [busy] }), true, []), "working");
});

test("a folded tile rings each coordinator that has something waiting, even while it works", () => {
  const [project] = world([{ id: "studio", tabs: [
    { address: "chief", labels: coordinator() },
    { address: "asks", status: "working", labels: coordinator({ "fleet.parent": "chief", "inbox.needs-you": "2" }) },
    { address: "above", labels: coordinator({ "fleet.parent": "chief" }) },
    { address: "stuck", status: "blocked", labels: { "fleet.parent": "above" } },
    { address: "busy", status: "working", labels: coordinator({ "fleet.parent": "chief" }) },
    { address: "ready", status: "done", labels: coordinator({ "fleet.parent": "chief" }) },
    { address: "calm", labels: coordinator({ "fleet.parent": "chief" }) },
  ] }]);
  assert.deepEqual(tileMarks(project), ["waiting", "waiting", "working", "done", "rest"]);
  assert.equal(projectMark(project), "waiting");
});

test("a session that only waits on its own watcher is at rest", () => {
  const [project] = world([{ id: "watch", tabs: [{
    address: "watcher", status: "working", labels: { "fleet.waiting.job1": "watch" },
    report: { msg: "1 shell still running" }, records: { job1: { state: "working" } },
  }] }]);
  assert.equal(project.lead.status, "rest");
});

test("a folded row counts the questions of the sessions it hides", () => {
  const [project] = world([{ id: "garden", tabs: [
    { address: "plan", labels: coordinator({ "inbox.needs-you": "2" }) },
    { address: "seed", labels: { "fleet.parent": "plan", "inbox.needs-you": "3" } },
  ] }]);
  const [folded] = rowsOf(project, new Map());
  assert.equal(questions(folded), 5);
  const [open] = rowsOf(project, toggleCount(project, project.lead, new Map()));
  assert.equal(questions(open), 2);
});

test("the number keys open the rows on show under the project", () => {
  const project = studio();
  assert.equal(rowAt(project, new Map(), 1).id, "web");
  assert.equal(rowAt(project, new Map(), 2).id, "app");
  assert.equal(rowAt(project, new Map(), 3), null);
  assert.equal(rowAt(project, toggleCount(project, project.lead, new Map()), 1).id, "scout");
});

test("stepping between projects goes round at both ends", () => {
  const projects = world([{ id: "a" }, { id: "b" }, { id: "c" }]);
  assert.equal(projectBeside(projects, "a", 1).id, "b");
  assert.equal(projectBeside(projects, "c", 1).id, "a");
  assert.equal(projectBeside(projects, "a", -1).id, "c");
  assert.equal(projectBeside(projects, "missing", 1).id, "a");
  assert.equal(projectBeside([], "a", 1), null);
});

test("stepping between sessions follows the list and skips shells and sessions with no pane", () => {
  const projects = [studio(), ...world([{ id: "home", tabs: [{ address: "boss" }], parked: [{ address: "helper", parent: "boss" }] }])];
  assert.deepEqual(sessionOrder(projects), ["chief", "scout", "web", "fix", "app", "boss"]);
});

const rowOf = (project, id) => rowsOf(project, new Map()).find((r) => r.node.id === id);

test("a dragged project lands before or after another one on its machine", () => {
  const [a, b, far] = world([
    { id: "a", tabs: [{ address: "one" }] },
    { id: "b", tabs: [{ address: "boss", labels: coordinator() }, { address: "crew", labels: coordinator({ "fleet.parent": "boss" }) }] },
    { id: "far/c", machine: "far", tabs: [{ address: "far/two" }] },
  ]);
  const down = dropPlace(rowOf(a, "one"), rowOf(b, "boss"), new Map());
  assert.deepEqual(down, { over: "crew", isAfter: true, command: "space.move", args: { id: "a", index: 2 } });
  const up = dropPlace(rowOf(b, "boss"), rowOf(a, "one"), new Map());
  assert.deepEqual(up, { over: "one", isAfter: false, command: "space.move", args: { id: "b", index: 1 } });
  assert.equal(dropPlace(rowOf(a, "one"), rowOf(far, "far/two"), new Map()), null);
});

test("a dragged session lands only among its siblings, and never takes the lead", () => {
  const project = studio();
  const place = dropPlace(rowOf(project, "app"), rowOf(project, "web"), new Map());
  assert.deepEqual(place, { over: "web", isAfter: false, command: "tab.move", args: { id: "tab-app", index: 1 } });
  assert.equal(dropPlace(rowOf(project, "app"), rowOf(project, "chief"), new Map()), null);
  const [flat] = world([{ id: "flat", tabs: [{ address: "notes", shell: true }, { address: "plan" }, { address: "draft" }, { address: "logs", shell: true }] }]);
  const open = toggleCount(flat, flat.lead, new Map());
  const flatRow = (id) => rowsOf(flat, open).find((r) => r.node.id === id);
  assert.equal(flat.lead.id, "plan");
  assert.equal(dropPlace(flatRow("draft"), flatRow("tab-notes"), open), null);
  assert.equal(dropPlace(flatRow("tab-logs"), flatRow("tab-notes"), open).args.index, 1);
});

test("projects trade places only on the same machine", () => {
  const [a, b, far] = world([{ id: "a" }, { id: "b" }, { id: "far/c", machine: "far" }]);
  assert.equal(canSwap(a, b), true);
  assert.equal(canSwap(a, far), false);
  assert.equal(canSwap(a, a), false);
});
