// Pure tree-grouping and Cmd-K jumper helpers for coordinator-agents.

export function effectiveParent(terminal, liveAddresses, coordinatorByDomain) {
  const labels = terminal?.labels ?? {};
  if (labels["fleet.role"] === "coordinator") return null;

  const explicit = labels["fleet.parent"];
  if (explicit && explicit !== terminal.address && liveAddresses.has(explicit)) return explicit;

  const native = terminal.parent;
  if (native && native !== terminal.address && liveAddresses.has(native)) return native;

  const domain = labels["fleet.domain"];
  const coord = domain ? coordinatorByDomain.get(domain) : null;
  if (coord && coord !== terminal.address) return coord;

  return null;
}

export function buildTree(all, rootAddr, lead = [], context = null) {
  let ctx = context;
  if (!ctx) {
    const live = (all ?? []).filter((x) => x.state === "live");
    const liveAddresses = new Set(live.map((x) => x.address));
    const coordinatorByDomain = new Map();
    for (const t of live) {
      const labels = t.labels ?? {};
      if (labels["fleet.role"] === "coordinator" && labels["fleet.domain"]) {
        coordinatorByDomain.set(labels["fleet.domain"], t.address);
      }
    }
    ctx = { live, liveAddresses, coordinatorByDomain, visited: new Set([rootAddr]) };
  }

  const kids = ctx.live.filter(
    (k) => !ctx.visited.has(k.address) && effectiveParent(k, ctx.liveAddresses, ctx.coordinatorByDomain) === rootAddr,
  );
  return kids.flatMap((k, i) => {
    const last = i === kids.length - 1;
    const nextCtx = { ...ctx, visited: new Set([...ctx.visited, k.address]) };
    return [
      { t: k, lines: [...lead, last ? "└" : "├"] },
      ...buildTree(all, k.address, [...lead, last ? "" : "│"], nextCtx),
    ];
  });
}

export function buildJumpRows({ all, topAgents, namesByAddress, listedStatus, agentByAddress, filter, kidStatusFn, needsUserFn }) {
  const terminalOf = new Map((all ?? []).map((t) => [t.address, t]));
  const rows = [];
  for (const a of topAgents ?? []) {
    const topTerminal = terminalOf.get(a.address) ?? null;
    const topName = namesByAddress.get(a.address) ?? a.name ?? a.address;
    rows.push({
      address: a.address,
      a,
      t: topTerminal,
      name: topName,
      isChild: false,
      hasPane: true,
      parentName: null,
      parentAddress: null,
      status: a.status,
      blocked: Boolean(needsUserFn(a.status, topTerminal?.labels)),
      lines: [],
    });
    for (const s of buildTree(all, a.address)) {
      const k = s.t;
      const paneAgent = agentByAddress.get(k.address) ?? null;
      const st = kidStatusFn(k, listedStatus);
      const childBlocked = Boolean(st === "blocked" || k.labels?.["inbox.needs-you"] || k.labels?.["inbox.stop"]);
      const childName = (paneAgent && namesByAddress.get(k.address))
        || k.labels?.["fleet.task"]
        || k.name
        || k.template
        || k.program?.name
        || k.address;
      rows.push({
        address: k.address,
        a: paneAgent,
        t: k,
        name: childName,
        isChild: true,
        hasPane: Boolean(paneAgent),
        parentName: topName,
        parentAddress: a.address,
        status: st,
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
