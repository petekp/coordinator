import test from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { fitted, folderProject } from "../herdr/mods/coordinator-agents/machine-slots.js";
import { herdrAddress, machineDetails, machineStatus, parseHerdrNames, parseSnapshot } from "../herdr/mods/coordinator-agents/machine-glance.js";

const MODULES = {
  "gpui-kit": ["div", "image", "svg", "Background", "PathBuilder"],
  "gpui-base": ["Popup", "h_flex", "v_flex"],
  herdr: ["appHome", "checking", "exec", "home", "knownAgents", "layout", "notify", "openOverlay", "pickFiles", "readTextFile", "run", "setShared", "settings", "shared", "watchFolder", "window", "writeTextFile"],
};
const stubOf = (names) => `data:text/javascript,${encodeURIComponent(names.map((n) => `export const ${n} = globalThis.stubs.${n};`).join("\n"))}`;
registerHooks({ resolve: (name, context, next) => (MODULES[name] ? { url: stubOf(MODULES[name]), shortCircuit: true } : next(name, context)) });

function element() {
  const words = [];
  const add = (kid) => words.push(...(typeof kid === "string" ? [kid] : kid.words));
  const node = new Proxy({ words }, {
    get: (target, name) => target[name] ?? ((...args) => {
      if (name === "child" || name === "content") add(args[0]);
      if (name === "children") args[0].forEach(add);
      if (name === "when" && args[0]) args[1](node);
      return node;
    }),
  });
  return node;
}

const path = new Proxy({}, { get: (_target, name) => () => (name === "build" ? "path" : path) });
globalThis.window = { paint_path: element };

const disk = {};
const SNAPSHOT_FILE = "/home/.local/state/machine-glance/snapshot.json";
const NAMES_FILE = "/app/machine-glance.json";
globalThis.stubs = {
  div: element, h_flex: element, v_flex: element, Popup: { new: element }, svg: () => element(), image: () => element(), PathBuilder: { fill: () => path },
  appHome: () => "/app", home: () => "/home", checking: () => false, settings: () => ({ dark: true }), layout: () => null, shared: () => null,
  readTextFile: async (path) => disk[path] ?? null,
  watchFolder: () => Object.assign(new Promise(() => {}), { cancel: () => {} }),
};
const { MachineStrip } = await import("../herdr/mods/coordinator-agents/machine-strip.js");
const THEME = Object.fromEntries(["dim", "muted", "foreground", "hover", "popover"].map((name) => [name, "#808080"]));

const NOW = Date.parse("2026-03-04T15:41:30-08:00");
const minutesAgo = (minutes) => new Date(NOW - minutes * 60000).toISOString();
const slot = (kind, total, free) => ({ kind, total, free, holders: total === null ? null : [] });
const taken = (kind, ...terminals) => ({ kind, total: terminals.length, free: 0, holders: terminals.map((terminal) => ({ terminal, label: `task-${terminal}` })) });
const PROJECTS = {
  b: { id: "s1", name: "Bakery", folder: "/home/ana/Code/bakery", nodes: [] },
  l: { id: "s2", name: "Lighthouse", folder: "/home/ana/Code/lighthouse", nodes: [] },
};
const projectOf = (address) => PROJECTS[address.split("/")[1]?.[0]] ?? null;

function reading(machine = {}, { writtenAgo = 0 } = {}) {
  const studio = { id: "studio", name: "Studio", reach: "ok", read_at: minutesAgo(writtenAgo), busy: false, problems: [], slots: [slot("vm", 1, 1), slot("chrome", 3, 3)], ...machine };
  return { version: 1, written_at: minutesAgo(writtenAgo), machines: [studio] };
}

function rowSays(machine, options) {
  const snapshot = reading({ cpu_percent: 40, ...machine }, options);
  return machineStatus(snapshot, snapshot.machines[0], NOW).parts.map((p) => p.text).join(" · ");
}

function detailsOf(machine) {
  const snapshot = reading(machine);
  return machineDetails(snapshot, snapshot.machines[0], NOW, projectOf, (folder) => folderProject(Object.values(PROJECTS), folder));
}

