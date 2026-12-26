// The four readings that a machine's details draw as rings, worked out from the snapshot. Pure.
// Each has the `percent` its ring fills, null for an empty ring, and a tone: `good`, `watch`, `bad`
// or `unread`.

const TIGHT_PROCESSOR_PERCENT = 85;
const LOW_BATTERY_PERCENT = 30;
const MEMORY = {
  normal: { value: "Fine", percent: 33, tone: "good" },
  warning: { value: "Short", percent: 66, tone: "watch" },
  critical: { value: "Very short", percent: 100, tone: "bad", inRow: "Memory very short" },
};

const unread = (icon) => ({ icon, value: "Not read", label: icon, about: "Not read", percent: null, tone: "unread" });

function processor({ cpu_percent, cores, busy }) {
  if (cpu_percent == null) return unread("processor");
  const percent = Math.round(cpu_percent);
  const isTight = busy || percent >= TIGHT_PROCESSOR_PERCENT;
  const used = cores == null ? `${percent}% in use` : `${percent}% of ${cores} cores`;
  return {
    icon: "processor", value: `${percent}%`, label: busy ? "busy" : "processor", about: busy ? `Busy, ${used}` : used,
    percent, tone: isTight ? "watch" : "good",
  };
}

function memory({ memory_pressure }) {
  const reading = MEMORY[memory_pressure];
  return reading ? { icon: "memory", label: "memory", about: reading.value, ...reading } : unread("memory");
}

function disk({ disk_available_gb, disk_total_gb }, isLow) {
  if (disk_available_gb == null) return unread("disk");
  const available = `${Math.round(disk_available_gb)} GB`;
  const hasTotal = disk_total_gb > 0;
  return {
    icon: "disk", value: available, label: isLow ? "disk low" : "disk free",
    about: hasTotal ? `${available} available of ${Math.round(disk_total_gb)} GB` : `${available} available`,
    percent: hasTotal ? 100 - (disk_available_gb / disk_total_gb) * 100 : null, tone: isLow ? "bad" : "good",
  };
}

function power({ source, percent, charging }, hasProblem) {
  if (!source) return unread("power");
  const isOnBattery = source === "battery";
  const state = isOnBattery ? "On battery" : charging ? "Charging" : "Plugged in";
  const charge = percent == null ? null : Math.round(percent);
  const isLow = isOnBattery && charge !== null && charge < LOW_BATTERY_PERCENT;
  const shared = { icon: isOnBattery ? "battery" : "power", tone: isLow ? "bad" : hasProblem ? "watch" : "good" };
  // A desktop computer has no charge, and all the power it needs.
  if (charge === null) return { ...shared, value: state, label: "power", about: state, percent: isOnBattery ? null : 100 };
  return { ...shared, value: `${charge}%`, label: state.toLowerCase(), about: `${state}, ${charge}%`, percent: charge, inRow: `Battery ${charge}%` };
}

// `problem` is the kind of problem that a reading's ring stands for. `inRow` is what the machine's
// row says when the ring is red and the snapshot lists no problem. Only a listed problem makes the disk's ring red.
export function readings(machine) {
  const kinds = new Set((machine.problems ?? []).map((p) => p.kind));
  return [
    { name: "Processor", ...processor(machine) },
    { name: "Memory", problem: "memory_pressure", ...memory(machine) },
    { name: "Disk", problem: "disk", ...disk(machine, kinds.has("disk")) },
    { name: "Power", problem: "battery", ...power(machine.power ?? {}, kinds.has("battery")) },
  ];
}

export const isUnread = (machine) => readings(machine).every((r) => r.tone === "unread");

// What the row says for the first red ring, or null when none is red.
export const firstRed = (machine) => readings(machine).find((r) => r.tone === "bad")?.inRow ?? null;

// The tone of the ring that shows this problem, or null when no ring does.
export function ringTone(machine, problem) {
  const tone = readings(machine).find((r) => r.problem && r.problem === problem.kind)?.tone;
  return tone === "watch" || tone === "bad" ? tone : null;
}
