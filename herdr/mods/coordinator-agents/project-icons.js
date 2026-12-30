// A project's own icon: a picture that takes the place of its letter tile.
// `project-icons/icons.json` in the app's folder says which Space has which picture, so a script
// can set one too. The projects list reads it, and shares it with the mod's other copies.
// make_icon.py draws a new picture from a description. The list runs it, because a menu's own work
// stops when the menu closes.

import { appHome, checking, exec, notify, openOverlay, pickFiles, readTextFile, setShared, shared, watchFolder, writeTextFile } from "herdr";
import { describeProject, isPrivateProject } from "./describe-project.js";
import { findIconDrawers, scriptNames } from "./icon-programs.js";

const FOLDER = "project-icons";
// By Space: `{ picture, subject, logo }`, the file's name in the folder and what it was drawn from.
const ICONS = "space.icons";
// By Space: a drawing or a removal that the list has yet to finish. A new project's drawing has `about`, which
// says where the project is, gets its `subject` once it is described, and tells nobody when it fails.
const REQUESTS = "space.icon-requests";
// The icon menu to open again once a logo is picked for it.
const PICKING = "space.icon-picking";
const DRAW_MS = 600000;
const SAVE_TRIES = 5;
const SAVE_WAIT_MS = 300;
const WATCH_WAIT_MS = 30000;

const folder = () => `${appHome()}/${FOLDER}`;
const file = () => `${folder()}/icons.json`;

export const iconOf = (spaceId) => (shared(ICONS) ?? {})[spaceId] ?? null;
export const iconPath = (spaceId) => {
  const picture = iconOf(spaceId)?.picture;
  return picture ? `${FOLDER}/${picture}` : null;
};
export const isDrawing = (spaceId) => (shared(REQUESTS) ?? {})[spaceId]?.kind === "draw";

const request = (spaceId, wanted) => setShared(REQUESTS, { ...shared(REQUESTS), [spaceId]: wanted });
// The picture is named here, so a drawing that starts again after a restart makes the same file.
const pictureFor = (spaceId) => `${spaceId.replace(/[^\w-]/g, "-")}-${Date.now()}.png`;
export const askToDraw = (spaceId, { subject, logo, programs }) => request(spaceId, { kind: "draw", subject, logo, programs, picture: pictureFor(spaceId) });
export const askForFirstIcon = (spaceId, { name, folder, machine, openedIn, programs }) =>
  request(spaceId, { kind: "draw", isQuiet: true, about: { name, folder, machine, openedIn }, programs, picture: pictureFor(spaceId) });
export const askToRemove = (spaceId) => request(spaceId, { kind: "remove" });
export const askForLogo = (menu) => setShared(PICKING, menu);

const isSame = (a, b) => JSON.stringify(a) === JSON.stringify(b);

// Drops a request that is done, and keeps one made since.
function settle(spaceId, done) {
  const { [spaceId]: latest, ...rest } = shared(REQUESTS) ?? {};
  setShared(REQUESTS, isSame(latest, done) ? rest : { ...rest, [spaceId]: latest });
}

const picturesInFolder = async () => new Set((await exec("ls", [folder()])).stdout.split("\n"));

function parse(text) {
  try {
    return text ? JSON.parse(text) : {};
  } catch {
    throw new Error(`${file()} is not valid JSON.`);
  }
}

// An entry whose picture is missing is left out, so its project shows its letter.
async function load() {
  const [saved, pictures] = await Promise.all([readTextFile(file()).then(parse), picturesInFolder()]);
  const icons = Object.fromEntries(Object.entries(saved).filter(([, icon]) => pictures.has(icon?.picture)));
  if (!isSame(icons, shared(ICONS) ?? {})) setShared(ICONS, icons);
}

const log = (e) => console.log(`project icons: ${e.message ?? e}`);

async function pickLogo(menu) {
  const [logo] = (await pickFiles({ prompt: "Use this logo" })) ?? [];
  const again = { ...menu.props.menu, ...(logo ? { logo } : {}) };
  openOverlay({ ...menu, props: { ...menu.props, menu: again } });
}

// The list's part. Setting shared state redraws the list, so nothing here needs to.
export class IconJobs {
  constructor(cx) {
    this.busy = new Set();
    this.sleep = async () => {};
    if (checking()) return;
    cx.spawn(async (cx) => {
      this.sleep = (ms) => cx.sleep(ms);
      for (;;) {
        try {
          await exec("mkdir", ["-p", folder()]);
          const change = watchFolder(folder());
          await load().catch(log);
          await change;
        } catch (e) {
          log(e);
          await cx.sleep(WATCH_WAIT_MS);
        }
      }
    });
  }

  run() {
    if (checking()) return;
    const menu = shared(PICKING);
    if (menu) {
      setShared(PICKING, null);
      this.report(pickLogo(menu));
    }
    for (const [spaceId, wanted] of Object.entries(shared(REQUESTS) ?? {})) {
      if (!this.busy.has(spaceId)) this.answer(spaceId, wanted);
    }
  }

  async report(work, isQuiet = false) {
    try {
      await work;
    } catch (e) {
      if (isQuiet) log(e);
      else notify({ title: "The icon didn't change", body: String(e.message ?? e), level: "error" });
    }
  }

  async answer(spaceId, wanted) {
    this.busy.add(spaceId);
    let current = wanted;
    const describe = async () => { current = await this.describe(spaceId, wanted); };
    if (wanted.about && !wanted.subject) await this.report(describe(), true);
    if (current.subject) await this.report(this.draw(spaceId, current), current.isQuiet);
    if (current.kind === "remove") await this.report(this.save(({ [spaceId]: _removed, ...rest }) => rest));
    this.busy.delete(spaceId);
    settle(spaceId, current);
  }

  // Keeps the description in the request, so a restart goes on from the drawing. A request made meanwhile stays.
  async describe(spaceId, wanted) {
    const described = await describeProject(wanted.about, wanted.programs);
    const isReplaced = !isSame(shared(REQUESTS)?.[spaceId], wanted);
    if (!described || isReplaced) return wanted;
    const next = { ...wanted, ...described };
    request(spaceId, next);
    return next;
  }

  async draw(spaceId, { subject, logo, programs = [], picture, isQuiet, about }) {
    parse(await readTextFile(file()));
    const isDrawn = (await picturesInFolder()).has(picture);
    if (!isDrawn) {
      // A restart can come between the description and this, and the list of private folders can change meanwhile.
      const mustStay = isQuiet && (!about || await isPrivateProject(about));
      if (mustStay) return;
      const usable = programs.length ? programs : scriptNames(await findIconDrawers());
      const args = [`${appHome()}/mods/coordinator-agents/make_icon.py`, `--with=${usable.join(",")}`, ...(logo ? [`--like=${logo}`] : []), "--", subject, `${folder()}/${picture}`];
      const { code, stderr } = await exec("python3", args, { timeout: DRAW_MS });
      if (code !== 0) throw new Error(stderr.trim() || "The script gave no reason.");
    }
    await this.save((icons) => ({ ...icons, [spaceId]: { picture, subject, ...(logo ? { logo } : {}) } }));
  }

  // Reads the file again before each try, since a script or another window can write it meanwhile.
  async save(change) {
    for (let tries = 1; ; tries += 1) {
      try {
        const before = await readTextFile(file());
        await writeTextFile(file(), `${JSON.stringify(change(parse(before)), null, 2)}\n`, before);
        await load();
        return;
      } catch (e) {
        if (tries === SAVE_TRIES) throw e;
        await this.sleep(SAVE_WAIT_MS);
      }
    }
  }
}