const battery = { kind: "battery", text: "On battery, 78%" };
const swap = { kind: "swap", text: "Swap at 21 GB" };
const lowBattery = { power: { source: "battery", percent: 22, charging: false } };
const nothingRead = { cpu_percent: null, memory_pressure: null, disk_available_gb: null, power: null };
const noVM = [slot("vm", 1, 0), slot("chrome", 3, 3)];
const inUse = [slot("xcodebuild", 1, 0), slot("gpu", 1, 0), slot("vm", 1, 0), slot("chrome", 3, 1)];
const ONE_VM = "the only VM taken";
const ALL_FOUR = `2 of 3 headless Chromes taken · ${ONE_VM} · the only graphics test slot taken · the only Xcode build slot taken`;

const ROWS = [
  ["Room", {}],
  ["Room", { slots: [slot("vm", null, null), slot("chrome", null, null)] }],
  ["Room", { slots: [slot("printer", 1, 0)] }],
  ["Room", { slots: null, problems: null, busy: null }],
  [ALL_FOUR, { slots: inUse }],
  ["2 of 2 VMs taken", { slots: [slot("vm", 1, 0), slot("vm", 1, 0)] }],
  ["Busy, 40% in use", { busy: true }],
  [`Busy · ${ONE_VM}`, { busy: true, cpu_percent: null, slots: noVM }],
  [`On battery, 78% · ${ONE_VM}`, { problems: [battery, swap], slots: noVM }],
  ["Busy, 40% in use · On battery, 78%", { busy: true, problems: [battery] }],
  [`Battery 22% · ${ONE_VM}`, { ...lowBattery, slots: noVM }],
  ["Memory very short", { ...lowBattery, memory_pressure: "critical" }],
  ["Swap at 21 GB", { ...lowBattery, problems: [swap] }],
  ["Not read", nothingRead],
  ["Room", { ...nothingRead, memory_pressure: "normal" }],
  [ONE_VM, { ...nothingRead, slots: noVM }],
  ["No answer for 15 min", { reach: "no_answer", read_at: minutesAgo(15.5), busy: true, problems: [battery], slots: noVM }],
  ["No answer", { reach: "no_answer", read_at: null }],
  ["Away", { reach: "away", read_at: minutesAgo(600), busy: true, problems: [battery] }],
];
for (const [words, machine] of ROWS) {
  test(`a row says "${words}" for ${JSON.stringify(machine)}`, () => assert.equal(rowSays(machine), words));
}

test("every row says how old the reading is once the file is over 5 minutes old", () => {
  assert.equal(rowSays({ busy: true }, { writtenAgo: 5 }), "Busy, 40% in use");
  assert.equal(rowSays({ busy: true, problems: [battery] }, { writtenAgo: 12.5 }), "No reading for 12 min");
  assert.equal(rowSays({ reach: "away" }, { writtenAgo: 12.5 }), "No reading for 12 min");
});

test("a reading that could not be read has an empty ring and says so", () => {
  const unread = { cores: 16, cpu_percent: null, memory_pressure: null, disk_available_gb: null, disk_total_gb: 995, power: null, slots: [slot("vm", null, null)], top: null };
  const { rings, slots, top } = detailsOf(unread);
  assert.deepEqual(rings.map((r) => [r.name, r.value, r.percent, r.tone]), ["Processor", "Memory", "Disk", "Power"].map((name) => [name, "Not read", null, "unread"]));
  assert.deepEqual([slots, top], [[], []]);
  const [entry] = detailsOf({ top: [{ name: "WindowServer", cores: 0.2, memory_gb: null }] }).top;
  assert.equal(entry.memory, null);
});

