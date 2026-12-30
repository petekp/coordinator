// The programs on this computer that can draw an icon, and the companies whose models they send text to.

import { knownProgramsOn, programsOn } from "./start-programs.js";

// In the order they are tried. `script`: the program's name in make_icon.py.
const DRAWERS = [
  { key: "antigravity", script: "agy", company: "Google", through: "Google through agy" },
  { key: "codex", script: "codex", company: "OpenAI", through: "OpenAI through Codex" },
  { key: "claude", script: "claude", company: "Anthropic", through: "Anthropic through Claude Code" },
];

// A menu reads this once, names these companies, and passes the same list on to the scripts.
export function iconDrawers() {
  const installed = new Set(knownProgramsOn(null).map((p) => p.key));
  return DRAWERS.filter((d) => installed.has(d.key));
}

// Looks again, since a look can fail.
export async function findIconDrawers() {
  await programsOn(null);
  return iconDrawers();
}

export const scriptNames = (drawers) => drawers.map((d) => d.script);

// Who gets the text, such as "Google through agy, or OpenAI or Anthropic if that fails".
export function readersOf([first, ...others]) {
  return others.length ? `${first.through}, or ${others.map((d) => d.company).join(" or ")} if that fails` : first.through;
}

export const NOTHING_SENT = "Sends nothing. The project shows its letter.";
export const PRIVATE_FOLDER = "Sends nothing for a private folder. The project shows its letter.";

// What a new project's icon sends, and to whom. Codex gets no README: see icon_programs.py.
export function newProjectNote(drawers, sendsLogo) {
  const readers = drawers.filter((d) => d.key !== "codex");
  if (!readers.length) return `Sends its name to ${readersOf(drawers)}.`;
  const sent = `Sends its ${sendsLogo ? "name, README and logo" : "name and README"} to ${readersOf(readers)}.`;
  if (readers.length === drawers.length) return sent;
  return `${sent} OpenAI may get its ${sendsLogo ? "name, logo" : "name"} and description.`;
}
