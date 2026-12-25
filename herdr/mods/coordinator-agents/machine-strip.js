// The rows at the bottom of the projects list, one for each machine in a snapshot file, and the
// details a click opens. With no snapshot file there are no rows. Another program writes the file:
// this one only reads it.

import { div } from "gpui-kit";
import { Popup, h_flex, v_flex } from "gpui-base";
import { appHome, checking, home, readTextFile, settings, watchFolder } from "herdr";
import { herdrAddress, machineDetails, machineStatus, parseHerdrNames, parseSnapshot } from "./machine-glance.js";
import { mix } from "./tile.js";

const SNAPSHOT = ".local/state/machine-glance/snapshot.json";
// In the app's folder: each machine's id in the snapshot, and its name in this computer's Herdr.
const HERDR_NAMES = "machine-glance.json";
// How often the reading's age is checked. It also finds a file that did not exist before.
const CHECK_MS = 30000;
const ROW_HEIGHT = 26;
const STRIP_BOTTOM = 10;
const CARD_WIDTH = 320;
const CARD_GAP = 10;
const FACT_HEIGHT = 22;
const MEMORY_WIDTH = 64;
const PROBLEM = { dark: "#e39a63", light: "#9a5418" };

const snapshotFile = () => `${home()}/${SNAPSHOT}`;
const folderOf = (path) => path.slice(0, path.lastIndexOf("/"));
const log = (e) => console.log(`machine glance: ${e.message ?? e}`);

function palette(t) {
  const [dim, muted, foreground] = [t.dim, t.muted, t.foreground].map((color) => color.slice(0, 7));
  return {
    old: dim,
    quiet: mix(dim, muted, 0.6),
    busy: mix(muted, foreground, 0.7),
    problem: settings().dark === false ? PROBLEM.light : PROBLEM.dark,
    label: mix(muted, foreground, 0.55),
    value: muted,
  };
}

const never = () => new Promise(() => {});

// What a file's text says, or `last` when it can't be read.
function parsedOr(last, parse, text) {
  try {
    return parse(text);
  } catch (e) {
    log(e);
    return last;
  }
}

// Watching fails when the folder does not exist yet. The timer then finds the file.
function watchSnapshot() {
  try {
    return watchFolder(folderOf(snapshotFile()));
  } catch (e) {
    log(e);
    return null;
  }
}

export class MachineStrip {
  constructor(cx) {
    this.text = null;
    this.snapshot = null;
    this.namesText = null;
    this.herdrNames = {};
    // The id of the machine whose details are open.
    this.open = null;
    this.isPointed = false;
    if (!checking()) cx.spawn((cx) => this.follow(cx));
  }

  async follow(cx) {
    let shown = null;
    for (;;) {
      const watch = watchSnapshot();
      const change = watch?.catch(never) ?? never();
      try {
        await this.load();
        const now = this.whatShows();
        if (now !== shown) cx.notify();
        shown = now;
      } catch (e) {
        log(e);
      }
      await Promise.race([change, cx.sleep(CHECK_MS)]);
      watch?.cancel();
    }
  }

  // A snapshot that can't be parsed keeps the last reading, which then shows its age.
  async load() {
    const read = (path, take) => readTextFile(path).then(take).catch(log);
    await Promise.all([
      read(snapshotFile(), (text) => {
        if (text === this.text) return;
        this.text = text;
        this.snapshot = text === null ? null : parsedOr(this.snapshot, parseSnapshot, text);
      }),
      read(`${appHome()}/${HERDR_NAMES}`, (text) => {
        if (text === this.namesText) return;
        this.namesText = text;
        this.herdrNames = text === null ? {} : parsedOr(this.herdrNames, parseHerdrNames, text);
      }),
    ]);
  }

  // Changes when a redraw would show something else.
  whatShows() {
    if (!this.snapshot) return "";
    const now = Date.now();
    const rows = this.snapshot.machines.map((m) => [m.id, m.name, machineStatus(this.snapshot, m, now)]);
    return JSON.stringify([rows, this.open && [this.text, this.herdrNames]]);
  }

  toggle(id, cx) {
    this.open = this.open === id ? null : id;
    cx.notify();
  }

  // The strip, or null with no snapshot. `projects` gives the names of the projects that terminals belong to.
  // An error here would stop the whole projects list from drawing.
  render(t, projects, isRail) {
    try {
      return this.strip(t, projects, isRail);
    } catch (e) {
      log(e);
      this.open = null;
      return null;
    }
  }

