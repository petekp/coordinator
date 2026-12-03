import test from "node:test";
import assert from "node:assert/strict";
import { buildJumpRows, buildTree, effectiveParent } from "../herdr/mods/coordinator-agents/grouping.js";

const needsUser = (status, labels) =>
  Boolean(labels?.["inbox.needs-you"] || labels?.["inbox.stop"]) ||
  status === "blocked" ||
  status === "error" ||
  status === "done";

const kidStatus = (k, listed) => {
  const s = listed.get(k.address) ?? k.status;
  return s === "error" ? "blocked" : s === "done" ? "idle" : s;
};

test("buildTree keeps native parent, regroups via fleet.parent and fleet.domain, avoids cycles and coordinator nesting", () => {
  const all = [
    { address: "t9", state: "live", parent: null, labels: { "fleet.role": "coordinator", "fleet.domain": "demo" } },
    // 1. Native live parent
    { address: "t2", state: "live", parent: "t9", labels: { "fleet.domain": "demo" } },
    // 2. Old native parent t1 is dead/gone, regrouped via explicit fleet.parent=t9
    { address: "t3", state: "live", parent: "t1", labels: { "fleet.parent": "t9", "fleet.domain": "other" } },
    // 3. Old native parent t1 is dead and no fleet.parent, regrouped via fleet.domain -> live coordinator t9
    { address: "t4", state: "live", parent: "t1", labels: { "fleet.domain": "demo" } },
    // 4. Child of a child, plus cycle attempt pointing back at root
    { address: "t5", state: "live", parent: "t2", labels: { "fleet.domain": "demo" } },
    // 5. Coordinator must never nest under a delegate even if labeled
    { address: "t10", state: "live", parent: "t2", labels: { "fleet.role": "coordinator", "fleet.domain": "alpha" } },
    // 6. Ended terminal ignored
    { address: "t1", state: "ended", parent: null, labels: {} },
  ];

  const tree = buildTree(all, "t9");
  assert.deepEqual(
    tree.map((s) => [s.t.address, s.lines]),
    [
      ["t2", ["├"]],
      ["t5", ["│", "└"]],
      ["t3", ["├"]],
      ["t4", ["└"]],
    ],
  );

  // Cycle guard: mutual fleet.parent between a1 and a2 does not infinite loop
  const cyclic = [
    { address: "a1", state: "live", parent: null, labels: { "fleet.parent": "a2" } },
    { address: "a2", state: "live", parent: null, labels: { "fleet.parent": "a1" } },
  ];
  assert.deepEqual(buildTree(cyclic, "a1").map((s) => s.t.address), ["a2"]);
  assert.equal(
    effectiveParent(all[5], new Set(["t9", "t2", "t10"]), new Map([["demo", "t9"]])),
    null,
  );
});

test("buildJumpRows surfaces blocked children on empty filter and all matching children when filtering", () => {
  const coord = { address: "t9", name: null, pane: "p9", status: "idle", space: "sp1", space_name: "demo" };
  const paneChild = { address: "t2", name: "fix-auth", pane: "p2", status: "blocked", space: "sp1", space_name: "demo" };
  const all = [
    { address: "t9", state: "live", parent: null, status: "idle", labels: { "fleet.role": "coordinator", "fleet.domain": "demo" } },
    // Pane-backed blocked child
    { address: "t2", state: "live", parent: "t9", status: "blocked", name: "fix-auth", labels: { "fleet.domain": "demo", "fleet.task": "fix auth" } },
    // Pane-less blocked child
    { address: "t3", state: "live", parent: "t9", status: "error", name: "bg-worker", labels: { "fleet.domain": "demo", "fleet.task": "migrate db" } },
    // Quiet idle child
    { address: "t4", state: "live", parent: "t9", status: "done", name: "quiet-task", labels: { "fleet.domain": "demo", "fleet.task": "clean lint" } },
  ];
  const every = [coord, paneChild];
  const listedStatus = new Map(every.map((a) => [a.address, a.status]));
  const agentByAddress = new Map(every.map((a) => [a.address, a]));
  const namesByAddress = new Map([["t9", "Demo"], ["t2", "fix auth"]]);

  const emptyRows = buildJumpRows({
    all,
    topAgents: [coord],
    namesByAddress,
    listedStatus,
    agentByAddress,
    filter: "",
    kidStatusFn: kidStatus,
    needsUserFn: needsUser,
  });
  assert.deepEqual(emptyRows.map((r) => [r.address, r.isChild, r.hasPane, r.status]), [
    ["t9", false, true, "idle"],
    ["t2", true, true, "blocked"],
    ["t3", true, false, "blocked"],
  ]);

  const searchQuiet = buildJumpRows({
    all,
    topAgents: [coord],
    namesByAddress,
    listedStatus,
    agentByAddress,
    filter: "lint",
    kidStatusFn: kidStatus,
    needsUserFn: needsUser,
  });
  assert.deepEqual(searchQuiet.map((r) => [r.address, r.isChild, r.hasPane]), [["t4", true, false]]);

  const searchDomain = buildJumpRows({
    all,
    topAgents: [coord],
    namesByAddress,
    listedStatus,
    agentByAddress,
    filter: "migrate",
    kidStatusFn: kidStatus,
    needsUserFn: needsUser,
  });
  assert.deepEqual(searchDomain.map((r) => [r.address, r.isChild, r.hasPane, r.blocked]), [["t3", true, false, true]]);
});
