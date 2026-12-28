import test from "node:test";
import assert from "node:assert/strict";
import { sessionReference } from "../herdr/mods/coordinator-agents/session-reference.js";

const web = { session: "Web", terminal: "t7", project: "Shop", folder: "/home/ana/code/shop", home: "/home/ana" };

test("sessionReference is one line that opens with the session's name and gives its address in both commands", () => {
  const line = sessionReference(web);
  assert.ok(line.startsWith('"Web" (a Herdr session on this computer: terminal t7, project Shop, folder ~/code/shop).'), line);
  assert.ok(line.includes("`hc send t7 '<message>'`") && line.includes("`hc read t7`"), line);
  assert.ok(!line.includes("\n"));
});

test("sessionReference leaves out a project named like the session, and a folder that is not known", () => {
  assert.ok(sessionReference({ ...web, project: "Web", folder: undefined }).startsWith('"Web" (a Herdr session on this computer: terminal t7).'));
});

test("sessionReference names the other machine, and keeps its folder in full", () => {
  const line = sessionReference({ ...web, terminal: "m2/t7" });
  assert.ok(line.startsWith('"Web" (a Herdr session on m2: terminal m2/t7, project Shop, folder /home/ana/code/shop).'), line);
  assert.ok(line.includes("`hc read m2/t7`"), line);
});

test("sessionReference shortens only the home folder itself and folders inside it", () => {
  const folderOf = (folder) => sessionReference({ ...web, folder }).match(/folder ([^)]*)\)/)[1];
  assert.deepEqual(["/home/ana", "/home/anabel/x", "/srv"].map(folderOf), ["~", "/home/anabel/x", "/srv"]);
});
