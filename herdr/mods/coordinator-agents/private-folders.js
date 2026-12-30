// Folders whose projects get no icon by themselves, so that nothing about them reaches a model.
// The person lists them in `project-icons/private-folders.json` in the app's folder.

import { appHome, exec, readTextFile } from "herdr";
import { folderOn, withoutEndSlash } from "./start-programs.js";

const RESOLVE_MS = 10000;
const file = () => `${appHome()}/project-icons/private-folders.json`;

function parse(text) {
  try {
    return JSON.parse(text);
  } catch {
    return null;
  }
}

async function listedFolders() {
  const text = await readTextFile(file());
  if (text === null) return [];
  const listed = parse(text);
  const isList = Array.isArray(listed) && listed.every((folder) => typeof folder === "string" && /^(\/|~$|~\/)/.test(folder));
  if (!isList) throw new Error(`${file()} is not a JSON list of folders such as "~/Work".`);
  return listed;
}

// A folder as it is written, and with its links followed when it exists. A Mac's disk ignores the case of letters.
async function pathsOf(machine, folder) {
  const written = await folderOn(machine, folder);
  const { code, stdout } = await exec("realpath", [written], { on: machine, timeout: RESOLVE_MS });
  const paths = code === 0 ? [written, stdout.trim()] : [written];
  return paths.map((path) => withoutEndSlash(path).toLowerCase());
}

const isWithin = (path, parent) => path === parent || path.startsWith(parent === "/" ? parent : `${parent}/`);

// Rejects when the list cannot be read, so that a mistake in it sends nothing.
export async function isPrivate(machine, folders) {
  const listed = await listedFolders();
  if (!listed.length) return false;
  const pathsOfAll = async (all) => (await Promise.all(all.filter(Boolean).map((folder) => pathsOf(machine, folder)))).flat();
  const [paths, parents] = await Promise.all([pathsOfAll(folders), pathsOfAll(listed)]);
  return paths.some((path) => parents.some((parent) => isWithin(path, parent)));
}
