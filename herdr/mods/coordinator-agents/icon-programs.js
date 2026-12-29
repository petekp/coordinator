// The programs on this computer that can draw an icon, and the companies whose models they send text to.

import { knownProgramsOn } from "./start-programs.js";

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

export const scriptNames = (drawers) => drawers.map((d) => d.script);

// Who gets the text, such as "Google through agy, or OpenAI or Anthropic if that fails".
export function readersOf([first, ...others]) {
  return others.length ? `${first.through}, or ${others.map((d) => d.company).join(" or ")} if that fails` : first.through;
}
