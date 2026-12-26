// Who has each of a machine's slots, worked out from the snapshot. Pure.
// `projectOf` gives the project of a terminal in the snapshot, or null, and `projectAt` that of a folder.

// Every slot kind, in the order the row and the details list them. `noun` names one in a row's tooltip.
const SLOT_KINDS = [
  { kind: "chrome", label: "Headless Chrome", noun: "headless Chrome" },
  { kind: "vm", label: "Virtual machines", noun: "VM" },
  { kind: "gpu", label: "Graphics tests", noun: "graphics test slot" },
  { kind: "xcodebuild", label: "Xcode builds", noun: "Xcode build slot" },
];
// More squares than this would not fit beside the kind's name.
const MOST_SQUARES = 6;

// The most pixels a character of each kind takes in Geist, Herdr's default font, at a row's 12.5px.
const CHARACTER_WIDTHS = [[/[ijlI ,.·]/, 3.4], [/[rft1-]/, 5.2], [/[mwMW%]/, 11.8], [/[0-9]/, 8.3], [/[a-z]/, 7.4]];
const OTHER_CHARACTER_WIDTH = 9.3;
const widthOf = (character) => CHARACTER_WIDTHS.find(([kind]) => kind.test(character))?.[1] ?? OTHER_CHARACTER_WIDTH;
export const textWidth = (text) => [...text].reduce((sum, character) => sum + widthOf(character), 0);
export const ROW_ICON = 14;
// Between an icon and its number, for a slot kind and for a reading.
export const SLOT_ICON_GAP = 4;
export const READING_ICON_GAP = 3;
// Between the parts of a row.
export const PART_GAP = 11;

const partWidth = ({ icon, value, text, isSlot }) => (icon ? ROW_ICON + (isSlot ? SLOT_ICON_GAP : READING_ICON_GAP) + textWidth(value) : textWidth(text));
const partsWidth = (parts) => parts.reduce((sum, part) => sum + partWidth(part), Math.max(0, parts.length - 1) * PART_GAP);

// The parts of a row that fit in `room` pixels. Warnings stay and slot kinds drop from the end. With
// room for one warning only, the one after "Busy" says more. `isCramped` is true when not even its
// icon and number fit, so the machine's name has to give way.
export function fitted(parts, room) {
  let shown = parts.filter((part) => !part.isSlot);
  while (shown.length > 1 && partsWidth(shown) > room) shown = shown.slice(1);
  for (const slot of parts.filter((part) => part.isSlot)) {
    if (partsWidth([...shown, slot]) > room) break;
    shown = [...shown, slot];
  }
  return { shown, isCramped: Boolean(shown[0]?.icon) && partWidth(shown[0]) > room };
}

const isRead = (slot) => slot.total != null && slot.free != null;
const sumOf = (slots, amount) => slots.reduce((sum, slot) => sum + amount(slot), 0);

// The row's part for each kind of slot with some taken. A kind that could not be read is left out.
export function takenSlots(machine) {
  return SLOT_KINDS.flatMap(({ kind, noun }) => {
    const slots = (machine.slots ?? []).filter((s) => s.kind === kind && isRead(s));
    const total = sumOf(slots, (s) => s.total);
    const taken = sumOf(slots, (s) => s.total - s.free);
    if (taken <= 0) return [];
    const text = total === 1 ? `the only ${noun} taken` : `${taken} of ${total} ${noun}s taken`;
    return [{ isSlot: true, icon: kind, value: String(taken), text, tone: taken >= total ? "strong" : "quiet" }];
  });
}

const foldersOf = (path) => (path ?? "").split("/").filter(Boolean);
const startsWith = (path, start) => start.every((folder, i) => folder === path[i]);

// How many of a job's folders a project's own folder accounts for, or 0. A job in
// `<parent>/worktrees/<repo>` belongs to the project at `<parent>/<repo>`.
function matchedDepth(job, own) {
  if (!own.length) return 0;
  if (startsWith(job, own)) return own.length;
  const worktrees = [...own.slice(0, -1), "worktrees", own.at(-1)];
  return startsWith(job, worktrees) ? worktrees.length : 0;
}

// The project that a job running in `folder` belongs to, or null. The deepest match wins.
export function folderProject(projects, folder) {
  const job = foldersOf(folder);
  let found = null;
  let depth = 0;
  for (const project of projects) {
    const matched = matchedDepth(job, foldersOf(project.folder));
    if (matched > depth) [found, depth] = [project, matched];
  }
  return found;
}

function holder({ terminal, label, folder }, projectOf, projectAt) {
  const project = (terminal ? projectOf(terminal) : null) ?? (folder ? projectAt(folder) : null);
  const name = project?.name || label || "Unknown session";
  return { project, name, about: project && label ? `${name}: ${label}` : name };
}

// One for each taken slot. A slot can be taken with no holder listed.
function holdersOf(slot, projectOf, projectAt) {
  const listed = (slot.holders ?? []).map((h) => holder(h, projectOf, projectAt));
  const unlisted = Math.max(0, slot.total - slot.free - listed.length);
  return [...listed, ...Array.from({ length: Math.min(unlisted, MOST_SQUARES) }, () => holder({}, projectOf, projectAt))];
}

// A kind with too many slots to draw has a `count` in words in place of its squares.
function slotRow(slot, projectOf, projectAt) {
  const { kind, total, free } = slot;
  const known = SLOT_KINDS.find((k) => k.kind === kind);
  const row = { icon: known ? kind : null, label: known?.label ?? kind };
  if (total > MOST_SQUARES) return { ...row, count: `${free} of ${total} free`, holders: [], free: 0 };
  const holders = holdersOf(slot, projectOf, projectAt).slice(0, MOST_SQUARES);
  return { ...row, count: null, holders, free: Math.max(0, total - holders.length) };
}

export function slotRows(machine, projectOf, projectAt) {
  const place = (slot) => {
    const at = SLOT_KINDS.findIndex((k) => k.kind === slot.kind);
    return at < 0 ? SLOT_KINDS.length : at;
  };
  return (machine.slots ?? []).filter(isRead)
    .sort((a, b) => place(a) - place(b))
    .map((slot) => slotRow(slot, projectOf, projectAt));
}
