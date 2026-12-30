import test from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";

const NAMES = ["appHome", "checking", "closeOverlay", "exec", "home", "knownAgents", "layout", "machines", "notify", "openOverlay", "pickFiles", "props", "readTextFile", "run", "setShared", "shared", "spaces", "watchFolder", "window", "writeTextFile"];
const moduleOf = (lines) => `data:text/javascript,${encodeURIComponent(lines.join("\n"))}`;
const STUBS = {
  herdr: moduleOf(NAMES.map((n) => `export const ${n} = (...args) => globalThis.app.${n}(...args);`)),
  "gpui-kit": moduleOf(["div", "image", "svg"].map((n) => `export const ${n} = globalThis.element;`)),
  "gpui-base": moduleOf([
    ...["h_flex", "v_flex"].map((n) => `export const ${n} = globalThis.element;`),
    "export const Input = { new: globalThis.element };",
    "export const InputState = { new: ({ value = \"\" }) => ({ value: () => value, focus() {}, on(_event, changed) { this.type = (text, cx) => { value = text; changed({}, cx); }; } }) };",
  ]),
};
registerHooks({ resolve: (name, context, next) => (STUBS[name] ? { url: STUBS[name], shortCircuit: true } : next(name, context)) });

globalThis.element = () => {
  const words = [];
  const add = (kid) => words.push(...(typeof kid === "string" ? [kid] : kid.words));
  const node = new Proxy({ words }, {
    get: (target, name) => target[name] ?? ((...args) => {
      if (name === "child") add(args[0]);
      if (name === "children") args[0].forEach(add);
      return node;
    }),
  });
  return node;
};
const { IconJobs, askToDraw, askToRemove, iconOf, isDrawing } = await import("../herdr/mods/coordinator-agents/project-icons.js");
const { drawNewProjects, expectProject, setWantsIcon, wantsIcon } = await import("../herdr/mods/coordinator-agents/new-project-icon.js");
const { IconMenu, openIconMenu } = await import("../herdr/mods/coordinator-agents/icon-menu.js");
const { ProjectMenu } = await import("../herdr/mods/coordinator-agents/start-menus.js");
const { newProjectNote } = await import("../herdr/mods/coordinator-agents/icon-programs.js");

const settled = () => new Promise((resolve) => setTimeout(resolve, 10));
const space = (id, name, folder = "/me/Code", machine = null) => ({ id, name, named: true, folder, machine, active: true });
const kite = { shownName: "Kite", name: "Kite", folder: "/me/Code", machine: null, programs: ["agy", "claude"] };

function start({ files = {}, state = {}, open = [], links = {}, missing = [], privateFolders = null } = {}) {
  const app = globalThis.app = {
    text: "{}", pictures: new Set(), state, open, files, scripts: [], notices: [], calls: [],
    appHome: () => "/app",
    checking: () => false,
    home: () => "/me",
    spaces: () => structuredClone(app.open),
    shared: (key) => structuredClone(app.state[key]),
    setShared: (key, value) => { app.state[key] = JSON.parse(JSON.stringify(value)); },
    notify: (notice) => app.notices.push(notice),
    machines: () => [{ name: null, layout: "ready" }],
    readTextFile: async (path) => (path === "/app/project-icons/private-folders.json" ? privateFolders : app.text),
    writeTextFile: async (_path, text) => { app.text = text; },
    watchFolder: () => new Promise(() => {}),
    exec: async (command, args, options) => {
      const said = (stdout) => ({ code: 0, stdout, stderr: "" });
      app.calls.push({ command, args, on: options?.on ?? null });
      if (command === "ls") return said([...app.pictures].join("\n"));
      if (command === "printenv") return said("/home/me\n");
      if (command === "realpath") return missing.includes(args[0]) ? { code: 1, stdout: "", stderr: "" } : said(`${links[args[0]] ?? args[0]}\n`);
      if (command === "head") return said(app.files[args.at(-1)]);
      if (command === "find") {
        const [folder, depth] = [args[1], Number(args[args.indexOf("-maxdepth") + 1])];
        const wantsRepos = args.includes(".git");
        const wantsPictures = args.includes("*logo*");
        return said(Object.keys(app.files).filter((path) => {
          const parts = path.startsWith(`${folder}/`) ? path.slice(folder.length + 1).split("/") : [];
          const isRepo = parts.at(-1) === ".git";
          return parts.length > 0 && parts.length <= depth && isRepo === wantsRepos && (!wantsPictures || /logo|icon/.test(parts.at(-1)));
        }).join("\n"));
      }
      if (command !== "python3") return said("");
      return new Promise((resolve) => app.scripts.push({
        script: args[0].split("/").at(-1), args,
        describe: (subject, logo = null) => resolve(said(JSON.stringify({ subject, logo }))),
        draw: () => { app.pictures.add(args.at(-1).split("/").at(-1)); resolve(said("")); },
        fail: () => resolve({ code: 1, stdout: "", stderr: "The image model is busy." }),
      }));
    },
  };
  app.jobs = new IconJobs({ spawn: (body) => { body({ sleep: async () => {} }); } });
  app.render = async () => { drawNewProjects(); app.jobs.run(); await settled(); };
  return app;
}