  strip(t, projects, isRail) {
    const machines = this.snapshot?.machines ?? [];
    if (!machines.length) return null;
    const colors = palette(t);
    const now = Date.now();
    const opened = machines.find((m) => m.id === this.open);
    return v_flex().id("machine-strip").relative().flex_none().pt(8).px(8).pb(STRIP_BOTTOM)
      .on_hover((hovered) => { this.isPointed = hovered; })
      .children(machines.map((m) => this.row(t, colors, m, machineStatus(this.snapshot, m, now), isRail)))
      .child(div().absolute().right(-CARD_GAP).bottom(STRIP_BOTTOM)
        .child(Popup.new("machine-details", div().size(0)).anchor("bottom_left")
          .when(Boolean(opened), (el) => el.content(this.card(t, colors, machineDetails(this.snapshot, opened, now, this.projectOf(projects)))))));
  }

  projectOf(projects) {
    const names = new Map(projects.flatMap((p) => p.nodes.filter((n) => n.terminal).map((n) => [n.terminal, p.name])));
    return (address) => names.get(herdrAddress(address, this.herdrNames)) ?? null;
  }

  // The narrow sidebar has room for the name alone, in its status's color.
  row(t, colors, { id, name }, { parts }, isRail) {
    const isOpen = this.open === id;
    const base = h_flex().id(`glance-${id}`).h(ROW_HEIGHT).flex_none().items_center().rounded(7).text_size(12.5).cursor_pointer()
      .when(isOpen, (el) => el.bg(t.hover))
      .hover((s) => s.bg(t.hover))
      .tooltip(`${name}: ${parts.map((p) => p.text).join(" · ")}`)
      .on_click((_e, cx) => this.toggle(id, cx));
    if (isRail) {
      return base.justify_center().text_color(colors[parts.at(-1).tone])
        .child(div().min_w(0).truncate().child(name));
    }
    return base.pl(8).pr(10).gap(8).text_color(t.muted)
      .child(div().flex_none().child(name))
      .child(h_flex().flex_1().min_w(0).gap(4).justify_end().children(parts.flatMap(({ text, tone }, i) => [
        ...(i ? [div().flex_none().text_color(colors[parts[i - 1].tone]).child("·")] : []),
        div().text_color(colors[tone]).when(i === parts.length - 1, (el) => el.min_w(0).truncate()).when(i < parts.length - 1, (el) => el.flex_none()).child(text),
      ])));
  }

  // A press on a row switches the details itself, so only a press elsewhere closes them here.
  card(t, colors, { name, status, read, problems, facts, slots, top }) {
    const heading = (text) => div().mt(14).mb(4).text_size(11.5).text_color(colors.quiet).child(text);
    const line = (text, tone) => h_flex().h(FACT_HEIGHT).items_center().text_color(colors[tone]).child(div().min_w(0).truncate().child(text));
    const fact = ({ label, value, isProblem = false }) => h_flex().h(FACT_HEIGHT).gap(10).items_center()
      .child(div().flex_none().child(label))
      .child(h_flex().flex_1().min_w(0).justify_end().text_color(isProblem ? colors.problem : colors.value)
        .child(div().id(`fact-${label}`).min_w(0).truncate().tooltip(value).child(value)));
    const using = (row) => h_flex().h(FACT_HEIGHT).gap(10).items_center()
      .child(div().flex_1().min_w(0).truncate().child(row.name))
      .child(div().flex_none().text_color(colors.value).child(row.cores ?? ""))
      .child(h_flex().flex_none().w(MEMORY_WIDTH).justify_end().text_color(colors.value).child(row.memory ?? ""));
    return v_flex().id("machine-card").w(CARD_WIDTH).px(16).py(14).rounded(12).bg(t.popover).shadow_lg().text_size(12.5).text_color(colors.label)
      .on_mouse_down_out((_e, cx) => {
        if (this.isPointed) return;
        this.open = null;
        cx.notify();
      })
      .child(h_flex().mb(8).justify_between().items_center()
        .child(div().text_size(13).font_semibold().text_color(t.foreground).child(name))
        .when(status.isCurrent && Boolean(read), (el) => el.child(div().text_size(11.5).text_color(colors.quiet).child(`Read ${read}`))))
      .when(!status.isCurrent, (el) => el.child(line(status.about ?? "", status.parts[0].tone)))
      .when(!status.isCurrent && Boolean(read), (el) => el.child(heading(`What it said ${read}`)))
      .children(problems.map((text) => line(text, "problem")))
      .children(facts.map(fact))
      .when(slots.length > 0, (el) => el.child(heading("Slots")).children(slots.map(fact)))
      .when(top.length > 0, (el) => el.child(heading("Using the most")).children(top.map(using)));
  }
}
