// Agents in grouped or priority views; parents take their most urgent sub-agent's place.
// Opened with mod.open (Cmd-K), it's the agent jumper: the top-level agents, in the list's order.

import { View, div, svg } from "gpui-kit";
import { mix, spaceTile } from "./tile.js";
import { leadPanes, title } from "./tab-names.js";
import { headerButton, initNewMenu, loadPrograms, newMenu } from "./new-agent.js";
import { GUIDE_CENTER, OTHER_TABS_GROUP, TREE_INDENT, continued, otherTabs, splitTabs, tabRow, tabsSection, treeLines } from "./other-tabs.js";
import { LABEL, palette, indexOf, nextIndex } from "./colors.js";
import { buildTree, foldTree, isMetaCoordinator, markStatus, pinnedAddresses, subAgentAddresses, subRowName, withSubWork } from "./grouping.js";
import { initJumper, jumpRowsFor, jumpTo, renderJumper } from "./jumper.js";
import { agentsWithWaitingAsIdle, waitingAsIdle } from "./waiting.js";
import { RETRY_MS, tabRequestRetryDue, tabRequestSteps } from "./tab-requests.js";
import { agentMenu, sortMenu, sortOf } from "./menus.js";
import { INBOX_COUNTS, STOP_ICON, STOP_LABEL } from "./inbox-labels.js";
import { narrow, toggleSidebar } from "./sidebar.js";
import { initProjects } from "./projects-view.js";
import { v_flex, h_flex, ScrollHandle } from "gpui-base";
import { agents, terminals, panes, focused, spaces, machines, run, hc, theme, settings, shared, setShared, setAgentOrder, openOverlay, props } from "herdr";

const RANK = { blocked: 4, done: 3, working: 2, idle: 1 };
// A sub-agent without a pane isn't in agents(): its raw word, error counting as
// blocked and a declared waiter as idle. It's never done: it reports to its
// parent, and the parent's done is the news.
const kidStatus = (k, listed) => {
  const s = listed.get(k.address) ?? waitingAsIdle(k.status, k);
  return s === "error" ? "blocked" : s === "done" ? "idle" : s;
};
// Something waits on the user: a question or stop reason from the inbox plugin, a blocked or
// errored agent, or a finished turn. Findings and PRs don't count.
const needsUser = (status, labels) =>
  Boolean(labels?.["inbox.needs-you"] || labels?.["inbox.stop"]) || status === "blocked" || status === "error" || status === "done";
// How a row shows that it waits on the user: its name turns `foreground`, as the row on screen does,
// and a blocked agent's status is a hollow ring in WAITING_RING instead of a filled dot.
const nameColor = (t, { on, waiting }) => (on || waiting ? t.foreground : t.muted);
const WAITING_RING = (t) => t.dim;
const mostUrgent = (statuses) => statuses.reduce((top, s) => ((RANK[s] ?? 0) > (RANK[top] ?? 0) ? s : top));
// A meta-coordinator's card: its sub-agents' names start where the meta's does, after its 5px inset,
// 20px tile and 8px gap, and their delegates' tree guides run under the start of those names.
const META_ROW_PAD = 6;
const CARD_NAME_INDENT = META_ROW_PAD + 20 + 8;
// How far a card's background moves from the sidebar's `chrome` toward `foreground`.
const CARD_TINT = 0.035;
const CARD_TREE_INDENT = CARD_NAME_INDENT + 4 - GUIDE_CENTER;
// The space between a tree row's arm and its name.
const NAME_AFTER_ARM = 5;
// The program every agent is assumed to run; any other program's name follows the agent's name.
const DEFAULT_PROGRAM_KEY = "claude";
// Addresses of pinned agents in the order dragged, in shared settings.
const PIN_ORDER = "agents.pinned.order";
// How far, in points, the pointer moves with the button held before a press on a pinned row becomes a drag.
const DRAG_START_DISTANCE = 4;
// Addresses of nested agents whose sub-agents are shown, in localStorage. The rest start folded.
const NESTED_OPEN = "nested.open";
// The menus are overlays too, each with its own prop.
const isJumper = () => Boolean(props()?.overlay) && !props()?.sortMenu && !props()?.agentMenu && !props()?.newMenu;
const SECTION = { 4: "Needs you", 3: "Done", 2: "Working", 1: "Idle" };
const SECTION_STATUS = { 4: "blocked", 3: "done", 2: "working" };

