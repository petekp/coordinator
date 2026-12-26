// What the projects list says about each machine, worked out from a snapshot another program writes
// about once a minute. The repo's README.md lists the snapshot's fields. Pure: it reads nothing from the app itself.

import { firstRed, isUnread, problemRing, readings } from "./machine-readings.js";
import { slotRows, takenSlots } from "./machine-slots.js";

const VERSION = 1;
const MINUTE_MS = 60000;
const OLD_AFTER_MS = 5 * MINUTE_MS;
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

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
  disk_total_gb: isNumberOrMissing,
  memory_pressure: isTextOrMissing,
  power: orMissing(objectWith({ percent: isNumberOrMissing })),
  problems: listOf(objectWith({ text: isText })),
  slots: listOf(objectWith({
    kind: isText,
    total: isNumberOrMissing,
    free: isNumberOrMissing,
    holders: listOf(objectWith({ terminal: isTextOrMissing, label: isTextOrMissing, folder: isTextOrMissing })),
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

// A reading as the row shows it: its ring's icon and value, in the ring's color.
const shownAs = ({ icon, value, tone }, text) => ({ icon, value, tone, text });

function busyPart(machine) {
  const [processor] = readings(machine);
  return processor.tone === "unread" ? { text: "Busy", tone: "watch" } : shownAs(processor, processor.about);
}

// The first listed problem, or else the first red ring.
function problemPart(machine) {
  const problem = machine.problems?.[0];
  if (problem) {
    const ring = problemRing(machine, problem);
    return ring ? shownAs(ring, problem.text) : { text: problem.text, tone: "watch" };
  }
  const red = firstRed(machine);
  return red ? shownAs(red, red.inWords) : null;
}

// What a machine's row says, as `parts` with a tone each: warnings, then each kind of slot with some
// taken. A part with an `icon` shows it with its `value`, and `text` says it in the tooltip.
// `isCurrent` is false when the values are from an earlier time, and `about` then says why in full.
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
      parts: [{ text: minutes ? `No answer for ${minutes} min` : "No answer", tone: "watch" }],
      about: minutes ? `No answer for ${inWords(minutes)}` : "No answer",
    };
  }
  const warnings = [machine.busy ? busyPart(machine) : null, problemPart(machine)].filter(Boolean);
  const parts = [...warnings, ...takenSlots(machine)];
  const nothingElse = { text: isUnread(machine) ? "Not read" : "Room", tone: "quiet" };
  return { isCurrent: true, parts: parts.length ? parts : [nothingElse] };
}

// A terminal's address as this computer's Herdr writes it. `herdrNames` maps a machine's id in the
// snapshot to its name in Herdr, "" for this computer.
export function herdrAddress(address, herdrNames) {
  const [id, terminal] = address.split("/");
  const name = herdrNames[id] ?? id;
  return name ? `${name}/${terminal}` : terminal;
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
    const key = project ? `project ${project.id}` : i;
    const { cores, memory } = rows.get(key) ?? { cores: 0, memory: 0 };
    rows.set(key, { name: project?.name ?? entry.name ?? "Unknown session", project, cores: plus(cores, entry.cores), memory: plus(memory, entry.memory_gb) });
  });
  return [...rows.values()].sort((a, b) => (b.cores ?? -1) - (a.cores ?? -1))
    .map(({ name, project, cores, memory }) => ({ name, project, cores: coresWords(cores), memory: memoryWords(memory) }));
}

const twoDigits = (n) => String(n).padStart(2, "0");

// "at 15:41", or "on Dec 20 at 15:41" on another day.
function whenRead(time, now) {
  const read = new Date(time);
  const isToday = read.toDateString() === new Date(now).toDateString();
  const clock = `at ${twoDigits(read.getHours())}:${twoDigits(read.getMinutes())}`;
  return isToday ? clock : `on ${MONTHS[read.getMonth()]} ${read.getDate()} ${clock}`;
}

// The last readings of a machine that isn't answering, with no color, since they don't say how it is doing now.
function lastReadings(machine) {
  return isUnread(machine) ? [] : readings(machine).map((r) => ({ ...r, tone: r.tone === "unread" ? "unread" : "old" }));
}

// What a machine's open details show. A machine with no current reading keeps its last readings. Its
// slots and top list are left out, since they say what was running then.
export function machineDetails(snapshot, machine, now, projectOf, projectAt = () => null) {
  const status = machineStatus(snapshot, machine, now);
  const read = machine.read_at ? whenRead(machine.read_at, now) : null;
  return {
    name: machine.name,
    status,
    read,
    problems: (machine.problems ?? []).filter((p) => !problemRing(machine, p)).map((p) => ({ text: p.text, tone: status.isCurrent ? "watch" : "quiet" })),
    rings: status.isCurrent ? readings(machine) : lastReadings(machine),
    slots: status.isCurrent ? slotRows(machine, projectOf, projectAt) : [],
    top: status.isCurrent ? topRows(machine, projectOf) : [],
  };
}
