// The projects list's rows for other machines that need attention: one that is away, was rebuilt,
// needs a login, or stops its agents when this one disconnects. They show with no project there too.

import { div, svg } from "gpui-kit";
import { h_flex, v_flex } from "gpui-base";
import { hc, machines, openOverlay, run } from "herdr";
import { machineOf } from "./grouping.js";

const REFRESH_MS = 15000;
const RECONNECTING = "machines.reconnecting";
const REBUILT_WHY = /^a different core answers there \("[^"]+"\)$/;

// Whether a Space or session is on a machine whose own are not listed right now.
export const isOnAwayMachine = (id) => !machines().some((m) => m.layout === "ready" && (m.name ?? "") === machineOf(id));

const isRebuilt = (machine) => machine.state === "unreachable" && REBUILT_WHY.test(machine.why ?? "");
const words = (state) => state.replace(/_/g, " ");

function savedRepairs() {
  try {
    const saved = JSON.parse(localStorage.getItem(RECONNECTING) ?? "{}");
    return Object.fromEntries(Object.entries(saved ?? {}).filter(([, repair]) => repair?.machine).map(([name, repair]) => [name, { ...repair, isBusy: false }]));
  } catch { return {}; }
}

async function ask(args) {
  const { code, stdout, stderr } = await hc([...args, "--json"]);
  if (code === 0) return;
  let message;
  try { message = JSON.parse(stdout || stderr).error?.message; } catch {}
  throw new Error(message || stderr || stdout || "Couldn't connect.");
}

export class OtherMachines {
  constructor(cx) {
    this.all = [];
    // Machines being connected again, by name, kept so a restart in between can finish.
    this.repairs = savedRepairs();
    this.refresh(cx);
    cx.timer.every(REFRESH_MS, (cx) => this.refresh(cx));
  }

  refresh(cx) {
    cx.spawn(async (cx) => {
      try {
        const { code, stdout } = await hc(["machine", "ls", "--json"]);
        const all = code === 0 ? (JSON.parse(stdout).machines ?? []).filter((m) => !m.temporary) : this.all;
        if (JSON.stringify(all) === JSON.stringify(this.all)) return;
        this.all = all;
        cx.notify();
      } catch {}
    });
  }

  saveRepairs() {
    localStorage.setItem(RECONNECTING, JSON.stringify(this.repairs));
  }

  // Forgets the machine that was there and adds the one that answers now, under the same name.
  reconnect(machine, cx) {
    const { name } = machine;
    if (this.repairs[name]?.isBusy) return;
    const repair = (this.repairs[name] ??= { machine, isRemoved: false });
    repair.isBusy = true;
    repair.error = null;
    this.saveRepairs();
    cx.notify();
    cx.spawn(async (cx) => {
      try {
        if (!repair.isRemoved) {
          await ask(["machine", "rm", name]);
          repair.isRemoved = true;
          this.saveRepairs();
        }
        const target = machine.via ? ["--via", machine.target] : [machine.target];
        await ask(["machine", "add", ...target, "--name", name, ...(machine.session ? ["--session", machine.session] : [])]);
        delete this.repairs[name];
      } catch (e) {
        repair.error = String(e.message ?? e);
        repair.isBusy = false;
      }
      this.saveRepairs();
      this.refresh(cx);
      cx.notify();
    });
  }

  // What each machine that needs attention shows: a few words, and what a click does about it.
  attention() {
    const names = [...new Set([...this.all.map((m) => m.name), ...Object.keys(this.repairs)])].sort();
    return names.flatMap((name) => {
      const repair = this.repairs[name];
      const machine = this.all.find((m) => m.name === name) ?? repair.machine;
      const why = machine.why ?? null;
      if (repair || isRebuilt(machine)) {
        const about = repair?.error ?? "This machine was rebuilt or replaced. Click to connect to the new one.";
        return [{ name, state: repair?.error ? "didn't connect" : "rebuilt", about, action: repair?.isBusy ? "Connecting…" : "Connect", act: (cx) => this.reconnect(machine, cx) }];
      }
      if (machine.state === "needs_login") {
        const command = `hc machine login ${name}`;
        return [{
          name, state: "needs a login", about: `Run ${command} in a terminal.`, command,
          action: this.copied === command ? "Copied" : "Copy",
          act: (cx) => { cx.write_to_clipboard(command); this.copied = command; cx.notify(); },
        }];
      }
      if (machine.state !== "connected") return [{ name, state: words(machine.state ?? "asleep"), about: why }];
      if (machine.keeps_running_after_logout === false) {
        return [{ name, state: "stops when you disconnect", about: "Its agents stop when you disconnect.", action: "Fix", act: () => openOverlay({ mod: "machine-add", kind: "dialog", width: 560 }) }];
      }
      const isUnavailable = machines().some((m) => m.name === name && m.layout === "unavailable");
      return isUnavailable ? [{ name, state: "unavailable", about: why }] : [];
    });
  }

  rows(t) {
    return this.attention().map(({ name, state, about, action, act, command }) => v_flex().flex_none()
      .child(h_flex().id(`machine-${name}`).h(26).pl(7).pr(8).gap(9).items_center().rounded(8).text_size(12.5).text_color(t.dim)
        .when(Boolean(about), (el) => el.tooltip(about ?? ""))
        .child(h_flex().w(20).flex_none().justify_center().child(svg("mods/workspace-chrome/server.svg").size(13).text_color(t.dim)))
        .child(div().flex_shrink(1).min_w(0).truncate().child(name))
        .child(div().flex_1().min_w(0).truncate().text_size(11.5).child(state))
        .when(Boolean(action), (el) => el.child(div().id(`machine-act-${name}`).flex_none().text_size(11.5).text_color(t.muted).cursor_pointer()
          .hover((s) => s.text_color(t.foreground)).on_click((_e, cx) => act(cx)).child(action ?? ""))))
      .when(Boolean(command), (el) => el.child(div().pl(36).pr(8).pb(4).truncate().text_size(11.5).text_color(t.dim).child(command ?? ""))));
  }

  // In the narrow sidebar a machine is one icon. A click there shows the machines in Settings.
  railRows(t) {
    return this.attention().map(({ name, state }) => h_flex().id(`machine-${name}`).h(28).flex_none().items_center().justify_center().rounded(8)
      .cursor_pointer().hover((s) => s.bg(t.hover)).tooltip(`${name}: ${state}`)
      .on_click(() => run("app.settings", { section: "machines" }))
      .child(svg("mods/workspace-chrome/server.svg").size(13).text_color(t.dim)));
  }
}