export default class Agents extends View {
  init(_props, cx) {
    if (props()?.view === "projects") return initProjects(this, cx);
    if (props()?.newMenu) return initNewMenu(this, cx);
    if (props()?.sortMenu || props()?.agentMenu) return;
    // Each agent's last state and when it changed (ms), kept across restarts.
    try { this.changed = JSON.parse(localStorage.getItem("changed") ?? "{}"); } catch { this.changed = {}; }
    if (!this.changed || typeof this.changed !== "object" || Array.isArray(this.changed)) this.changed = {};
    if (isJumper()) return initJumper(this, cx, kidStatus, needsUser);
    // Colors written but not yet echoed back as labels, by terminal address.
    this.pendingColors = new Map();
    this.sentTabRequestSteps = new Map();
    cx.timer.every(RETRY_MS / 3, (cx) => {
      if (tabRequestRetryDue(this.sentTabRequestSteps, Date.now())) cx.notify();
    });
    this.listScroll = ScrollHandle.new();
    this.folded = new Set([OTHER_TABS_GROUP]);
    try { this.nestedOpen = new Set(JSON.parse(localStorage.getItem(NESTED_OPEN) ?? "[]")); } catch { this.nestedOpen = new Set(); }
    // Pinned agents whose tabs are shown, by address.
    this.tabsOpen = new Set();
    loadPrograms(this);
    try { this.pendingPins = JSON.parse(localStorage.getItem("pins") ?? "[]"); } catch { this.pendingPins = []; }
    if (!Array.isArray(this.pendingPins)) this.pendingPins = [];
    if (!this.pendingPins.length) localStorage.removeItem("pins");
    this.migratingPins = new Set();
  }

  // Hides the tab bar while the shown tab holds a pinned agent (a coordinator), and shows it otherwise.
  // The layout names the tab bar's block in the `tabBarBlock` prop; without it, nothing hides.
  syncTabBar(list) {
    const block = props()?.tabBarBlock;
    if (!block) return;
    const tab = focused()?.tab;
    const hide = Boolean(tab) && list.some((a) => a.tab === tab && a.pinned);
    if (this.tabBarHidden === hide) return;
    this.tabBarHidden = hide;
    run(hide ? "layout.hide" : "layout.show", { id: block });
  }

  // Stamps agents whose state changed. Done and idle count as one: looking at a
  // finished agent turns done into idle, and looking isn't the agent doing anything.
  track(list, now) {
    let dirty = false;
    for (const a of list) {
      const s = a.status === "done" ? "idle" : a.status;
      if (this.changed[a.address]?.s === s) continue;
      this.changed[a.address] = { s, at: now };
      dirty = true;
    }
    if (!dirty) return;
    // Gone and old: the list alone is empty right after a start.
    const listed = new Set(list.map((a) => a.address));
    for (const [k, c] of Object.entries(this.changed)) if (!listed.has(k) && now - c.at > 30 * 86400000) delete this.changed[k];
    localStorage.setItem("changed", JSON.stringify(this.changed));
  }

  // Keep offline pins until their terminal returns, and keep each pending until
  // core echoes the label so a failed write doesn't erase the old pin.
  migratePins(all) {
    const listed = new Map(all.filter((t) => t.state === "live").map((t) => [t.address, t]));
    const pending = this.pendingPins.filter((address) => {
      const terminal = listed.get(address);
      if (!terminal) return true;
      if (terminal.labels?.["herdr.pinned"]) return false;
      if (!this.migratingPins.has(address)) {
        this.migratingPins.add(address);
        run("terminal.pin", { terminal: address, pinned: true });
      }
      return true;
    });
    if (pending.length === this.pendingPins.length) return;
    this.pendingPins = pending;
    if (pending.length) localStorage.setItem("pins", JSON.stringify(pending));
    else localStorage.removeItem("pins");
  }

  // Only this copy, the sidebar list, acts on tab requests: the jumper and the menus are overlays.
  applyTabRequests(all) {
    const steps = tabRequestSteps({ terminals: all, machines: machines(), spaces: spaces(), sent: this.sentTabRequestSteps, now: Date.now() });
    for (const s of steps) {
      if (s.step === "rename") run("tab.rename", { id: s.tab, name: s.name });
      else hc(["label", s.terminal, s.label]);
    }
  }

  since(a) {
    return this.changed[a.address]?.at ?? 0;
  }

  mark(a) {
    return markStatus(a.status, this.labelsOf.get(a.address), this.subAgents.has(a.address));
  }

  kidMark(k) {
    return markStatus(kidStatus(k, this.listed), this.labelsOf.get(k.address), true);
  }

