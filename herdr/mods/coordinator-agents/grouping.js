// Pure tree-grouping and Cmd-K jumper helpers for coordinator-agents.

export const machineOf = (address) => (typeof address === "string" && address.includes("/") ? address.split("/")[0] : "");

function qualifyAddress(raw, machine) {
  if (!raw || typeof raw !== "string") return null;
  if (raw.includes("/")) return machineOf(raw) === machine ? raw : null;
  return machine ? `${machine}/${raw}` : raw;
}

export function effectiveParent(terminal, liveAddresses, coordinatorByDomain) {
  const labels = terminal?.labels ?? {};
  const machine = machineOf(terminal?.address);
  const explicit = qualifyAddress(labels["fleet.parent"], machine);
  if (explicit && explicit !== terminal.address && liveAddresses.has(explicit)) return explicit;
  if (labels["fleet.role"] === "coordinator") return null;

  const native = terminal?.parent;
  if (native && native !== terminal.address && liveAddresses.has(native)) return native;

  const domain = labels["fleet.domain"];
  const scopedKey = domain ? `${machine}\u0000${domain}` : null;
  const coord = scopedKey ? (coordinatorByDomain.get(scopedKey) ?? (!machine ? coordinatorByDomain.get(domain) : null)) : null;
  if (coord && coord !== terminal.address) return coord;

  return null;
}

export function resolvedParents(all) {
  const live = (all ?? []).filter((x) => x.state === "live");
  const liveAddresses = new Set(live.map((x) => x.address));
  const coordinatorByDomain = new Map();
  for (const t of live) {
    const labels = t.labels ?? {};
    if (labels["fleet.role"] === "coordinator" && labels["fleet.domain"]) {
      coordinatorByDomain.set(`${machineOf(t.address)}\u0000${labels["fleet.domain"]}`, t.address);
    }
  }
  const parentOf = new Map();
  for (const t of live) {
    const parent = effectiveParent(t, liveAddresses, coordinatorByDomain);
    if (parent) parentOf.set(t.address, parent);
  }
  const safe = new Set();
  for (const start of [...parentOf.keys()]) {
    if (safe.has(start) || !parentOf.has(start)) continue;
    const path = [];
    const indexByAddr = new Map();
    let curr = start;
    while (curr && parentOf.has(curr) && !safe.has(curr)) {
      if (indexByAddr.has(curr)) {
        const cycle = path.slice(indexByAddr.get(curr));
        const root = cycle.reduce((best, addr) => (addr < best ? addr : best), cycle[0]);
        parentOf.delete(root);
        break;
      }
      indexByAddr.set(curr, path.length);
      path.push(curr);
      curr = parentOf.get(curr);
    }
    for (const addr of path) safe.add(addr);
  }
  return { live, parentOf };
}

// A meta-coordinator: an agent with a direct sub-agent, from buildTree, labeled fleet.role=coordinator.
// A sub-agent that only has sub-agents of its own does not make one.
export const isMetaCoordinator = (subs) => subs.some((s) => s.lines.length === 1 && s.t.labels?.["fleet.role"] === "coordinator");

// The status an agent's mark draws. At rest with a question from the inbox, it is a blocked agent's ring.
// A delegate, a sub-agent not labeled a coordinator, never gets that ring.
export function markStatus(status, labels, isSubAgent) {
  const atRest = status === "idle" || status === "done";
  const mayAsk = !isSubAgent || labels?.["fleet.role"] === "coordinator";
  const asking = atRest && mayAsk && Boolean(labels?.["inbox.needs-you"]);
  return asking ? "blocked" : status;
}

// An idle or done row shows working while a sub-agent below it, at any depth, is working.
export function withSubWork(own, below, statusOf) {
  const isResting = own === "idle" || own === "done";
  const isBorrowing = isResting && below.some((t) => statusOf(t) === "working");
  return isBorrowing ? "working" : own;
}

// The pinned agents in agents(). Each has its own row, so no tree shows it.
export const pinnedAddresses = (agents) => new Set(agents.filter((a) => a.pinned).map((a) => a.address));

