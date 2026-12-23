// What the sidebar holds, its width, and the switch between its full width and its rail.

import { layout, run, setShared, shared, window } from "herdr";

function find(node, id) {
  if (node?.id === id) return node;
  for (const child of node?.children ?? []) {
    const found = find(child, id);
    if (found) return found;
  }
  return null;
}

// Whether the layout on screen lists projects in place of Spaces, agents and tabs.
export function showsProjects(node = layout()) {
  const { mod, props } = node?.content ?? {};
  const isProjectsList = mod === "coordinator-agents" && props?.view === "projects";
  return isProjectsList || (node?.children ?? []).some((child) => showsProjects(child));
}

export const sidebarWidth = () => find(layout(), "sidebar")?.size?.px ?? Infinity;

// The sidebar's rail goes by its width, not a flag: dragging its edge narrows it too.
export const narrow = () => sidebarWidth() < 160;

// To the rail (on macOS wide enough for the traffic lights), or back to the width it had.
export function toggleSidebar() {
  const width = find(layout(), "sidebar")?.size?.px;
  if (!narrow()) setShared("sidebar.width", width);
  // Mods edited before the rail went by width still read the flag.
  setShared("sidebar.collapsed", !narrow());
  run("layout.resize", { id: "sidebar", px: narrow() ? (shared("sidebar.width") ?? 268) : window()?.platform === "macos" ? 76 : 44 });
}