  // The list's agents in its order, pinned first. A kept sub-agent (one with a
  // pane) is in agents() too: where a tree shows it (`nested`), it gets no row
  // of its own. A pinned one has its own row and leaves the tree.
  ordered(all, collapsed) {
    const byPriority = sortOf().id === "priority";
    const every = agentsWithWaitingAsIdle(agents(), all);
    this.labelsOf = new Map(all.map((x) => [x.address, x.labels ?? {}]));
    this.pinnedOut = pinnedAddresses(every);
    this.subAgents = subAgentAddresses(all, every);
    const nested = collapsed ? new Set() : this.subAgents;
    let list = every.filter((a) => a.pinned || !nested.has(a.address));
    const urgency = new Map(list.map((a) => [a.address, Math.max(RANK[this.mark(a)] ?? 0, ...this.tree(all, a.address).map((s) => RANK[this.kidMark(s.t)] ?? 0))]));
    const rankOf = (a) => urgency.get(a.address);
    if (byPriority) list = [...list].sort((x, y) => rankOf(y) - rankOf(x) || this.since(y) - this.since(x) || y.seq - x.seq);
    // Pinned agents keep the order they were dragged into; newly pinned ones go last.
    const saved = shared(PIN_ORDER) ?? [];
    const place = (a) => (saved.includes(a.address) ? saved.indexOf(a.address) : saved.length);
    const pinned = list.filter((a) => a.pinned).map((a, i) => ({ a, i })).sort((x, y) => place(x.a) - place(y.a) || x.i - y.i).map((x) => x.a);
    const rest = list.filter((a) => !a.pinned);
    return { list: [...pinned, ...rest], pinned, rest, rankOf };
  }

  // Each row's title: a tab someone named or the agent's own title, never an
  // automatic tab number unless two rows in a space would otherwise read the same.
  names(list) {
    const tabCounts = new Map();
    for (const a of list) tabCounts.set(a.tab, (tabCounts.get(a.tab) ?? 0) + 1);
    // Read the pane snapshot once: every host read copies the whole list into JS.
    const leads = leadPanes(panes());
    const tabs = new Map(spaces().flatMap(s => s.tabs).map(tab => [tab.id, tab]));
    const labels = new Map(list.map(a => {
      const tab = tabs.get(a.tab);
      const many = tabCounts.get(a.tab) > 1;
      return [a.address, tab ? title(many ? { ...tab, named: false } : tab, many ? a : leads.get(a.tab)) : (a.title || a.program?.name || "")];
    }));
    const label = (a) => labels.get(a.address);
    const detail = new Map(list.map(a => [a.address, /^\d+$/.test(label(a)) ? null : label(a)]));
    const seen = {};
    for (const a of list) { const k = `${a.space_name}\u0000${detail.get(a.address) ?? ""}`; seen[k] = (seen[k] ?? 0) + 1; }
    for (const a of list) {
      if (detail.get(a.address) == null && seen[`${a.space_name}\u0000`] > 1) detail.set(a.address, label(a));
    }
    return new Map(list.map((a) => [a.address, detail.get(a.address) ?? (/^\d+$/.test(label(a)) ? a.program?.name || label(a) : label(a))]));
  }

  // An agent's name with its inbox counts right after it.
  // With `program`, a program other than the default one follows the name, in `dim`, unless it is the name.
  nameCell(t, address, name, color, { suffix = null, semibold = false, program = null } = {}) {
    const inbox = this.inboxLine(t, address);
    const saysProgram = program && program.key !== DEFAULT_PROGRAM_KEY && program.name !== name;
    const programName = saysProgram ? program.name : null;
    return h_flex().flex_1().min_w(0).gap(8).items_center()
      .child(div().flex_shrink(1).min_w(0).truncate().text_color(color).when(semibold, (el) => el.font_semibold()).child(name))
      .when(Boolean(programName), (el) => el.child(div().flex_none().text_size(11.5).text_color(t.dim).child(programName)))
      .when(Boolean(inbox), (el) => el.child(inbox))
      .when(Boolean(suffix), (el) => el.child(suffix));
  }

  // Folds or opens a nested agent's sub-agents. With Option, every nested agent's, to match the one clicked.
  toggleNested(address, e, cx) {
    cx.stop_propagation();
    const closing = this.nestedOpen.has(address);
    for (const target of e.modifiers.alt ? this.foldable : [address]) closing ? this.nestedOpen.delete(target) : this.nestedOpen.add(target);
    const live = new Set(terminals().filter((x) => x.state === "live").map((x) => x.address));
    localStorage.setItem(NESTED_OPEN, JSON.stringify([...this.nestedOpen].filter((a) => live.has(a))));
    cx.notify();
  }

