import test from "node:test";
import assert from "node:assert/strict";
import {
  openTo, rowsOf, shownRow, toggleCount, toggleEveryCount, toggleEveryProject, toggleProject,
} from "../herdr/mods/coordinator-agents/project-rows.js";
import { coordinator, shown, studio, world } from "./helpers/projects_world.mjs";

test("a project shows its coordinators and keeps the rest behind counts", () => {
  const project = studio();
  const rows = rowsOf(project, new Map());
  assert.deepEqual(rows.map((r) => [r.node.id, r.count]), [["chief", 2], ["web", 1], ["app", 0]]);
});

test("a tile folds everything and then goes back, and a count shows everything and then goes back", () => {
  const project = studio();
  const folded = toggleProject(project, new Map());
  assert.deepEqual(shown(project, folded), ["chief"]);
  assert.deepEqual(shown(project, toggleProject(project, folded)), ["chief", "web", "app"]);
  const all = toggleCount(project, project.lead, new Map());
  assert.deepEqual(shown(project, all), ["chief", "scout", "tab-server", "web", "app"]);
  assert.deepEqual(shown(project, toggleCount(project, project.lead, all)), ["chief", "web", "app"]);
});

test("a tile opens the sessions of a project with no coordinators", () => {
  const [project] = world([{ id: "garden", tabs: [{ address: "plan", labels: coordinator() }, { address: "seed", labels: { "fleet.parent": "plan" } }] }]);
  assert.deepEqual(shown(project), ["plan"]);
  assert.deepEqual(shown(project, toggleProject(project, new Map())), ["plan", "seed"]);
});

test("an Option-click on a tile or a count changes every one to match it", () => {
  const projects = world([
    { id: "studio", tabs: [
      { address: "chief", labels: coordinator() },
      { address: "web", labels: coordinator({ "fleet.parent": "chief" }) },
      { address: "fix", labels: { "fleet.parent": "web" } },
      { address: "scout", labels: { "fleet.parent": "chief" } },
    ] },
    { id: "garden", tabs: [{ address: "plan", labels: coordinator() }, { address: "seed", labels: { "fleet.parent": "plan" } }] },
    { id: "lone", tabs: [{ address: "solo" }] },
  ]);
  const [first, garden] = projects;
  const shownIn = (hand) => projects.map((p) => shown(p, hand).sort());
  const everything = [["chief", "fix", "scout", "web"], ["plan", "seed"], ["solo"]];
  const leadsOnly = [["chief"], ["plan"], ["solo"]];

  const folded = toggleEveryProject(projects, first, toggleProject(garden, new Map()));
  assert.deepEqual(shownIn(folded), leadsOnly);
  assert.deepEqual(shownIn(toggleEveryProject(projects, garden, folded)), [["chief", "web"], ["plan", "seed"], ["solo"]]);

  const open = toggleEveryCount(projects, first, first.lead, folded);
  assert.deepEqual(shownIn(open), everything);
  assert.deepEqual(shownIn(toggleEveryCount(projects, first, first.lead, open)), [["chief", "web"], ["plan"], ["solo"]]);
});

test("a coordinator that holds only coordinators opens and closes again", () => {
  const [project] = world([{ id: "levels", tabs: [
    { address: "top", labels: coordinator() },
    { address: "middle", labels: coordinator({ "fleet.parent": "top" }) },
    { address: "low", labels: coordinator({ "fleet.parent": "middle" }) },
    { address: "deep", labels: coordinator({ "fleet.parent": "low" }) },
  ] }]);
  const middle = project.lead.kids[0];
  const low = middle.kids[0];
  const countsOf = (hand) => rowsOf(project, hand).map((r) => [r.node.id, r.count, r.extra]);
  const closed = [["top", 0, 0], ["middle", 1, 0]];
  assert.deepEqual(countsOf(new Map()), closed);
  const open = toggleCount(project, low, toggleCount(project, middle, new Map()));
  assert.deepEqual(countsOf(open), [["top", 0, 0], ["middle", 0, 1], ["low", 0, 1], ["deep", 0, 0]]);
  const lowClosed = toggleCount(project, low, open);
  assert.deepEqual(countsOf(lowClosed), [["top", 0, 0], ["middle", 0, 1], ["low", 1, 0]]);
  assert.deepEqual(countsOf(toggleCount(project, middle, lowClosed)), closed);
});

test("a hidden session is marked on the row that hides it until going to it opens its rows", () => {
  const project = studio();
  assert.equal(shownRow(rowsOf(project, new Map()), "fix").node.id, "web");
  const folded = toggleProject(project, new Map());
  assert.equal(shownRow(rowsOf(project, folded), "fix").node.id, "chief");
  const opened = openTo(project, "fix", new Map());
  assert.deepEqual(shown(project, opened), ["chief", "web", "fix", "app"]);
  assert.deepEqual(openTo(project, "app", new Map()), new Map());
});
