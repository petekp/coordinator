import test from "node:test";
import assert from "node:assert/strict";
import { sessionReference } from "../herdr/mods/coordinator-agents/session-reference.js";

const web = { session: "Web", terminal: "t7", project: "Shop", folder: "/home/ana/code/shop", home: "/home/ana", host: "Studio" };
const includesAll = (line, parts) => parts.forEach((part) => assert.ok(line.includes(part), `${part} is missing in: ${line}`));

test("sessionReference opens with the session's name and says how to message it, read it and get an answer", () => {
  const line = sessionReference(web);
  assert.ok(line.startsWith('"Web" (a Herdr session: terminal t7, project Shop, folder ~/code/shop).'), line);
  includesAll(line, ["Studio", "`hc send t7 '<message>'`", "`hc read t7 ", "HC_TERMINAL_ID", "`--wait`"]);
});

test("sessionReference never asks a session on another machine to answer an address that only works here", () => {
  const line = sessionReference({ ...web, terminal: "m2/t7" });
  assert.ok(line.startsWith('"Web" (a Herdr session on m2: terminal m2/t7, project Shop, folder /home/ana/code/shop).'), line);
  includesAll(line, ["Studio", "`hc send m2/t7 '<message>'`", "`hc read m2/t7 ", "`--wait`"]);
  assert.ok(!line.includes("HC_TERMINAL_ID"), line);
});

test("sessionReference leaves out a project named like the session, and a folder or computer that is not known", () => {
  const line = sessionReference({ ...web, project: "Web", folder: undefined, host: undefined });
  assert.ok(line.startsWith('"Web" (a Herdr session: terminal t7). On this computer, '), line);
});

test("sessionReference keeps quotes, backticks and line breaks in names from breaking the line", () => {
  const line = sessionReference({ ...web, session: 'Re "How should\n`gpu` keep', project: "A\nB" });
  assert.ok(line.startsWith("\"Re 'How should 'gpu' keep\" (a Herdr session: terminal t7, project A B, "), line);
  assert.ok(!line.includes("\n"));
});

test("sessionReference shortens only the home folder itself and folders inside it", () => {
  const folderOf = (folder) => sessionReference({ ...web, folder }).match(/folder ([^)]*)\)/)[1];
  assert.deepEqual(["/home/ana", "/home/anabel/x", "/srv"].map(folderOf), ["~", "/home/anabel/x", "/srv"]);
});