test("a new project is described and drawn once, and keeps its description", async () => {
  const app = start({ open: [space("old", "Kite")] });
  expectProject(kite);
  await app.render();
  assert.equal(app.scripts.length, 0);
  app.open = [...app.open, space("new", "Kite")];
  await app.render();
  assert.equal(isDrawing("new"), true);
  app.scripts[0].describe("a red kite");
  await settled();
  await app.render();
  app.scripts[1].draw();
  await settled();
  await app.render();
  assert.deepEqual(app.scripts.map((s) => s.script), ["describe_icon.py", "make_icon.py"]);
  assert.ok(app.scripts.every((s) => s.args.includes("--with=agy,claude")));
  assert.equal(iconOf("new").subject, "a red kite");
  assert.deepEqual([isDrawing("new"), iconOf("old")], [false, null]);
});

test("a Space that nobody made from the menu gets no icon", async () => {
  const app = start();
  app.open = [space("new", "Kite")];
  await app.render();
  expectProject(kite);
  app.open = [...app.open, space("worktree", "Boat"), space("lab/s1", "Kite", "/me/Code", "lab")];
  await app.render();
  assert.equal(app.scripts.length, 0);
});

test("two projects of one name each get the icon of their own folder", async () => {
  const app = start({ files: { "/me/a/README.md": "About a", "/me/b/README.md": "About b" } });
  expectProject({ ...kite, folder: "/me/a/" });
  expectProject({ ...kite, folder: "/me/b//" });
  app.open = [space("s1", "Kite", "/me/a")];
  await app.render();
  app.open = [{ ...app.open[0], active: false }, space("s2", "Kite", "/me/b/")];
  await app.render();
  assert.deepEqual(app.scripts.map((s) => s.args.find((a) => a.startsWith("--readme="))), ["--readme=About a", "--readme=About b"]);
});

test("a Space made on another screen takes no icon, and the folder chooses between two on this one", async () => {
  const app = start();
  expectProject(kite);
  const elsewhere = { ...space("elsewhere", "Kite"), active: false };
  app.open = [elsewhere];
  await app.render();
  assert.equal(app.scripts.length, 0);
  app.open = [elsewhere, space("beside", "Kite", "/me/other"), space("own", "Kite")];
  await app.render();
  assert.deepEqual([isDrawing("own"), isDrawing("elsewhere"), isDrawing("beside")], [true, false, false]);
});

test("the only new Space of that name takes the icon, however its folder is written", async () => {
  const app = start();
  expectProject({ ...kite, folder: "/tmp/kite" });
  app.open = [space("new", "Kite", "/private/tmp/kite")];
  await app.render();
  assert.equal(isDrawing("new"), true);
});

test("the icon menu looks again for programs that the list did not find", async () => {
  const app = start({ open: [space("s1", "Kite")] });
  app.knownAgents = async () => { throw new Error("The check failed."); };
  app.openOverlay = ({ props }) => { app.opened = props.menu; };
  openIconMenu({ space: "s1", name: "Kite" });
  app.knownAgents = async () => [{ key: "codex", name: "Codex", installed: true }];
  const menu = new IconMenu(app.opened, { timer: { after() {} }, spawn: (work) => work({ notify() {} }) });
  const said = () => menu.render({}).words.join(" ");
  assert.doesNotMatch(said(), /OpenAI/);
  await settled();
  assert.match(said(), /OpenAI/);
});

test("a drawing asked for while no program was known looks for them again", async () => {
  const app = start({ open: [space("s1", "Kite")] });
  app.knownAgents = async () => [{ key: "codex", name: "Codex", installed: true }];
  askToDraw("s1", { subject: "a red kite", logo: null, programs: [] });
  await app.render();
  assert.ok(app.scripts[0].args.includes("--with=codex"));
});

