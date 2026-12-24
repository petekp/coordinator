// A project's own icon: a picture that takes the place of its letter tile.
// `project-icons/icons.json` in the app's folder says which Space has which picture, so a script
// can set one too. The projects list reads it, and shares it with the mod's other copies.
// make_icon.py draws a new picture from a description. The list runs it, because a menu's own work
// stops when the menu closes.

import { appHome, checking, exec, notify, openOverlay, pickFiles, readTextFile, setShared, shared, watchFolder, writeTextFile } from "herdr";

const FOLDER = "project-icons";
const ICONS = "space.icons";
// What a menu asks the list for, by Space.
const REQUESTS = "space.icon-requests";
const DRAW_MS = 600000;
const SAVE_TRIES = 5;

const folder = () => `${appHome()}/${FOLDER}`;
const file = () => `${folder()}/icons.json`;

// `{ picture, subject, logo }`: the file's name in the folder, and what it was drawn from.
export const iconOf = (spaceId) => (shared(ICONS) ?? {})[spaceId] ?? null;
export const iconPath = (spaceId) => {
  const picture = iconOf(spaceId)?.picture;
  return picture ? `${FOLDER}/${picture}` : null;
};
export const isDrawing = (spaceId) => (shared(REQUESTS) ?? {})[spaceId]?.kind === "draw";

export const ask = (spaceId, request) => setShared(REQUESTS, { ...shared(REQUESTS), [spaceId]: request });

// Drops a request that is done, and keeps one made since.
function settle(spaceId, request) {
  const { [spaceId]: latest, ...rest } = shared(REQUESTS) ?? {};
  setShared(REQUESTS, isSame(latest, request) ? rest : { ...rest, [spaceId]: latest });
}

const isSame = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const isPicture = (name) => typeof name === "string" && /^[\w.-]+\.png$/i.test(name);

export function parseIcons(text) {
  const saved = text ? JSON.parse(text) : {};
  return Object.fromEntries(Object.entries(saved).filter(([, icon]) => isPicture(icon?.picture)));
}

async function load() {
  const icons = parseIcons(await readTextFile(file()));
  if (!isSame(icons, shared(ICONS) ?? {})) setShared(ICONS, icons);
}

// Reads the file again before each try, since a script or another window can write it meanwhile.
async function save(change) {
  for (let tries = 1; ; tries += 1) {
    const before = await readTextFile(file());
    const icons = change(parseIcons(before));
    try {
      await writeTextFile(file(), `${JSON.stringify(icons, null, 2)}\n`, before);
      setShared(ICONS, icons);
      return;
    } catch (e) {
      if (tries === SAVE_TRIES) throw e;
    }
  }
}

async function draw(spaceId, { subject, logo }) {
  const picture = `${spaceId.replace(/[^\w-]/g, "-")}-${Date.now()}.png`;
  const args = [`${appHome()}/mods/coordinator-agents/make_icon.py`, subject, `${folder()}/${picture}`, ...(logo ? ["--like", logo] : [])];
  const { code, stderr } = await exec("python3", args, { timeout: DRAW_MS });
  if (code !== 0) throw new Error(stderr.trim() || "The script gave no reason.");
  await save((icons) => ({ ...icons, [spaceId]: { picture, subject, ...(logo ? { logo } : {}) } }));
}

const remove = (spaceId) => save(({ [spaceId]: _removed, ...rest }) => rest);

async function pickLogo({ menu }) {
  const [logo] = (await pickFiles({ prompt: "Use this logo" })) ?? [];
  openOverlay({ ...menu, props: { ...menu.props, menu: { ...menu.props.menu, ...(logo ? { logo } : {}) } } });
}

const ANSWERS = { draw, remove, logo: (_spaceId, request) => pickLogo(request) };

// The list's part. Setting shared state redraws the list, so neither method needs to.
export class IconJobs {
  constructor(cx) {
    this.busy = new Set();
    // A drawing that an app restart cut short starts again. A file picker does not come back.
    this.leftOver = Object.entries(shared(REQUESTS) ?? {}).filter(([, request]) => request.kind !== "draw");
    if (checking()) return;
    cx.spawn(async () => {
      await exec("mkdir", ["-p", folder()]);
      for (;;) {
        try { await load(); } catch (e) { console.log(`project icons: ${e.message ?? e}`); }
        await watchFolder(folder());
      }
    });
  }

  run() {
    if (checking()) return;
    for (const [spaceId, request] of this.leftOver.splice(0)) settle(spaceId, request);
    for (const [spaceId, request] of Object.entries(shared(REQUESTS) ?? {})) {
      if (!this.busy.has(spaceId)) this.answer(spaceId, request);
    }
  }

  async answer(spaceId, request) {
    this.busy.add(spaceId);
    try {
      await ANSWERS[request.kind](spaceId, request);
    } catch (e) {
      notify({ title: "The icon didn't change", body: String(e.message ?? e), level: "error" });
    }
    this.busy.delete(spaceId);
    settle(spaceId, request);
  }
}