// Every sub-agent of the given agents, pinned or not.
export const subAgentAddresses = (all, agents) => new Set(agents.flatMap((a) => buildTree(all, a.address).map((s) => s.t.address)));

const kidsByList = new WeakMap();

// Live sub-agents by parent address. A redraw asks for many trees of one terminals() list, and
// each terminals() call returns a new list, so the answer is kept per list.
function kidsOf(all) {
  const known = kidsByList.get(all);
  if (known) return known;
  const { live, parentOf } = resolvedParents(all);
  const kids = new Map();
  for (const t of live) {
    const parent = parentOf.get(t.address);
    if (!parent) continue;
    if (kids.has(parent)) kids.get(parent).push(t);
    else kids.set(parent, [t]);
  }
  kidsByList.set(all, kids);
  return kids;
}

// resolvedParents gives each terminal one parent and cuts loops, so the walk ends.
export function buildTree(all, rootAddr, pinned = new Set(), lead = []) {
  const kids = (kidsOf(all).get(rootAddr) ?? []).filter((k) => !pinned.has(k.address));
  return kids.flatMap((k, i) => {
    const last = i === kids.length - 1;
    return [
      { t: k, lines: [...lead, last ? "└" : "├"] },
      ...buildTree(all, k.address, pinned, [...lead, last ? "" : "│"]),
    ];
  });
}

// The entries of a buildTree list that show when each sub-agent with sub-agents of its own is
// folded unless open(address). Each entry gains `kids` (its direct sub-agents), `open`, and
// `hidden` (the terminals its fold hides).
export function foldTree(subs, open) {
  const shown = [];
  for (let i = 0; i < subs.length; i++) {
    const s = subs[i];
    const depth = s.lines.length;
    let end = i + 1;
    while (end < subs.length && subs[end].lines.length > depth) end++;
    const below = subs.slice(i + 1, end);
    const kids = below.filter((k) => k.lines.length === depth + 1).length;
    const isOpen = kids === 0 || open(s.t.address);
    shown.push({ ...s, kids, open: isOpen, hidden: isOpen ? [] : below.map((k) => k.t) });
    if (!isOpen) i = end - 1;
  }
  return shown;
}

const GENERIC_NAMES = new Set(["zsh", "bash", "sh", "fish", "nu", "claude", "claude code", "claude-code", "codex", "omp"]);

function isGenericTitle(raw, terminal) {
  const s = typeof raw === "string" ? raw.trim() : "";
  if (!s || /^\d+$/.test(s)) return true;
  if (s === terminal?.address) return true;
  const lower = s.toLowerCase();
  if (GENERIC_NAMES.has(lower)) return true;
  if (terminal?.program?.name && lower === terminal.program.name.trim().toLowerCase()) return true;
  if (terminal?.program?.key && lower === terminal.program.key.trim().toLowerCase()) return true;
  return false;
}

function whereTab(labels) {
  const w = typeof labels?.["where"] === "string" ? labels["where"] : "";
  const idx = w.indexOf(" / ");
  return idx >= 0 ? w.slice(idx + 3).trim() : "";
}

export function subRowName(k, namesByAddress = null) {
  const labels = k?.labels ?? {};
  const candidates = [
    k?.name,
    namesByAddress?.get(k?.address),
    labels["inbox.title"],
    whereTab(labels),
    k?.template,
    k?.program?.name,
  ];
  for (const raw of candidates) {
    if (typeof raw === "string" && !isGenericTitle(raw, k)) return raw.trim();
  }
  return k?.program?.name || k?.address || "";
}