test("a project whose Space never appears is forgotten", async (t) => {
  const app = start();
  expectProject(kite);
  t.mock.timers.enable({ apis: ["Date"], now: Date.now() + 10 * 60 * 1000 });
  drawNewProjects();
  app.open = [space("late", "Kite")];
  drawNewProjects();
  assert.equal(isDrawing("late"), false);
});

test("a failure at either step leaves the letter and tells nobody", async () => {
  for (const failsAt of [0, 1]) {
    const app = start();
    expectProject(kite);
    app.open = [space("new", "Kite")];
    await app.render();
    if (failsAt === 1) app.scripts[0].describe("a red kite");
    await settled();
    app.scripts[failsAt].fail();
    await settled();
    await app.render();
    assert.equal(app.scripts.length, failsAt + 1);
    assert.deepEqual([app.notices, isDrawing("new"), iconOf("new")], [[], false, null]);
  }
});

test("a restart goes on from the description", async () => {
  const app = start();
  expectProject(kite);
  app.open = [space("new", "Kite")];
  await app.render();
  app.scripts[0].describe("a red kite");
  await settled();
  const restarted = start({ state: app.state, open: app.open });
  await restarted.render();
  assert.deepEqual(restarted.scripts.map((s) => s.script), ["make_icon.py"]);
});

test("what the person asks for during the description wins", async () => {
  const app = start();
  expectProject(kite);
  app.open = [space("new", "Kite"), space("other", "Boat")];
  await app.render();
  askToDraw("new", { subject: "a blue boat", logo: null, programs: ["agy"] });
  app.scripts[0].describe("a red kite");
  await settled();
  await app.render();
  assert.equal(app.scripts.length, 2);
  assert.ok(app.scripts[1].args.includes("a blue boat"));
  app.scripts[1].fail();
  await settled();
  assert.equal(app.notices.length, 1);
  askToRemove("new");
  await app.render();
  assert.equal(isDrawing("new"), false);
});

async function sentFor(files, { machine = null, privateFolders, links, missing, openedIn, ...project } = {}) {
  const app = start({ files, privateFolders, links, missing });
  expectProject({ ...kite, machine, ...project });
  app.open = [space("new", "Kite", openedIn ?? project.folder ?? kite.folder, machine)];
  await app.render();
  const sent = app.scripts[0]?.args.slice(2) ?? null;
  return { sent, app };
}

test("a README and logo are read only from the project's own folder", async () => {
  const own = { "/me/Code/README.md": "About kites", "/me/Code/docs/icon.png": "", "/me/Code/docs/logo.svg": "" };
  assert.deepEqual((await sentFor(own)).sent, ["--name=Kite", "--readme=About kites", "--logo=/me/Code/docs/logo.svg", "--logo=/me/Code/docs/icon.png"]);
  assert.deepEqual((await sentFor({ ...own, "/me/Code/other/.git": "" })).sent, ["--name=Kite", "--readme="]);
  assert.deepEqual((await sentFor({ "/me/README.md": "Private" }, { folder: "/me" })).sent, ["--name=Kite", "--readme="]);
  const holder = { ...own, "/me/Code/.git": "", "/me/Code/other/.git": "" };
  assert.ok((await sentFor(holder)).sent.includes("--readme=About kites"));
});

test("on another machine the README is read there and no logo is sent", async () => {
  const { sent, app } = await sentFor({ "/srv/kite/README.md": "About kites", "/srv/kite/logo.png": "" }, { machine: "lab", folder: "/srv/kite" });
  assert.deepEqual(sent, ["--name=Kite", "--readme=About kites"]);
  assert.ok(app.calls.filter((c) => ["find", "head"].includes(c.command)).every((c) => c.on === "lab"));
});

test("a project with no name and an empty folder is not drawn", async () => {
  const { sent, app } = await sentFor({}, { name: "" });
  assert.equal(sent, null);
  assert.deepEqual([isDrawing("new"), app.notices], [false, []]);
});