  jumpRows(all) {
    return jumpRowsFor(this, all, kidStatus, needsUser);
  }

  jump(r) {
    return jumpTo(this, r);
  }

  jumper(t) {
    return renderJumper(this, t, { kidStatus, needsUser, zoom: () => settings().zoom });
  }

  // The inbox counts, drawn right after an agent's name; null when nothing waits.
  inboxLine(t, address) {
    const labels = this.labelsOf.get(address) ?? {};
    const dark = settings().dark !== false;
    const parts = INBOX_COUNTS.filter(([key]) => labels[key]).map(([key, onDark, onLight]) => ({ text: labels[key], color: dark ? onDark : onLight }));
    if (!parts.length) return null;
    return h_flex().flex_shrink(0).max_w(150).gap(5).text_size(11.5).children(parts.flatMap((part, i) => [
      ...(i ? [div().flex_none().text_color(t.dim).child("\u00b7")] : []),
      div().min_w(0).truncate().text_color(part.color).child(part.text),
    ]));
  }

  // Gives every live agent without a palette color the one fewest agents have,
  // oldest agent first, and returns each agent's color by address.
  ensureColors(list) {
    const live = new Map(terminals().filter((x) => x.state === "live").map((x) => [x.address, indexOf(x.labels?.[LABEL])]));
    for (const [address, index] of live) if (index != null) this.pendingColors.delete(address);
    const indexes = new Map(list.map((a) => [a.address, live.get(a.address) ?? this.pendingColors.get(a.address) ?? null]));
    const used = [...indexes.values()].filter((i) => i != null);
    for (const a of [...list].sort((x, y) => x.seq - y.seq)) {
      if (indexes.get(a.address) != null) continue;
      const index = nextIndex(used);
      used.push(index);
      indexes.set(a.address, index);
      this.pendingColors.set(a.address, index);
      hc(["label", a.address, `${LABEL}=${index}`]);
    }
    const colors = palette(theme());
    return new Map([...indexes].map(([address, index]) => [address, colors[index]]));
  }

  peek(addr) {
    run("terminal.peek", { terminal: addr });
  }

  // Live sub-agents of `addr`, depth first, each with the tree lines in front of it.
  tree(all, addr) {
    return buildTree(all, addr, this.pinnedOut);
  }

  // The letter tile at the front of a top-level row: 20px for a meta-coordinator, 18px for the
  // rest. Rows inside a card and tree rows have none: where they sit says what they belong to.
  rowTile(t, { letter, color, caret = null, meta = false }) {
    return spaceTile(t, { name: letter, color, icon: caret }, meta ? 20 : 18);
  }

  // A sub-agent waits on the user by its own state or its inbox labels.
  kidWaiting(k) {
    return needsUser(this.listed.get(k.address) ?? k.status, this.labelsOf.get(k.address));
  }

  // A sub-agent's status, counting only the sub-agents its fold hides.
  kidShownStatus(s) {
    return withSubWork(this.kidMark(s.t), s.hidden, (k) => kidStatus(k, this.listed));
  }

  // Shown when the sub-agent, or a folded one holding it, is on screen.
  kidOnScreen(s, shown) {
    return s.t.address === shown || (!s.open && s.hidden.some((h) => h.address === shown));
  }

  focusKid(k) {
    return this.listed.has(k.address) ? run("pane.focus", { terminal: k.address }) : this.peek(k.address);
  }

  // A 26px tree row. In a card, `indent` puts its guides under the card rows' names, and the
  // sub-agent on screen takes `selected`, since the card is already `raised`.
  subRow(t, s, shown, namesByAddress = null, { indent = TREE_INDENT, onBg = t.raised } = {}) {
    const k = s.t;
    const on = this.kidOnScreen(s, shown);
    return h_flex()
      .id(`sub-${k.address}`)
      .pl(indent)
      .pr(8)
      .rounded(8)
      .h(26)
      .flex_none()
      .gap(0)
      .items_center()
      .text_size(13.5)
      .when(on, (el) => el.bg(onBg))
      .hover((s) => s.bg(t.hover))
      .on_click(() => this.focusKid(k))
      .children(treeLines(t, s.lines, s.kids > 0 ? { id: `fold-${k.address}`, open: s.open, toggle: (e, cx) => this.toggleNested(k.address, e, cx) } : null))
      .child(div().w(NAME_AFTER_ARM).flex_none())
      .child(this.nameCell(t, k.address, subRowName(k, namesByAddress), nameColor(t, { on, waiting: this.kidWaiting(k) }), {
        program: k.program, suffix: s.open ? null : this.countBadge(t, s.kids),
      }))
      .child(this.status(t, { status: this.kidShownStatus(s), address: k.address }));
  }

