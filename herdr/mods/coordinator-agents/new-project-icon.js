// The icon that a project gets when it is created from the New project menu.

import { setShared, shared, spaces } from "herdr";
import { askForFirstIcon } from "./project-icons.js";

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

const isFor = (project, space) => space.named && space.name === project.shownName && space.machine === project.machine && !project.before.includes(space.id);

// The list's part: asks for the icon of each expected project whose Space has appeared.
export function drawNewProjects() {
  const saved = shared(EXPECTED) ?? [];
  if (!saved.length) return;
  let expected = saved.filter((project) => Date.now() - project.at < EXPECTED_MS);
  const claimed = [];
  for (const space of spaces()) {
    const possible = expected.filter((project) => isFor(project, space));
    // Two projects can have one name. An earlier one whose Space was never made must not take a later one's place.
    const project = possible.findLast((p) => p.folder === space.folder) ?? possible.at(-1);
    if (!project) continue;
    claimed.push([space.id, project]);
    expected = expected.filter((p) => p !== project).map((p) => ({ ...p, before: [...p.before, space.id] }));
  }
  if (expected.length !== saved.length) setShared(EXPECTED, expected);
  for (const [spaceId, project] of claimed) askForFirstIcon(spaceId, project);
}
