import test from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";
import { herdrAddress, machineDetails, machineStatus, parseHerdrNames, parseSnapshot } from "../herdr/mods/coordinator-agents/machine-glance.js";

const MODULES = {
  "gpui-kit": ["div", "image", "svg", "Background", "PathBuilder"],
  "gpui-base": ["Popup", "h_flex", "v_flex"],
  herdr: ["appHome", "checking", "exec", "home", "notify", "openOverlay", "pickFiles", "readTextFile", "setShared", "settings", "shared", "watchFolder", "writeTextFile"],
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

const disk = {};
const SNAPSHOT_FILE = "/home/.local/state/machine-glance/snapshot.json";
const NAMES_FILE = "/app/machine-glance.json";
globalThis.stubs = {
  div: element, h_flex: element, v_flex: element, Popup: { new: element },
  appHome: () => "/app", home: () => "/home", checking: () => false, settings: () => ({ dark: true }),
  readTextFile: async (path) => disk[path] ?? null,
  watchFolder: () => Object.assign(new Promise(() => {}), { cancel: () => {} }),
};
const { MachineStrip } = await import("../herdr/mods/coordinator-agents/machine-strip.js");
const THEME = Object.fromEntries(["dim", "muted", "foreground", "hover", "popover"].map((name) => [name, "#808080"]));

const NOW = Date.parse("2026-03-04T15:41:30-08:00");
const minutesAgo = (minutes) => new Date(NOW - minutes * 60000).toISOString();
const slot = (kind, total, free) => ({ kind, total, free, holders: total === null ? null : [] });

function reading(machine = {}, { writtenAgo = 0 } = {}) {
  const studio = { id: "studio", name: "Studio", reach: "ok", read_at: minutesAgo(writtenAgo), busy: false, problems: [], slots: [slot("vm", 1, 1), slot("chrome", 3, 3)], ...machine };
  return { version: 1, written_at: minutesAgo(writtenAgo), machines: [studio] };
}

function rowSays(machine, options) {
  const snapshot = reading(machine, options);
  return machineStatus(snapshot, snapshot.machines[0], NOW).parts.map((p) => p.text).join(" · ");
}

function detailsOf(machine, projectOf = () => null) {
  const snapshot = reading(machine);
  return machineDetails(snapshot, snapshot.machines[0], NOW, projectOf);
}

const battery = { kind: "battery", text: "On battery, 78%" };
const swap = { kind: "swap", text: "Swap at 21 GB" };
const noVM = [slot("vm", 1, 0), slot("chrome", 3, 1)];
const noneFree = [slot("vm", 1, 0), slot("chrome", 3, 0)];

const ROWS = [
  ["Room", {}],
  ["Room", { slots: [slot("vm", null, null), slot("chrome", null, null)] }],
  ["Room", { slots: [slot("gpu", 1, 0), slot("xcodebuild", 1, 0)] }],
  ["Room", { slots: null, problems: null, busy: null }],
  ["No VM free", { slots: noVM }],
  ["No VM or Chrome free", { slots: noneFree }],
  ["Busy", { busy: true, slots: noVM }],
  ["On battery, 78%", { problems: [battery, swap], slots: noVM }],
  ["Busy · On battery, 78%", { busy: true, problems: [battery] }],
  ["No answer for 15 min", { reach: "no_answer", read_at: minutesAgo(15.5), busy: true, problems: [battery] }],
  ["No answer", { reach: "no_answer", read_at: null }],
  ["Away", { reach: "away", read_at: minutesAgo(600), busy: true, problems: [battery] }],
];
for (const [words, machine] of ROWS) {
  test(`a row says "${words}" for ${JSON.stringify(machine)}`, () => assert.equal(rowSays(machine), words));
}

test("every row says how old the reading is once the file is over 5 minutes old", () => {
  assert.equal(rowSays({ busy: true }, { writtenAgo: 5 }), "Busy");
  assert.equal(rowSays({ busy: true, problems: [battery] }, { writtenAgo: 12.5 }), "No reading for 12 min");
  assert.equal(rowSays({ reach: "away" }, { writtenAgo: 12.5 }), "No reading for 12 min");
});

test("details leave out what could not be read", () => {
  const unread = { cores: 16, cpu_percent: null, memory_pressure: null, disk_available_gb: null, power: null, slots: [slot("vm", null, null)], top: null };
  const { facts, slots, top } = detailsOf(unread);
  assert.deepEqual([facts, slots, top], [[], [], []]);
  const [entry] = detailsOf({ top: [{ name: "WindowServer", cores: 0.2, memory_gb: null }] }).top;
  assert.equal(entry.memory, null);
});

test("details name a terminal's project, and add up one project's terminals", () => {
  const projectOf = (address) => ({ "studio/a1": "Bakery", "studio/a2": "Bakery" })[address] ?? null;
  const { slots, top } = detailsOf({
    slots: [{ kind: "chrome", total: 3, free: 1, holders: [{ terminal: "studio/a1", label: "agent-a1" }, { terminal: "studio/b7", label: "agent-b7" }] }],
    top: [{ name: "Browser", cores: 1.5, memory_gb: 4 }, { terminal: "studio/a1", cores: 1.2, memory_gb: 2 }, { terminal: "studio/a2", cores: 0.8, memory_gb: 1 }],
  }, projectOf);
  assert.equal(slots[0].value, "1 of 3 free · Bakery, agent-b7");
  assert.deepEqual(top, [{ name: "Bakery", cores: "2 cores", memory: "3 GB" }, { name: "Browser", cores: "1.5 cores", memory: "4 GB" }]);
});

test("a problem with no line of its own in the details is listed above them", () => {
  const { facts, problems } = detailsOf({ problems: [battery, swap], power: { source: "battery", percent: 78, charging: false } });
  assert.deepEqual(problems, ["Swap at 21 GB"]);
  assert.deepEqual(facts.map((f) => [f.value, f.isProblem]), [["On battery, 78%", true]]);
});

test("a machine that isn't answering keeps its last facts without its slots or programs", () => {
  const { facts, slots, top } = detailsOf({ reach: "no_answer", read_at: minutesAgo(15), disk_available_gb: 409, top: [{ name: "Browser", cores: 1, memory_gb: 4 }] });
  assert.deepEqual(facts.map((f) => f.value), ["409 GB available"]);
  assert.deepEqual([slots, top], [[], []]);
});

test("addresses use this computer's Herdr names for the machines", () => {
  const names = { studio: "", mini: "den" };
  assert.deepEqual(["studio/a1", "mini/a1", "laptop/a1"].map((a) => herdrAddress(a, names)), ["a1", "den/a1", "laptop/a1"]);
});

test("a top entry with no core count shows none, and makes its project's total unknown", () => {
  const { top } = detailsOf({
    top: [{ terminal: "studio/a1", cores: 1.2, memory_gb: 2 }, { terminal: "studio/a2", cores: null, memory_gb: 1 }, { name: "Browser", cores: 0.4, memory_gb: 4 }, { name: "System", cores: null, memory_gb: null }],
  }, (address) => (address.startsWith("studio/a") ? "Bakery" : null));
  assert.deepEqual(top, [
    { name: "Browser", cores: "0.4 cores", memory: "4 GB" },
    { name: "Bakery", cores: null, memory: "3 GB" },
    { name: "System", cores: null, memory: null },
  ]);
});

test("a tiny amount never reads as 0", () => {
  const { top } = detailsOf({ top: [{ name: "System", cores: 0.02, memory_gb: 0.03 }] });
  assert.deepEqual(top, [{ name: "System", cores: "under 0.1 cores", memory: null }]);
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
  ["a null top entry", textOf({ top: [null] })],
  ["a core count in words", textOf({ top: [{ name: "Browser", cores: "two", memory_gb: 1 }] })],
];
for (const [what, text] of MALFORMED) {
  test(`a snapshot with ${what} is refused`, () => assert.throws(() => parseSnapshot(text)));
}

test("a slot of an unknown kind is shown under its own name", () => {
  const snapshot = parseSnapshot(textOf({ slots: [slot("printer", 2, 1)] }));
  assert.deepEqual(machineDetails(snapshot, snapshot.machines[0], NOW, () => null).slots, [{ label: "printer", value: "1 of 2 free" }]);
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
});

test("a redraw that fails gives no rows instead of throwing", (t) => {
  t.mock.method(console, "log", () => {});
  const strip = new MachineStrip({ spawn: () => {} });
  strip.snapshot = reading();
  assert.equal(strip.render({}, [], false), null);
  assert.deepEqual(strip.render(THEME, [], false).words.slice(0, 1), ["Studio"]);
});