  // A meta-coordinator's direct sub-agent, as a 34px row in its card whose name lines up with the
  // meta's. With sub-agents of its own, its folded count badge opens them, and while they are open,
  // hovering the row shows a chevron in the badge's place that folds them.
  cardRow(t, s, shown, namesByAddress) {
    const k = s.t;
    const on = this.kidOnScreen(s, shown);
    const toggle = (e, cx) => this.toggleNested(k.address, e, cx);
    const showFoldChevron = s.kids > 0 && s.open && this.hovered === k.address;
    const foldChevron = div().id(`fold-${k.address}`).flex_none().cursor_pointer().on_click(toggle)
      .child(svg("mods/workspace-chrome/chevron-down.svg").size(10).text_color(t.dim));
    const suffix = !s.open ? this.countBadge(t, s.kids, { id: `badge-${k.address}`, toggle }) : showFoldChevron ? foldChevron : null;
    return h_flex()
      .id(`sub-${k.address}`)
      .pl(CARD_NAME_INDENT)
      .pr(8)
      .h(34)
      .flex_none()
      .rounded(8)
      .items_center()
      .gap(9)
      .text_size(14)
      .when(on, (el) => el.bg(t.selected))
      .cursor_pointer()
      .hover((el) => el.bg(t.hover))
      .on_click(() => this.focusKid(k))
      .on_hover((hovered, cx) => {
        if (hovered) this.hovered = k.address;
        else if (this.hovered === k.address) this.hovered = null;
        cx.notify();
      })
      .child(this.nameCell(t, k.address, subRowName(k, namesByAddress), nameColor(t, { on, waiting: this.kidWaiting(k) }), { program: k.program, suffix }))
      .child(this.status(t, { status: this.kidShownStatus(s), address: k.address }));
  }

  // How many sub-agents a folded row holds, in an outline so it doesn't read as an inbox count.
  // With `toggle`, clicking it opens the fold.
  countBadge(t, n, { id = null, toggle = null } = {}) {
    return div().flex_none().px(4).h(14).rounded(4).border(1).border_color(t.border).text_size(10.5).text_color(t.dim).flex().items_center()
      .when(Boolean(toggle), (el) => el.id(id).cursor_pointer().hover((s) => s.text_color(t.foreground)).on_click(toggle))
      .child(String(n));
  }

  shownStatus(all, a) {
    const below = this.tree(all, a.address).map((s) => s.t);
    return withSubWork(this.mark(a), below, (k) => kidStatus(k, this.listed));
  }

  // With `a.address`, a stop the inbox plugin reports for that agent takes the mark's place.
  status(t, a) {
    const stop = a.address ? this.labelsOf.get(a.address)?.[STOP_LABEL] : null;
    // The circle already reads "!", so its tooltip drops the label's leading "! ".
    if (stop) return h_flex().id(`stop-${a.address}`).w(13).flex_none().justify_center().tooltip(stop.replace(/^!\s*/, ""))
      .child(svg(STOP_ICON).size(12).text_color(WAITING_RING(t)));
    const dot = () => div().size(7).mx(3).flex_none().rounded(4);
    // Working: a dot that fades in and out. A slow fade stays smooth at the app's ~30 fps animation rate; a spinner shows every frame step.
    if (a.status === "working") return dot().bg(t.working).loop("opacity", { from: 0.25, to: 1, period: 1700 });
    if (a.status === "blocked") return dot().border(1.5).border_color(WAITING_RING(t));
    if (a.status === "done") return dot().bg(t.done);
    // Idle: nothing, in the same space, so rows stay aligned.
    return dot();
  }

