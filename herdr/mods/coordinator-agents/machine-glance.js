// What the projects list says about each machine, worked out from a snapshot another program writes
// about once a minute. The repo's README.md lists the snapshot's fields. Pure: it reads nothing from the app itself.

const VERSION = 1;
const MINUTE_MS = 60000;
const OLD_AFTER_MS = 5 * MINUTE_MS;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

// The slot kinds a machine's row names when all are taken.
const SHOWN_WHEN_FULL = { vm: "VM", chrome: "Chrome" };
// Every slot kind, in the order the details list them. A machine with one of an `isSingle` kind
// says "Free" in place of "1 of 1 free".
const SLOT_KINDS = [
  { kind: "chrome", label: "Headless Chrome" },
  { kind: "vm", label: "Virtual machines" },
  { kind: "gpu", label: "GPU", isSingle: true },
  { kind: "xcodebuild", label: "Xcode builds", isSingle: true },
];
const MEMORY = { normal: "Not short", warning: "Getting short", critical: "Short" };

const isObject = (value) => typeof value === "object" && value !== null && !Array.isArray(value);
const isText = (value) => typeof value === "string" && value !== "";
const isTime = (value) => isText(value) && !Number.isNaN(Date.parse(value));
const orMissing = (isValid) => (value) => value == null || isValid(value);
const isTextOrMissing = orMissing((value) => typeof value === "string");
const isNumberOrMissing = orMissing(Number.isFinite);
const listOf = (isEntry) => orMissing((value) => Array.isArray(value) && value.every(isEntry));
const objectWith = (fields) => (value) => isObject(value) && Object.entries(fields).every(([key, isValid]) => isValid(value[key]));

const isMachine = objectWith({
  id: isText,
  name: isText,
  read_at: orMissing(isTime),
  cores: isNumberOrMissing,
  cpu_percent: isNumberOrMissing,
  disk_available_gb: isNumberOrMissing,
  memory_pressure: isTextOrMissing,
  power: orMissing(objectWith({ percent: isNumberOrMissing })),
  problems: listOf(objectWith({ text: isText })),
  slots: listOf(objectWith({
    kind: isText,
    total: isNumberOrMissing,
    free: isNumberOrMissing,
    holders: listOf(objectWith({ terminal: isTextOrMissing, label: isTextOrMissing })),
  })),
  top: listOf(objectWith({ terminal: isTextOrMissing, name: isTextOrMissing, cores: isNumberOrMissing, memory_gb: isNumberOrMissing })),
});

// Throws unless every value the list shows has the type it needs, so nothing that draws checks again.
export function parseSnapshot(text) {
  const snapshot = JSON.parse(text);
  const isReadable = isObject(snapshot) && snapshot.version === VERSION && isTime(snapshot.written_at) && Array.isArray(snapshot.machines);
  if (!isReadable) throw new Error(`The machine snapshot is not in version ${VERSION}'s format.`);
  const wrongAt = snapshot.machines.findIndex((machine) => !isMachine(machine));
  if (wrongAt >= 0) throw new Error(`Machine ${wrongAt + 1} in the snapshot has a missing or wrong value.`);
  return snapshot;
}

export function parseHerdrNames(text) {
  const names = JSON.parse(text);
  const isReadable = isObject(names) && Object.values(names).every((name) => typeof name === "string");
  if (!isReadable) throw new Error("The file of Herdr's machine names must map each machine's id to a name.");
  return names;
}

const minutesSince = (time, now) => Math.max(1, Math.floor((now - Date.parse(time)) / MINUTE_MS));
const inWords = (minutes) => (minutes === 1 ? "1 minute" : `${minutes} minutes`);

// A slot that could not be read has a null total, so it is never full.
const isFull = (slot) => slot.total > 0 && slot.free === 0;

function fullSlots(machine) {
  const full = new Set((machine.slots ?? []).filter(isFull).map((s) => s.kind));
  const words = Object.entries(SHOWN_WHEN_FULL).filter(([kind]) => full.has(kind)).map(([, word]) => word);
  return words.length ? `No ${words.join(" or ")} free` : null;
}

// What a machine's row says: one or two `parts`, each with a tone. `isCurrent` is false when the
// values are from an earlier time, and `about` then says why in full.
export function machineStatus(snapshot, machine, now) {
  const isOld = now - Date.parse(snapshot.written_at) > OLD_AFTER_MS;
  if (isOld) {
    const minutes = minutesSince(snapshot.written_at, now);
    return { isCurrent: false, parts: [{ text: `No reading for ${minutes} min`, tone: "old" }], about: `No reading for ${inWords(minutes)}` };
  }
  if (machine.reach === "away") return { isCurrent: false, parts: [{ text: "Away", tone: "old" }], about: "Away" };
  if (machine.reach === "no_answer") {
    const minutes = machine.read_at ? minutesSince(machine.read_at, now) : null;
    return {
      isCurrent: false,
      parts: [{ text: minutes ? `No answer for ${minutes} min` : "No answer", tone: "problem" }],
      about: minutes ? `No answer for ${inWords(minutes)}` : "No answer",
    };
  }
  const busy = machine.busy ? [{ text: "Busy", tone: "busy" }] : [];
  const problem = machine.problems?.[0];
  if (problem) return { isCurrent: true, parts: [...busy, { text: problem.text, tone: "problem" }] };
  return { isCurrent: true, parts: busy.length ? busy : [{ text: fullSlots(machine) ?? "Room", tone: "quiet" }] };
}

