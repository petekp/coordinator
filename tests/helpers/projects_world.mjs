import { buildProjects } from "../../herdr/mods/coordinator-agents/projects.js";
import { rowsOf } from "../../herdr/mods/coordinator-agents/project-rows.js";

const CLAUDE = { key: "claude", name: "Claude Code", agent: true, shell: false };
const ZSH = { key: "shell", name: "zsh", agent: false, shell: true };
export const coordinator = (labels = {}) => ({ "fleet.role": "coordinator", ...labels });

export function world(spaces) {
  const data = { spaces: [], agents: [], terminals: [], panes: [], names: new Map() };
  spaces.forEach(({ id, name = id, machine = null, tabs = [], parked = [] }, i) => {
    data.spaces.push({
      id, name, named: true, machine, index: i + 1, folder: "/code",
      tabs: tabs.map((tab, at) => ({ id: tab.id ?? `tab-${tab.address}`, index: at + 1, name: tab.name ?? tab.address ?? tab.id, named: true, settled: Boolean(tab.settled) })),
    });
    for (const tab of tabs.filter((t) => t.mod)) data.panes.push({ pane: `pane-${tab.id}`, tab: tab.id, mod: tab.mod, terminal: null, title: tab.mod, name: null });
    for (const tab of tabs.flatMap((t) => [t, ...(t.beside ?? []).map((b) => ({ ...b, in: `tab-${t.address}` }))])) {
      if (!tab.address) continue;
      const program = tab.shell ? ZSH : CLAUDE;
      const place = { pane: `pane-${tab.address}`, tab: tab.in ?? `tab-${tab.address}`, program };
      data.panes.push({ ...place, name: tab.paneName ?? null, terminal: tab.address, title: "", cwd: "/code/demo" });
      data.terminals.push({ address: tab.address, name: tab.runName ?? null, state: "live", parent: tab.parent ?? null, labels: tab.labels ?? {}, program, status: tab.status, report: tab.report, records: tab.records });
      if (tab.shell || tab.silent) continue;
      data.agents.push({ ...place, address: tab.address, space: id, status: tab.status ?? "idle" });
      data.names.set(tab.address, tab.name ?? tab.address);
    }
    for (const t of parked) data.terminals.push({ state: "live", labels: {}, program: CLAUDE, status: "idle", ...t });
  });
  return buildProjects(data);
}

export const kids = (node) => node.kids.map((k) => k.id);
export const shown = (project, hand = new Map()) => rowsOf(project, hand).map((r) => r.node.id);

export const studio = () => world([{
  id: "studio",
  tabs: [
    { address: "web", labels: coordinator({ "fleet.parent": "chief" }) },
    { address: "app", labels: coordinator({ "fleet.parent": "chief" }) },
    { address: "chief", labels: coordinator() },
    { address: "scout", labels: { "fleet.parent": "chief" } },
    { address: "fix", parent: "web", labels: { "fleet.parent": "web" } },
    { address: "server", shell: true },
  ],
}])[0];
