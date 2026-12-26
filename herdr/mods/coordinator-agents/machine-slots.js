// Who has each of a machine's slots, worked out from the snapshot. Pure.
// `projectOf` gives the project of a terminal in the snapshot, or null.

// The slot kinds a machine's row names when all are taken.
const SHOWN_WHEN_FULL = { vm: "VM", chrome: "Chrome" };
// Every slot kind, in the order the details list them.
const SLOT_KINDS = [
  { kind: "chrome", label: "Headless Chrome" },
  { kind: "vm", label: "Virtual machines" },
  { kind: "gpu", label: "Graphics tests" },
  { kind: "xcodebuild", label: "Xcode builds" },
];
// More squares than this would not fit beside the kind's name.
const MOST_SQUARES = 6;

// The most pixels a character of each kind takes in Geist, Herdr's default font, at a row's 12.5px.
const CHARACTER_WIDTHS = [[/[ijlI ,.·]/, 3.4], [/[rft1-]/, 5.2], [/[mwMW%]/, 11.8], [/[a-z]/, 7.4]];
const OTHER_CHARACTER_WIDTH = 9.3;
const widthOf = (character) => CHARACTER_WIDTHS.find(([kind]) => kind.test(character))?.[1] ?? OTHER_CHARACTER_WIDTH;
export const textWidth = (text) => [...text].reduce((sum, character) => sum + widthOf(character), 0);
export const ROW_ICON = 15;
export const ROW_ICON_GAP = 5;

const isRead = (slot) => slot.total != null && slot.free != null;
// A slot that could not be read has a null total, so it is never full.
const isFull = (slot) => slot.total > 0 && slot.free === 0;

function holder({ terminal, label }, projectOf) {
  const project = terminal ? projectOf(terminal) : null;
  const name = project?.name || label || "Unknown session";
  return { project, name, about: project && label ? `${name}: ${label}` : name };
}

// One for each taken slot. A slot can be taken with no holder listed.
function holdersOf(slot, projectOf) {
  const listed = (slot.holders ?? []).map((h) => holder(h, projectOf));
  const unlisted = Math.max(0, slot.total - slot.free - listed.length);
  return [...listed, ...Array.from({ length: Math.min(unlisted, MOST_SQUARES) }, () => holder({}, projectOf))];
}

function distinct(holders) {
  const keyOf = (h) => (h.project ? `project ${h.project.id}` : h.name);
  return [...new Map(holders.map((h) => [keyOf(h), h])).values()];
}

// What a row says when every slot of a kind is taken, or null. `shortText` replaces `text` when that is too long.
export function fullSlots(machine, projectOf) {
  const full = Object.keys(SHOWN_WHEN_FULL).flatMap((kind) => (machine.slots ?? []).filter((s) => s.kind === kind && isFull(s)));
  if (!full.length) return null;
  const words = [...new Set(full.map((s) => SHOWN_WHEN_FULL[s.kind]))];
  const shortText = `No ${words.join(" or ")} free`;
  const holders = distinct(full.flatMap((slot) => holdersOf(slot, projectOf)));
  const hasOneOwner = full.length === 1 && holders.length === 1 && holders[0].project !== null;
  const text = hasOneOwner ? `${holders[0].name} has ${full[0].total === 1 ? "the" : "every"} ${words[0]}` : shortText;
  return { text, shortText, holders };
}

// The words and icons that fit in `room` pixels. The icons go before any word does. `isNamed` is
// true when the words name the one holder.
export function fitted({ text, shortText = text, holders = [] }, room) {
  const words = textWidth(text) <= room ? text : shortText;
  const iconsWidth = holders.length * (ROW_ICON + ROW_ICON_GAP);
  const hasRoomForIcons = textWidth(words) + iconsWidth <= room;
  return { text: words, holders: hasRoomForIcons ? holders : [], isNamed: words !== shortText };
}

// A kind with too many slots to draw has a `count` in words in place of its squares.
function slotRow(slot, projectOf) {
  const { kind, total, free } = slot;
  const known = SLOT_KINDS.find((k) => k.kind === kind);
  const row = { icon: known ? kind : null, label: known?.label ?? kind };
  if (total > MOST_SQUARES) return { ...row, count: `${free} of ${total} free`, holders: [], free: 0 };
  const holders = holdersOf(slot, projectOf).slice(0, MOST_SQUARES);
  return { ...row, count: null, holders, free: Math.max(0, total - holders.length) };
}

export function slotRows(machine, projectOf) {
  const place = (slot) => {
    const at = SLOT_KINDS.findIndex((k) => k.kind === slot.kind);
    return at < 0 ? SLOT_KINDS.length : at;
  };
  return (machine.slots ?? []).filter(isRead)
    .sort((a, b) => place(a) - place(b))
    .map((slot) => slotRow(slot, projectOf));
}