export function buildJumpRows({
  all,
  topAgents,
  namesByAddress,
  listedStatus,
  agentByAddress,
  paneByTerminal = new Map(),
  filter,
  kidStatusFn,
  needsUserFn,
}) {
  const terminalOf = new Map((all ?? []).map((t) => [t.address, t]));
  const pinned = pinnedAddresses(topAgents ?? []);
  const subAgents = subAgentAddresses(all, topAgents ?? []);
  const rows = [];
  const statusOf = (k) => kidStatusFn(k, listedStatus);
  const statusWithSubWork = (own, subs) => withSubWork(own, subs.map((s) => s.t), statusOf);
  for (const a of topAgents ?? []) {
    const subs = buildTree(all, a.address, pinned);
    const topTerminal = terminalOf.get(a.address) ?? null;
    const topName = namesByAddress.get(a.address) ?? a.name ?? a.address;
    const topPane = paneByTerminal.get(a.address) ?? a.pane ?? null;
    rows.push({
      address: a.address,
      a,
      t: topTerminal,
      pane: topPane,
      name: topName,
      isChild: false,
      hasPane: true,
      parentName: null,
      parentAddress: null,
      status: statusWithSubWork(markStatus(a.status, topTerminal?.labels, subAgents.has(a.address)), subs),
      blocked: Boolean(needsUserFn(a.status, topTerminal?.labels)),
      lines: [],
    });
    for (const s of subs) {
      const k = s.t;
      const paneAgent = agentByAddress.get(k.address) ?? null;
      const childPane = paneByTerminal.get(k.address) ?? paneAgent?.pane ?? null;
      const st = statusOf(k);
      const childBlocked = Boolean(st === "blocked" || k.labels?.["inbox.needs-you"] || k.labels?.["inbox.stop"]);
      const childName = subRowName(k, paneAgent ? namesByAddress : null);
      rows.push({
        address: k.address,
        a: paneAgent,
        t: k,
        pane: childPane,
        name: childName,
        isChild: true,
        hasPane: Boolean(childPane),
        parentName: topName,
        parentAddress: a.address,
        status: statusWithSubWork(markStatus(st, k.labels, true), buildTree(all, k.address, pinned)),
        blocked: childBlocked,
        lines: s.lines,
      });
    }
  }

  const q = (filter ?? "").trim().toLowerCase();
  if (!q) return rows.filter((row) => !row.isChild || row.blocked);
  return rows.filter((row) => {
    const labels = row.t?.labels ?? {};
    const haystack = `${row.name} ${row.parentName ?? ""} ${row.a?.space_name ?? ""} ${row.t?.name ?? ""} ${labels["fleet.domain"] ?? ""} ${labels["fleet.task"] ?? ""} ${row.status ?? ""}`;
    return haystack.toLowerCase().includes(q);
  });
}

export function buildJumpRowElement(r, i, {
  h_flex,
  div,
  spaceTile,
  view,
  t,
  scrolls,
  rowHeight,
  palette,
  indexOf,
  LABEL,
  onJump,
}) {
  const { a, name, address, isChild, hasPane, parentName, status } = r;
  const selected = i === view.at;
  const focusedRow = Boolean(a?.focused);
  const labels = view.labelsOf.get(address);
  const nameColor = focusedRow || r.blocked ? t.foreground : t.muted;
  const machine = address.includes("/") ? address.split("/")[0] : null;
  const color = palette(t)[indexOf(labels?.[LABEL])];
  const hint = isChild ? (hasPane ? parentName : `${parentName} · peek`) : machine;
  return h_flex()
    .id(`jump-${address}`)
    .pl(isChild ? 26 : 8)
    .pr(8)
    .h(rowHeight)
    .flex_none()
    .rounded(8)
    .items_center()
    .gap(isChild ? 7 : 9)
    .when(focusedRow && !selected, (el) => el.bg(t.selected))
    .when(selected, (el) => el.bg(t.hover))
    .cursor_pointer()
    .hover((s) => s.bg(t.hover))
    .on_click(() => onJump(view, r))
    .when(scrolls, (el) => el.absolute().left(0).right(0).top(i * rowHeight - view.scroll))
    .child(isChild
      ? div().text_size(11).text_color(t.dim).child("└")
      : spaceTile(t, { id: a.space, name: a.space_name, color }))
    .child(view.nameCell(t, address, name, nameColor, { program: isChild ? r.t?.program : a.program }))
    .when(Boolean(hint), (el) => el.child(div().flex_shrink(0).text_size(10).text_color(t.dim).child(hint)))
    .child(view.status(t, { status, address }));
}