const diskLow = { kind: "disk", text: "Disk low, 49 GB" };
const RINGS = [
  ["Processor", "good", "84%", 84, { cpu_percent: 84 }],
  ["Processor", "watch", "85%", 85, { cpu_percent: 85 }],
  ["Processor", "watch", "40%", 40, { cpu_percent: 40, busy: true }],
  ["Memory", "good", "Fine", 33, { memory_pressure: "normal" }],
  ["Memory", "watch", "Short", 66, { memory_pressure: "warning" }],
  ["Memory", "bad", "Very short", 100, { memory_pressure: "critical" }],
  ["Disk", "good", "10 GB", 90, { disk_available_gb: 10, disk_total_gb: 100 }],
  ["Disk", "bad", "49 GB", 51, { disk_available_gb: 49, disk_total_gb: 100, problems: [diskLow] }],
  ["Disk", "good", "409 GB", null, { disk_available_gb: 409 }],
  ["Power", "good", "Plugged in", 100, { power: { source: "ac", percent: null, charging: false } }],
  ["Processor", "watch", "85%", 85, { cpu_percent: 84.6 }],
  ["Power", "good", "30%", 30, { power: { source: "battery", percent: 30, charging: false } }],
  ["Power", "bad", "29%", 29, { power: { source: "battery", percent: 29, charging: false } }],
  ["Power", "good", "20%", 20, { power: { source: "ac", percent: 20, charging: true } }],
  ["Power", "watch", "78%", 78, { power: { source: "battery", percent: 78, charging: false }, problems: [battery] }],
];
for (const [name, tone, value, percent, machine] of RINGS) {
  test(`the ${name} ring is ${tone} for ${JSON.stringify(machine)}`, () => {
    const ring = detailsOf(machine).rings.find((r) => r.name === name);
    assert.deepEqual([ring.tone, ring.value, ring.percent], [tone, value, percent]);
  });
}

test("a warning with a ring shows the ring's icon, value and color, and one without keeps its words in yellow", () => {
  const warningOf = (machine) => {
    const [{ icon, value, tone }] = detailsOf(machine).status.parts;
    return [icon, value, tone];
  };
  const onBattery = { source: "battery", percent: 49, charging: false };
  assert.deepEqual(warningOf({ problems: [diskLow], disk_available_gb: 49 }), ["disk", "49 GB", "bad"]);
  assert.deepEqual(warningOf({ problems: [battery], power: onBattery }), ["battery", "49%", "watch"]);
  assert.deepEqual(warningOf(lowBattery), ["battery", "22%", "bad"]);
  assert.deepEqual(warningOf({ memory_pressure: "critical" }), ["memory", "Very short", "bad"]);
  assert.deepEqual(warningOf({ busy: true, cpu_percent: 92 }), ["processor", "92%", "watch"]);
  assert.deepEqual(warningOf({ busy: true, cpu_percent: null }), [undefined, undefined, "watch"]);
  assert.deepEqual(warningOf({ problems: [swap] }), [undefined, undefined, "watch"]);
  assert.deepEqual(warningOf(nothingRead), [undefined, undefined, "quiet"]);
});

test("a row counts each kind of slot in use, in a fixed order, and marks a full one", () => {
  const { parts } = detailsOf({ slots: inUse }).status;
  assert.deepEqual(parts.map((p) => [p.icon, p.value, p.tone]), [["chrome", "2", "quiet"], ["vm", "1", "watch"], ["gpu", "1", "watch"], ["xcodebuild", "1", "watch"]]);
});

test("a narrow row keeps its warnings and drops slot kinds from the end", () => {
  const { parts } = detailsOf({ ...lowBattery, busy: true, cpu_percent: 92, slots: inUse }).status;
  const shown = (room) => {
    const row = fitted(parts, room);
    return [row.shown.map((p) => p.icon).join(" "), row.isCramped];
  };
  assert.deepEqual([400, 150, 104, 60, 20].map(shown), [
    ["processor battery chrome vm gpu xcodebuild", false],
    ["processor battery chrome", false],
    ["processor battery", false],
    ["battery", false],
    ["battery", true],
  ]);
});

test("a job's folder belongs to the deepest project that holds it or its worktrees", () => {
  const projects = ["/home/ana/Code", "/home/ana/Code/bakery", "/home/ana/Code/bakery/site", null, ""].map((folder) => ({ folder }));
  const found = (folder) => folderProject(projects, folder)?.folder ?? null;
  assert.equal(found("/home/ana/Code/bakery"), "/home/ana/Code/bakery");
  assert.equal(found("/home/ana/Code/bakery/site/src"), "/home/ana/Code/bakery/site");
  assert.equal(found("/home/ana/Code/worktrees/bakery/timer"), "/home/ana/Code/bakery");
  assert.equal(found("/home/ana/Code/bakery-old"), "/home/ana/Code");
  assert.equal(found("/home/ben/Code/bakery"), null);
});

