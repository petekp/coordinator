// Folders whose projects get no icon by themselves, so that nothing about them reaches a model.
// The person lists them in `project-icons/private-folders.json` in the app's folder.
// Every check here rejects when it cannot tell, and its callers then send nothing.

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

// A Mac's disk ignores the case of letters, and has a second path to each of a person's folders.
const comparable = (path) => withoutEndSlash(path).normalize().toLowerCase().replace(/^\/system\/volumes\/data(?=\/)/, "");
const isWithin = (path, parent) => path === parent || path.startsWith(parent === "/" ? parent : `${parent}/`);
const isInOne = (path, parents) => parents.some((parent) => isWithin(path, parent));

// The folder with its links followed, or null when it is not there.
async function realPath(machine, folder) {
  const { code, stdout } = await exec("realpath", [folder], { on: machine, timeout: RESOLVE_MS });
  return code === 0 && stdout.trim() ? stdout.trim() : null;
}

// A listed folder that this machine does not have stays as it is written.
async function pathsOfListed(machine) {
  const written = await Promise.all((await listedFolders()).map((folder) => folderOn(machine, folder)));
  const real = await Promise.all(written.map((folder) => realPath(machine, folder)));
  return [...written, ...real.filter(Boolean)].map(comparable);
}

async function pathOf(machine, folder) {
  const written = await folderOn(machine, folder);
  const real = written.startsWith("/") ? await realPath(machine, written) : null;
  if (!real) throw new Error(`Couldn't tell whether ${written} is in a private folder.`);
  return comparable(real);
}

// `folders`: the ones known for one project. An empty one is not known.
export async function isPrivate(machine, folders) {
  const listed = await pathsOfListed(machine);
  if (!listed.length) return false;
  const known = folders.filter(Boolean);
  if (!known.length) throw new Error("The project's folder is not known.");
  const paths = await Promise.all(known.map((folder) => pathOf(machine, folder)));
  return paths.some((path) => isInOne(path, listed));
}

// Leaves out the files in a private folder. `files` are below `folder`, with no link on the way.
export async function withoutPrivateFiles(machine, folder, files) {
  const listed = await pathsOfListed(machine);
  if (!listed.length || !files.length) return files;
  const parent = await pathOf(machine, folder);
  return files.filter((path) => !isInOne(parent + comparable(path.slice(folder.length)), listed));
}