  render(cx) {
    if (this.projects) return this.projects.render(cx);
    const t = theme();
    if (props()?.sortMenu) return sortMenu(t);
    if (props()?.agentMenu) return agentMenu(t, props().agentMenu);
    if (props()?.newMenu) return newMenu(t, this);
    if (isJumper()) return this.jumper(t);
    const collapsed = narrow();
    const sort = sortOf();
    const byPriority = sort.id === "priority";
    const all = terminals();
    const every = agentsWithWaitingAsIdle(agents(), all);
    this.listed = new Map(every.map((a) => [a.address, a.status]));
    this.migratePins(all);
    this.applyTabRequests(all);
    this.colorOf = this.ensureColors(every);
    const shown = focused()?.agent;
    // The agent on screen keeps its row marked while a mod pane beside it, such as the inbox, holds the keyboard.
    const focusedAgent = every.find((a) => a.focused);
    if (focusedAgent) this.viewedAgent = focusedAgent.address;
    const inShownTab = every.filter((a) => a.tab === focused()?.tab);
    const viewed = (focusedAgent ?? inShownTab.find((a) => a.address === this.viewedAgent) ?? inShownTab[0])?.address;
    this.track(every, Date.now());
    this.syncTabBar(every);
    const { list, pinned, rest, rankOf } = this.ordered(all, collapsed);
    setAgentOrder(list.map((a) => a.address));
    this.foldable = list.flatMap((a) => foldTree(this.tree(all, a.address), () => true)).filter((s) => s.kids > 0).map((s) => s.t.address);

    const names = this.names(every);
    const { ownedBy, rest: unownedTabs } = collapsed ? { ownedBy: new Map(), rest: [] } : splitTabs(otherTabs(), pinned);
    const tabsOf = (a, layout = {}) => {
      const tabs = ownedBy.get(a.address);
      const toggle = (_e, cx) => {
        this.tabsOpen.has(a.address) ? this.tabsOpen.delete(a.address) : this.tabsOpen.add(a.address);
        cx.notify();
      };
      return tabs ? tabsSection(t, tabs, this.tabsOpen.has(a.address), toggle, layout) : [];
    };
    const withKids = (a, i) => {
      const subs = collapsed ? [] : this.tree(all, a.address);
      if (isMetaCoordinator(subs)) return [metaCard(a, i, subs)];
      const r = row(a, i, subs);
      if (this.folded.has(a.address)) return [r];
      const unfolded = foldTree(subs, (address) => this.nestedOpen.has(address));
      const shownSubs = ownedBy.has(a.address) ? continued(unfolded) : unfolded;
      return [r, ...shownSubs.map((s) => this.subRow(t, s, shown, names)), ...tabsOf(a)];
    };

    // A meta-coordinator and its direct sub-agents in one tinted card, the meta as its top row.
    // Folded, the card holds only the meta row, which takes the most urgent state among it and them.
    const metaCard = (a, i, subs) => {
      const isFolded = this.folded.has(a.address);
      const direct = subs.filter((s) => s.lines.length === 1).map((s) => s.t);
      const own = this.shownStatus(all, a);
      const status = isFolded ? mostUrgent([own, ...direct.map((k) => this.kidMark(k))]) : own;
      const waiting = needsUser(a.status, this.labelsOf.get(a.address)) || (isFolded && (needsUser(status) || direct.some((k) => this.kidWaiting(k))));
      const inside = isFolded ? [] : [
        ...foldTree(subs, (address) => this.nestedOpen.has(address)).map((s) => (s.lines.length === 1
          ? this.cardRow(t, s, shown, names)
          : this.subRow(t, { ...s, lines: s.lines.slice(1) }, shown, names, { indent: CARD_TREE_INDENT, onBg: t.selected }))),
        ...tabsOf(a, { nameAt: CARD_NAME_INDENT }),
      ];
      return v_flex()
        .id(`card-${a.address}`)
        .flex_none()
        .my(2)
        .mx(-1)
        .p(2)
        .rounded(10)
        .bg(mix(t.chrome, t.foreground, CARD_TINT))
        .when(a.pinned, (el) => dropTarget(el, a))
        .child(row(a, i, subs, { status, waiting }))
        .children(inside);
    };

    // Folds or opens an agent's sub-agents. With Option, every agent's, to match the one clicked.
    const toggleFold = (a, e, cx) => {
      cx.stop_propagation();
      this.press = null;
      this.dragged = null;
      this.dragOver = null;
      const closing = !this.folded.has(a.address);
      const targets = e.modifiers.alt ? list.filter((x) => this.tree(all, x.address).length > 0).map((x) => x.address) : [a.address];
      for (const address of targets) closing ? this.folded.add(address) : this.folded.delete(address);
      cx.notify();
    };

    const dragging = Boolean(this.dragged);
    const pinnedIndex = (address) => pinned.findIndex((a) => a.address === address);
    // Moves a pinned agent to where another one is, keeping the saved places of pinned agents not shown now.
    const movePinned = (from, to) => {
      const order = pinned.map((a) => a.address).filter((address) => address !== from);
      order.splice(pinnedIndex(to) > pinnedIndex(from) ? order.indexOf(to) + 1 : order.indexOf(to), 0, from);
      const offline = (shared(PIN_ORDER) ?? []).filter((address) => !order.includes(address));
      setShared(PIN_ORDER, [...order, ...offline]);
    };

    // Where a dragged pinned agent can land: a pinned row, or a pinned meta's whole card.
    const dropTarget = (el, a) => el
      .when(dragging && this.dragOver !== a.address && this.dragged === a.address, (el) => el.opacity(0.5))
      .when(dragging && this.dragOver === a.address && this.dragged !== a.address, (el) => el.relative().child(
        div().absolute().left(0).right(0).h(2).bg(t.accent)
          .when(pinnedIndex(this.dragged) < pinnedIndex(a.address), (line) => line.bottom(0))
          .when(pinnedIndex(this.dragged) > pinnedIndex(a.address), (line) => line.top(0))))
      .on_mouse_move((e, cx) => {
        const movedFarEnough = this.press && Math.abs(e.position.y - this.press.y) >= DRAG_START_DISTANCE;
        if (!this.dragged && movedFarEnough) this.dragged = this.press.address;
        if (this.dragged && this.dragOver !== a.address) {
          this.dragOver = a.address;
          cx.notify();
        }
      })
      .on_mouse_up("left", (_e, cx) => {
        const from = this.dragged;
        this.press = null;
        this.dragged = null;
        this.dragOver = null;
        if (from && from !== a.address) movePinned(from, a.address);
        cx.notify();
      });
    // A press on a pinned agent's own row, then a move, drags it. A press on a sub-agent's row in its card does not.
    const dragStart = (el, a) => el.on_mouse_down("left", (e) => {
      const onFoldTile = this.pressOnFoldTile;
      this.pressOnFoldTile = false;
      this.press = onFoldTile ? null : { address: a.address, y: e.position.y };
    });

    // `meta`: the agent heads a meta-coordinator's card, with the status and waiting state the card gives it.
    const row = (a, i, subs = [], meta = null) => {
      // An agent on another machine (`vps/t7`) says which.
      const machine = a.address.includes("/") ? a.address.split("/")[0] : null;
      if (collapsed) {
        return h_flex()
          .id(`ag-${a.address}`)
          .h(26)
          .px(8)
          .flex_none()
          .items_center()
          .gap(4)
          .when(a.address === viewed, (el) => el.bg(t.selected))
          .hover((s) => s.bg(t.hover))
          .on_click(() => run("pane.focus", { pane: a.pane }))
          .child(div().flex_1().min_w(0).whitespace_nowrap().text_right().text_color(t.muted).child(String(i + 1)))
          .child(h_flex().w(14).flex_none().items_center().justify_center().child(this.status(t, { status: this.shownStatus(all, a), address: a.address })));
      }
      const isPinned = a.pinned;
      const isMeta = Boolean(meta);
      const waiting = meta?.waiting ?? needsUser(a.status, this.labelsOf.get(a.address));
      // With sub-agents, hovering the row turns the tile's letter into the fold caret.
      const caret = subs.length > 0 && this.hovered === a.address
        ? `mods/workspace-chrome/chevron-${this.folded.has(a.address) ? "right" : "down"}.svg`
        : null;
      const lead = this.rowTile(t, { letter: a.space_name, color: this.colorOf.get(a.address), caret, meta: isMeta });
      return h_flex()
        .id(`ag-${a.address}`)
        .pl(isMeta ? META_ROW_PAD : 8)
        .pr(8)
        .h(isMeta ? 40 : 34)
        .flex_none()
        .text_size(14)
        .rounded(8)
        .items_center()
        .gap(isMeta ? 8 : 9)
        .when(a.address === viewed, (el) => el.bg(t.selected))
        .cursor_pointer()
        .hover((s) => s.bg(t.hover))
        .on_click(() => {
          this.press = null;
          run("pane.focus", { pane: a.pane });
        })
        .on_hover((hovered, cx) => {
          if (hovered) this.hovered = a.address;
          else if (this.hovered === a.address) this.hovered = null;
          cx.notify();
        })
        .when(isPinned, (el) => dragStart(isMeta ? el : dropTarget(el, a), a))
        .on_mouse_down("right", (_e, cx) => {
          cx.stop_propagation();
          openOverlay({ mod: "coordinator-agents", kind: "popup", at: "pointer", width: 168, height: 235, props: { agentMenu: a.address } });
        })
        .child(div().id(`agent-fold-${a.address}`)
          .when(subs.length > 0, el => el
            .on_mouse_down("left", () => { this.pressOnFoldTile = true; })
            .on_click((e, cx) => toggleFold(a, e, cx)))
          .child(lead))
        .child(v_flex().flex_1().min_w(0).justify_center()
          .child(h_flex().min_w(0).child(this.nameCell(t, a.address, names.get(a.address), nameColor(t, { on: a.address === viewed, waiting }), { program: a.program, semibold: isMeta })))
          .when(Boolean(machine), el => el.child(div().mt(-3).text_size(9.5).text_color(t.dim).truncate().child(machine))))
        .child(this.status(t, { status: meta?.status ?? this.shownStatus(all, a), address: a.address }));
    };

    // Groups in list order: spaces (grouped) or priority sections. Agents of a
    // space are next to each other in agents(), so neighbours make a group.
    const groups = pinned.length ? [{ id: "pinned", label: "Pinned", status: null, members: pinned }] : [];
    for (const a of rest) {
      const r = rankOf(a) || RANK.idle;
      const id = byPriority ? `sec-${r}` : `sp-${a.space}`;
      if (groups.at(-1)?.id === id) groups.at(-1).members.push(a);
      else groups.push({ id, label: byPriority ? SECTION[r] : a.space_name || "", status: byPriority ? SECTION_STATUS[r] : null, members: [a] });
    }

    if (unownedTabs.length) groups.push({ id: OTHER_TABS_GROUP, label: "Other tabs", status: null, members: unownedTabs, showSpace: true });

    // A group's header; it folds the group. Folded, it says how many and the most urgent state.
    const header = (g) => {
      const open = !this.folded.has(g.id);
      const top = mostUrgent(g.members.map((a) => this.mark(a)));
      return h_flex()
        .id(g.id)
        .px(8)
        .pt(8)
        .h(30)
        .flex_none()
        .gap(6)
        .items_center()
        .text_size(11)
        .font_medium()
        .cursor_pointer()
        .hover((s) => s.text_color(t.foreground))
        .on_click((_e, cx) => {
          open ? this.folded.add(g.id) : this.folded.delete(g.id);
          cx.notify();
        })
        .child(div().truncate().text_color(t[g.status] ?? t.dim).child(g.label))
        .when(byPriority || !open, (el) => el.child(div().text_color(t.dim).child(String(g.members.length))))
        .child(svg(`mods/workspace-chrome/chevron-${open ? "down" : "right"}.svg`).size(11).flex_none().text_color(t.dim))
        .child(div().flex_1())
        .when(!open && !byPriority && top && top !== "idle", (el) => el.child(this.status(t, { status: top })));
    };
    const rows = collapsed
      ? list.flatMap(withKids)
      : groups.flatMap((g) => [header(g), ...(this.folded.has(g.id) ? [] : g.members.flatMap((m, i) => (m.other ? [tabRow(t, m, { showSpace: g.showSpace })] : withKids(m, i))))]);

    return v_flex()
      .size_full()
      .min_h(0)
      .on_mouse_up("left", (_e, cx) => {
        this.press = null;
        if (!this.dragged) return;
        this.dragged = null;
        this.dragOver = null;
        cx.notify();
      })
      .bg(t.chrome)
      .border_t(1)
      .border_color(t.border)
      .text_size(13)
      .when(!collapsed, (el) =>
        el.child(
          h_flex()
            .px(16)
            .h(41)
            .pt(14)
            .pb(5)
            .flex_none()
            .items_center()
            .justify_between()
            .child(div().text_size(11.5).font_medium().text_color(t.dim).child("Agents"))
            .child(h_flex().gap(8).items_center()
              .child(headerButton(t, this))
              .child(
              div()
                .id("ag-sort")
                .text_size(11)
                .text_color(t.dim)
                .hover((s) => s.text_color(t.foreground))
                .on_click(() => openOverlay({ mod: "coordinator-agents", kind: "popup", at: "pointer", width: 200, height: 140, props: { sortMenu: true } }))
                .tooltip(`Sort agents: ${sort.label}`)
                .child(svg(`mods/workspace-chrome/${sort.icon}.svg`).size(14)),
            )),
        ),
      )
      .when(list.length === 0 && !collapsed, (el) =>
        el.child(div().px(12).text_size(12).text_color(t.dim).child("No agent status yet. Agents show up here when they report their status. Older versions and agents inside tmux may not.")),
      )
      .child(v_flex().id("ag-list").flex_1().min_h(0).px(collapsed ? 0 : 8).overflow_y_scrollbar().mode("always").track_scroll(this.listScroll).children(rows))
      .when(collapsed, (el) =>
        el.child(
          h_flex()
            .h(28)
            .items_center()
            .justify_center()
            .child(
              div()
                .id("collapse")
                .text_size(13)
                .text_color(t.dim)
                .hover((s) => s.text_color(t.foreground))
                .on_click(toggleSidebar)
                .child("»"),
            ),
        ),
      );
  }
}