test("a slot holder with no terminal is named by the project its folder is in, or keeps its label", () => {
  const holders = [
    { terminal: null, label: "xcodebuild", folder: "/home/ana/Code/worktrees/bakery/timer" },
    { terminal: "studio/x7", label: "nightly", folder: "/home/ana/Code/lighthouse" },
    { terminal: null, label: "other", folder: "/srv/elsewhere" },
  ];
  const [row] = detailsOf({ slots: [{ kind: "xcodebuild", total: 3, free: 0, holders }] }).slots;
  assert.deepEqual(row.holders.map((h) => [h.about, h.project?.id ?? null]), [["Bakery: xcodebuild", "s1"], ["Lighthouse: nightly", "s2"], ["other", null]]);
});

test("details name a terminal's project, and add up one project's terminals", () => {
  const { slots, top } = detailsOf({
    slots: [{ kind: "chrome", total: 4, free: 1, holders: [{ terminal: "studio/b1", label: "Proof the timer" }, { terminal: "studio/x7", label: "agent-x7" }] }],
    top: [{ name: "Browser", cores: 1.5, memory_gb: 4 }, { terminal: "studio/b1", cores: 1.2, memory_gb: 2 }, { terminal: "studio/b2", cores: 0.8, memory_gb: 1 }],
  });
  assert.deepEqual(slots[0].holders.map((h) => h.about), ["Bakery: Proof the timer", "agent-x7", "Unknown session"]);
  assert.equal(slots[0].free, 1);
  assert.deepEqual(top, [{ name: "Bakery", project: PROJECTS.b, cores: "2 cores", memory: "3 GB" }, { name: "Browser", project: null, cores: "1.5 cores", memory: "4 GB" }]);
});

test("a problem that no ring shows is listed above the rings", () => {
  const { problems } = detailsOf({ problems: [battery, swap], power: { source: "battery", percent: 78, charging: false } });
  assert.deepEqual(problems, [{ text: "Swap at 21 GB", tone: "watch" }]);
  assert.deepEqual(detailsOf({ problems: [battery], power: null }).problems, [{ text: "On battery, 78%", tone: "watch" }]);
  assert.deepEqual(detailsOf({ busy: true, cpu_percent: 50, problems: [{ text: "Fans are loud" }] }).problems, [{ text: "Fans are loud", tone: "watch" }]);
});

test("a machine that isn't answering keeps its last readings, uncolored, without its slots or programs", () => {
  const { rings, slots, top } = detailsOf({ reach: "no_answer", read_at: minutesAgo(15), disk_available_gb: 409, top: [{ name: "Browser", cores: 1, memory_gb: 4 }] });
  assert.deepEqual(rings.map((r) => [r.value, r.tone]), [["Not read", "unread"], ["Not read", "unread"], ["409 GB", "old"], ["Not read", "unread"]]);
  assert.deepEqual([slots, top], [[], []]);
  assert.deepEqual(detailsOf({ reach: "no_answer", read_at: null }).rings, []);
});

test("addresses use this computer's Herdr names for the machines", () => {
  const names = { studio: "", mini: "den" };
  assert.deepEqual(["studio/a1", "mini/a1", "laptop/a1"].map((a) => herdrAddress(a, names)), ["a1", "den/a1", "laptop/a1"]);
});

test("a top entry with no core count shows none, and makes its project's total unknown", () => {
  const { top } = detailsOf({
    top: [{ terminal: "studio/b1", cores: 1.2, memory_gb: 2 }, { terminal: "studio/b2", cores: null, memory_gb: 1 }, { name: "Browser", cores: 0.4, memory_gb: 4 }, { name: "System", cores: null, memory_gb: null }],
  });
  assert.deepEqual(top, [
    { name: "Browser", project: null, cores: "0.4 cores", memory: "4 GB" },
    { name: "Bakery", project: PROJECTS.b, cores: null, memory: "3 GB" },
    { name: "System", project: null, cores: null, memory: null },
  ]);
});

test("a tiny amount never reads as 0", () => {
  const { top } = detailsOf({ top: [{ name: "System", cores: 0.02, memory_gb: 0.03 }] });
  assert.deepEqual(top, [{ name: "System", project: null, cores: "under 0.1 cores", memory: null }]);
});