// A terminal's address as this computer's Herdr writes it. `herdrNames` maps a machine's id in the
// snapshot to its name in Herdr, "" for this computer.
export function herdrAddress(address, herdrNames) {
  const [id, terminal] = address.split("/");
  const name = herdrNames[id] ?? id;
  return name ? `${name}/${terminal}` : terminal;
}

function powerWords({ source, percent, charging }) {
  if (!source) return null;
  const state = source === "battery" ? "On battery" : charging ? "Charging" : "Plugged in";
  return percent == null ? state : `${state}, ${percent}%`;
}

function processorWords({ cpu_percent, cores }) {
  if (cpu_percent == null) return null;
  return cores == null ? `${cpu_percent}%` : `${cpu_percent}% of ${cores} cores`;
}

// Each fact names the kind of problem that colors it.
function facts(machine) {
  const kinds = new Set((machine.problems ?? []).map((p) => p.kind));
  return [
    { label: "Processor", value: processorWords(machine) },
    { label: "Memory", value: MEMORY[machine.memory_pressure] ?? null, problem: "memory_pressure" },
    { label: "Disk", value: machine.disk_available_gb == null ? null : `${machine.disk_available_gb} GB available`, problem: "disk" },
    { label: "Power", value: powerWords(machine.power ?? {}), problem: "battery" },
  ].filter((f) => f.value).map((f) => ({ ...f, isProblem: kinds.has(f.problem) }));
}

function slotRow(slot, projectOf) {
  const { label = slot.kind, isSingle = false } = SLOT_KINDS.find((k) => k.kind === slot.kind) ?? {};
  const names = (slot.holders ?? []).map((h) => (h.terminal && projectOf(h.terminal)) || h.label).filter(Boolean);
  const isOneOfAKind = isSingle && slot.total === 1;
  const count = isOneOfAKind ? (slot.free ? "Free" : "In use") : `${slot.free} of ${slot.total} free`;
  return { label, value: [count, ...(names.length ? [[...new Set(names)].join(", ")] : [])].join(" · ") };
}

function slotRows(machine, projectOf) {
  const place = (slot) => {
    const at = SLOT_KINDS.findIndex((k) => k.kind === slot.kind);
    return at < 0 ? SLOT_KINDS.length : at;
  };
  return (machine.slots ?? []).filter((s) => s.total != null && s.free != null)
    .sort((a, b) => place(a) - place(b))
    .map((slot) => slotRow(slot, projectOf));
}

const rounded = (n) => Number(n.toFixed(1));

function coresWords(cores) {
  if (cores === null) return null;
  const shown = rounded(cores);
  if (shown === 0) return "under 0.1 cores";
  return shown === 1 ? "1 core" : `${shown} cores`;
}

// The memory column has no room for "under 0.1 GB".
function memoryWords(gb) {
  if (gb === null || rounded(gb) === 0) return null;
  return `${gb >= 1 ? Math.round(gb) : rounded(gb)} GB`;
}

// A sum with an unknown part is unknown.
const plus = (sum, value) => (sum === null || value == null ? null : sum + value);

// Terminals of one project add up to one row.
function topRows(machine, projectOf) {
  const rows = new Map();
  (machine.top ?? []).forEach((entry, i) => {
    const project = entry.terminal ? projectOf(entry.terminal) : null;
    const key = project ? `project ${project}` : i;
    const { cores, memory } = rows.get(key) ?? { cores: 0, memory: 0 };
    rows.set(key, { name: project ?? entry.name ?? "Unknown session", cores: plus(cores, entry.cores), memory: plus(memory, entry.memory_gb) });
  });
  return [...rows.values()].sort((a, b) => (b.cores ?? -1) - (a.cores ?? -1))
    .map(({ name, cores, memory }) => ({ name, cores: coresWords(cores), memory: memoryWords(memory) }));
}

const twoDigits = (n) => String(n).padStart(2, "0");

// "at 15:41", or "on Dec 20 at 15:41" on another day.
function whenRead(time, now) {
  const read = new Date(time);
  const isToday = read.toDateString() === new Date(now).toDateString();
  const clock = `at ${twoDigits(read.getHours())}:${twoDigits(read.getMinutes())}`;
  return isToday ? clock : `on ${MONTHS[read.getMonth()]} ${read.getDate()} ${clock}`;
}

// What a machine's open details show. `projectOf` gives the project of a terminal in the snapshot, or
// null. A machine with no current reading keeps its last facts. Its slots and top list are left out,
// since they say what was running then.
export function machineDetails(snapshot, machine, now, projectOf) {
  const status = machineStatus(snapshot, machine, now);
  const shown = facts(machine);
  const hasOwnFact = (problem) => shown.some((f) => f.problem === problem.kind);
  const read = machine.read_at ? whenRead(machine.read_at, now) : null;
  return {
    name: machine.name,
    status,
    read,
    problems: (machine.problems ?? []).filter((p) => !hasOwnFact(p)).map((p) => p.text),
    facts: shown,
    slots: status.isCurrent ? slotRows(machine, projectOf) : [],
    top: status.isCurrent ? topRows(machine, projectOf) : [],
  };
}