test("nothing is sent for a project in a private folder, however the folder is written", async () => {
  const privateFolders = JSON.stringify(["~/Work", "/srv/secret/"]);
  const sentIn = async (project) => (await sentFor({}, { privateFolders, ...project })).sent;
  for (const folder of ["/me/Work", "/me/Work/", "/me/Work/kite", "/me/work/kite", "/srv/secret"]) assert.equal(await sentIn({ folder }), null, folder);
  assert.equal(await sentIn({ folder: "/me/link", links: { "/me/link": "/me/Work/kite" } }), null);
  assert.equal(await sentIn({ folder: "/data/kite", links: { "/me/Work": "/data" } }), null);
  assert.equal(await sentIn({ folder: "", openedIn: "/me/Work" }), null);
  assert.equal(await sentIn({ folder: "/home/me/Work/kite", machine: "lab" }), null);
  assert.equal(await sentIn({ folder: "/System/Volumes/Data/me/Work/kite" }), null);
  for (const folder of ["/me", "/me/Workshop", "/me/Code"]) assert.ok(await sentIn({ folder }), folder);
});

test("nothing is sent when nobody can tell whether the folder is private", async () => {
  const privateFolders = '["~/Work"]';
  for (const project of [{ folder: "/me/new", missing: ["/me/new"] }, { folder: "Work/kite" }, { folder: "", openedIn: "" }]) {
    assert.equal((await sentFor({}, { privateFolders, ...project })).sent, null, project.folder);
    assert.ok((await sentFor({}, project)).sent, project.folder);
  }
  assert.ok((await sentFor({}, { privateFolders, missing: ["/me/Work"] })).sent);
});

test("a logo in a private folder stays out of the project around it", async () => {
  const files = { "/me/Code/.git": "", "/me/Code/clients/logo.png": "", "/me/Code/docs/icon.png": "" };
  const { sent } = await sentFor(files, { privateFolders: '["~/Code/Clients"]' });
  assert.deepEqual(sent, ["--name=Kite", "--readme=", "--logo=/me/Code/docs/icon.png"]);
});

test("a project described before its folder became private is not drawn", async () => {
  const about = { name: "Kite", folder: "/me/Work", machine: null, openedIn: "/me/Work" };
  const described = { kind: "draw", isQuiet: true, about, subject: "a red kite", logo: null, programs: ["agy"], picture: "new-1.png" };
  for (const request of [described, { ...described, about: undefined }]) {
    const app = start({ privateFolders: '["~/Work"]', state: { "space.icon-requests": { new: request } }, open: [space("new", "Kite", "/me/Work")] });
    await app.render();
    assert.deepEqual([app.scripts.length, isDrawing("new")], [0, false]);
  }
});

test("nothing is sent while the list of private folders has a mistake in it", async () => {
  for (const privateFolders of ["", "[", '{"folders": []}', '["Work"]']) {
    const { sent, app } = await sentFor({}, { privateFolders });
    assert.deepEqual([sent, isDrawing("new"), app.notices], [null, false, []], privateFolders);
  }
});

test("the menu says at once that a private folder sends nothing", async () => {
  const app = start({ privateFolders: '["~/Work"]' });
  const cx = { notify() {}, spawn: (work) => work(cx), timer: { after() {} } };
  const drawers = [{ key: "claude", company: "Anthropic", through: "Anthropic" }];
  const menu = new ProjectMenu({ programs: [], drawers }, cx);
  const line = () => menu.render({}).words.find((words) => words.startsWith("Sends"));
  await settled();
  assert.match(line(), /to Anthropic/);
  menu.folder.type("~/Work/kite", cx);
  await settled();
  assert.match(line(), /^Sends nothing for a private folder/);
  menu.folder.type("", cx);
  await settled();
  assert.equal(line(), "Sends nothing. The project shows its letter.");
  menu.folder.type("~/Code", cx);
  await settled();
  assert.match(line(), /to Anthropic/);
  assert.equal(app.scripts.length, 0);
});

test("the row is on until it is turned off", () => {
  start();
  assert.equal(wantsIcon(), true);
  setWantsIcon(false);
  assert.equal(wantsIcon(), false);
});

test("the menu says that OpenAI gets a README from nobody", () => {
  const [agy, codex, claude] = [["antigravity", "Google"], ["codex", "OpenAI"], ["claude", "Anthropic"]].map(([key, company]) => ({ key, company, through: company }));
  assert.equal(newProjectNote([codex], true), "Sends its name to OpenAI.");
  assert.match(newProjectNote([agy, codex, claude], true), /README and logo to Google, or Anthropic if that fails\. OpenAI may get its name, logo and description\./);
  assert.doesNotMatch(newProjectNote([agy, claude], false), /logo|OpenAI/);
});
