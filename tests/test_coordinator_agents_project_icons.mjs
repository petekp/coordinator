import test from "node:test";
import assert from "node:assert/strict";
import { registerHooks } from "node:module";

const NAMES = ["appHome", "checking", "exec", "home", "knownAgents", "notify", "openOverlay", "pickFiles", "readTextFile", "setShared", "shared", "watchFolder", "writeTextFile"];
const stub = `data:text/javascript,${encodeURIComponent(NAMES.map((n) => `export const ${n} = (...args) => globalThis.app.${n}(...args);`).join("\n"))}`;
registerHooks({ resolve: (name, context, next) => (name === "herdr" ? { url: stub, shortCircuit: true } : next(name, context)) });
const { IconJobs, askForLogo, askToDraw, askToRemove, iconOf, isDrawing } = await import("../herdr/mods/coordinator-agents/project-icons.js");

const FILE = "/app/project-icons/icons.json";
const settled = () => new Promise((resolve) => setTimeout(resolve, 10));

function start({ icons = {}, pictures = [], state = {} } = {}) {
  const app = globalThis.app = {
    text: JSON.stringify(icons), pictures: new Set(pictures), state, drawings: [], notices: [], overlays: [],
    appHome: () => "/app",
    checking: () => false,
    shared: (key) => app.state[key],
    setShared: (key, value) => { app.state[key] = value; },
    notify: (notice) => app.notices.push(notice),
    openOverlay: (overlay) => app.overlays.push(overlay),
    pickFiles: async () => ["/logos/kite.png"],
    readTextFile: async () => app.text,
    writeTextFile: async (_path, text, expected) => {
      if (expected !== app.text) throw new Error("The file changed.");
      app.text = text;
    },
    watchFolder: () => new Promise(() => {}),
    exec: async (command, args) => {
      if (command !== "python3") return { code: 0, stdout: command === "ls" ? [...app.pictures].join("\n") : "", stderr: "" };
      const picture = args.at(-1).split("/").at(-1);
      return new Promise((resolve) => app.drawings.push({
        args,
        finish: () => { app.pictures.add(picture); resolve({ code: 0, stdout: "", stderr: "" }); },
        fail: (stderr) => resolve({ code: 1, stdout: "", stderr }),
      }));
    },
  };
  app.jobs = new IconJobs({ spawn: (body) => { body({ sleep: async () => {} }); } });
  app.saved = () => JSON.parse(app.text);
  return app;
}

async function run(app) {
  app.jobs.run();
  await settled();
}

test("a drawing runs once, and its picture is saved beside the other projects' icons", async () => {
  const app = start({ icons: { garden: { picture: "leaf.png" } }, pictures: ["leaf.png"] });
  askToDraw("laptop/studio", { subject: "-a red kite", logo: null });
  await run(app);
  await run(app);
  assert.equal(app.drawings.length, 1);
  assert.equal(isDrawing("laptop/studio"), true);
  app.drawings[0].finish();
  await settled();
  assert.equal(isDrawing("laptop/studio"), false);
  assert.equal(iconOf("laptop/studio").subject, "-a red kite");
  assert.deepEqual(Object.keys(app.saved()), ["garden", "laptop/studio"]);
});

test("a drawing that fails says why and keeps the old icon", async () => {
  const icons = { studio: { picture: "old.png" } };
  const app = start({ icons, pictures: ["old.png"] });
  askToDraw("studio", { subject: "a kite", logo: null });
  await run(app);
  app.drawings[0].fail("The image model is busy.");
  await settled();
  assert.deepEqual(app.saved(), icons);
  assert.equal(app.notices[0].body, "The image model is busy.");
  assert.equal(isDrawing("studio"), false);
});

test("a finished drawing is saved after a script has finished writing the file", async () => {
  const app = start();
  askToDraw("studio", { subject: "a kite", logo: null });
  await run(app);
  const { writeTextFile } = app;
  app.text = '{ "garden": ';
  let reads = 0;
  app.readTextFile = async () => {
    reads += 1;
    if (reads === 2) app.text = '{ "garden": { "picture": "leaf.png" } }';
    return app.text;
  };
  app.writeTextFile = writeTextFile;
  app.drawings[0].finish();
  await settled();
  assert.deepEqual(Object.keys(app.saved()), ["garden", "studio"]);
  assert.deepEqual(app.notices, []);
});

test("removing an icon during its drawing wins, also after a restart", async () => {
  const app = start({ icons: { studio: { picture: "old.png" } }, pictures: ["old.png"] });
  askToDraw("studio", { subject: "a kite", logo: null });
  await run(app);
  askToRemove("studio");
  app.drawings[0].finish();
  await settled();
  await run(app);
  assert.deepEqual(app.saved(), {});

  const restarted = start({ icons: { studio: { picture: "old.png" } }, pictures: ["old.png"], state: { "space.icon-requests": { studio: { kind: "remove" } } } });
  await run(restarted);
  assert.deepEqual(restarted.saved(), {});
});

test("a drawing that finished while the app was closed is not drawn again", async () => {
  const wanted = { kind: "draw", subject: "a kite", logo: null, picture: "studio-1.png" };
  const app = start({ pictures: ["studio-1.png"], state: { "space.icon-requests": { studio: wanted } } });
  await run(app);
  assert.equal(app.drawings.length, 0);
  assert.equal(app.saved().studio.picture, "studio-1.png");
});

test("picking a logo reopens the menu while a drawing goes on", async () => {
  const app = start();
  askToDraw("studio", { subject: "a kite", logo: null });
  await run(app);
  askForLogo({ kind: "popup", props: { menu: { space: "studio", subject: "a kite" } } });
  await run(app);
  assert.deepEqual(app.overlays[0].props.menu, { space: "studio", subject: "a kite", logo: "/logos/kite.png" });
  assert.equal(isDrawing("studio"), true);
});

test("an entry whose picture is missing shows no icon and stays in the file", async () => {
  const app = start({ icons: { studio: { picture: "gone.png" }, garden: { picture: "leaf.png" } }, pictures: ["leaf.png"] });
  await settled();
  assert.equal(iconOf("studio"), null);
  assert.equal(iconOf("garden").picture, "leaf.png");
  askToRemove("garden");
  await run(app);
  assert.deepEqual(Object.keys(app.saved()), ["studio"]);
});