const textOf = (machine) => JSON.stringify(reading(machine));
const MALFORMED = [
  ["half a file", "{ half"],
  ["null", "null"],
  ["another version", JSON.stringify({ ...reading(), version: 2 })],
  ["no time", JSON.stringify({ ...reading(), written_at: null })],
  ["a null machine", JSON.stringify({ ...reading(), machines: [null] })],
  ["a machine with no id", textOf({ id: undefined })],
  ["a machine with no name", textOf({ name: undefined })],
  ["a machine with a null name", textOf({ name: null })],
  ["a null problem", textOf({ problems: [null] })],
  ["a problem with no text", textOf({ problems: [{ kind: "disk" }] })],
  ["a null slot", textOf({ slots: [null] })],
  ["a slot with no kind", textOf({ slots: [{ total: 1, free: 1, holders: [] }] })],
  ["a null holder", textOf({ slots: [{ kind: "vm", total: 1, free: 0, holders: [null] }] })],
  ["a holder folder that is not text", textOf({ slots: [{ kind: "gpu", total: 1, free: 0, holders: [{ folder: 4 }] }] })],
  ["a null top entry", textOf({ top: [null] })],
  ["a disk size in words", textOf({ disk_total_gb: "big" })],
  ["a core count in words", textOf({ top: [{ name: "Browser", cores: "two", memory_gb: 1 }] })],
];
for (const [what, text] of MALFORMED) {
  test(`a snapshot with ${what} is refused`, () => assert.throws(() => parseSnapshot(text)));
}

test("a slot of an unknown kind is shown under its own name", () => {
  const snapshot = parseSnapshot(textOf({ slots: [slot("printer", 2, 2)] }));
  const [row] = machineDetails(snapshot, snapshot.machines[0], NOW, projectOf).slots;
  assert.deepEqual([row.label, row.icon, row.free], ["printer", null, 2]);
});

test("a kind with too many slots to draw is counted in words", () => {
  const [row] = detailsOf({ slots: [slot("vm", 40, 38)] }).slots;
  assert.deepEqual([row.count, row.holders, row.free], ["38 of 40 free", [], 0]);
});

test("the file of Herdr's names must be a map of names", () => {
  assert.deepEqual(parseHerdrNames('{ "studio": "" }'), { studio: "" });
  for (const text of ["null", "[]", '"studio"', '{ "studio": null }']) assert.throws(() => parseHerdrNames(text));
});

test("malformed files keep the last reading, and a corrected file replaces it", async (t) => {
  t.mock.method(console, "log", () => {});
  const settled = () => new Promise((resolve) => setImmediate(resolve));
  let wake = () => {};
  const cx = { notify: () => {}, sleep: () => new Promise((resolve) => { wake = resolve; }), spawn: (body) => { body(cx); } };
  const now = (machine) => JSON.stringify({ ...reading(machine), written_at: new Date().toISOString() });
  const write = async (files) => {
    Object.assign(disk, files);
    wake();
    await settled();
  };
  const strip = new MachineStrip(cx);
  const words = () => strip.render(THEME, [], false)?.words ?? null;
  await settled();
  assert.equal(words(), null);
  await write({ [SNAPSHOT_FILE]: JSON.stringify({ ...reading(), machines: [null] }) });
  assert.equal(words(), null);
  await write({ [SNAPSHOT_FILE]: now({ busy: true }) });
  assert.deepEqual(words(), ["Studio", "Busy"]);
  await write({ [SNAPSHOT_FILE]: textOf({ name: null }), [NAMES_FILE]: "null" });
  assert.deepEqual(words(), ["Studio", "Busy"]);
  await write({ [SNAPSHOT_FILE]: now({ top: [{ terminal: "studio/a1", cores: null, memory_gb: 1 }] }) });
  strip.toggle("studio", cx);
  assert.ok(words().includes("Unknown session"));
  await write({ [SNAPSHOT_FILE]: now({ slots: [taken("vm", "studio/x1")] }) });
  assert.deepEqual(words().slice(0, 2), ["Studio", "1"]);
});

test("a redraw that fails gives no rows instead of throwing", (t) => {
  t.mock.method(console, "log", () => {});
  const strip = new MachineStrip({ spawn: () => {} });
  strip.snapshot = reading();
  assert.equal(strip.render({}, [], false), null);
  assert.deepEqual(strip.render(THEME, [], false).words.slice(0, 1), ["Studio"]);
});
