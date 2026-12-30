// The icon that a project gets when it is created from the New project menu.

import { setShared, shared, spaces } from "herdr";
import { askForFirstIcon } from "./project-icons.js";
import { withoutEndSlash } from "./start-programs.js";

const WANTED = "space.icon-for-new";
// Projects that the menu has asked for and whose Space the list has yet to see. The app does not say which Space it made.
const EXPECTED = "space.icon-expected";
const EXPECTED_MS = 120000;

export const wantsIcon = () => shared(WANTED) ?? true;
export const setWantsIcon = (isWanted) => setShared(WANTED, isWanted);

// Call this before the Space is made. `shownName` is the Space's name; `name` is what the person typed, or "".
export function expectProject({ shownName, name, folder, machine, programs }) {
  const before = spaces().map((s) => s.id);
  setShared(EXPECTED, [...(shared(EXPECTED) ?? []), { shownName, name, folder, machine, programs, before, at: Date.now() }]);
}

// The app shows a new Space at once on the screen that made it, and on no other. So one that is not shown here can be
// another computer's.
function isFor(project, space) {
  const isNew = !project.before.includes(space.id);
  const hasItsName = space.named && space.name === project.shownName && space.machine === project.machine;
  return space.active && isNew && hasItsName;
}

// With no folder typed, the app picks the folder.
const isInItsFolder = (project, space) => !project.folder || withoutEndSlash(project.folder) === withoutEndSlash(space.folder);

// One folder can be written in several ways, such as /tmp/a and /private/tmp/a. So the folder only chooses between several.
function spaceOf(project) {
  const found = spaces().filter((space) => isFor(project, space));
  return found.length > 1 ? found.find((space) => isInItsFolder(project, space)) : found[0];
}

// The list's part: asks for the icon of each expected project whose Space has appeared.
export function drawNewProjects() {
  const saved = shared(EXPECTED) ?? [];
  if (!saved.length) return;
  const expected = saved.filter((project) => Date.now() - project.at < EXPECTED_MS);
  const made = expected.map(spaceOf).find(Boolean);
  const its = expected.filter((p) => made && spaceOf(p)?.id === made.id);
  // An earlier project whose Space was never made must not take a later one's place.
  const project = its.findLast((p) => isInItsFolder(p, made)) ?? its.at(-1);
  const rest = expected.filter((p) => p !== project).map((p) => (made ? { ...p, before: [...p.before, made.id] } : p));
  if (rest.length !== saved.length) setShared(EXPECTED, rest);
  if (project) askForFirstIcon(made.id, { ...project, openedIn: made.folder });
}
