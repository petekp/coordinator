// Reads what a new project's folder says about it, and has describe_icon.py turn that into a description of its icon.

import { appHome, exec } from "herdr";
import { isPrivate, withoutPrivateFiles } from "./private-folders.js";
import { homeOn, withoutEndSlash } from "./start-programs.js";

const READ_MS = 20000;
// Longer than describe_icon.py gives all its programs together.
const DESCRIBE_MS = 360000;
const README_BYTES = 6000;
const MOST_LOGOS = 4;
const README = /^readme(\.(md|markdown|mdx|txt|rst))?$/i;
const MANIFESTS = new Set(["package.json", "pyproject.toml", "Cargo.toml", "go.mod", "Package.swift", "Gemfile", "composer.json"]);

// How many folders down a path is: 1 for a file right in the project's folder.
const depthIn = (folder, path) => path.slice(folder.length + 1).split("/").length;
const nameOf = (path) => path.split("/").pop();

// `find` follows no link inside the folder, so a linked README cannot bring in a file from elsewhere.
async function find(machine, folder, ...tests) {
  const { stdout } = await exec("find", ["-H", folder, "-mindepth", "1", ...tests], { on: machine, timeout: READ_MS });
  return stdout.split("\n").filter((path) => path.startsWith(`${folder}/`));
}

const LOGO_TESTS = ["(", "-name", ".*", "-o", "-name", "node_modules", "-o", "-name", "vendor", ")", "-prune", "-o", "-type", "f", "-size", "-4096k",
  "(", "-iname", "*logo*", "-o", "-iname", "*icon*", ")", "(", "-iname", "*.png", "-o", "-iname", "*.svg", "-o", "-iname", "*.webp", "-o", "-iname", "*.jpg", ")", "-print"];

// A logo before an icon, and one near the top of the folder before a deeper one.
async function logosIn(folder) {
  const isLogo = (path) => /logo/i.test(nameOf(path));
  const found = await withoutPrivateFiles(null, folder, await find(null, folder, "-maxdepth", "4", ...LOGO_TESTS));
  return found.sort((a, b) => isLogo(b) - isLogo(a) || depthIn(folder, a) - depthIn(folder, b) || a.localeCompare(b)).slice(0, MOST_LOGOS);
}

// The README's start and the logos of a folder that is the project's own. A folder that only holds other projects says
// nothing about this one, and neither does a home folder.
async function readFolder(machine, typed) {
  const nothing = { readme: "", logos: [] };
  const folder = withoutEndSlash(typed ?? "");
  if (!folder.startsWith("/") || folder === "/" || folder === withoutEndSlash(await homeOn(machine))) return nothing;
  const [repos, files] = await Promise.all([
    find(machine, folder, "-maxdepth", "2", "-name", ".git", "-prune"),
    find(machine, folder, "-maxdepth", "1", "-type", "f"),
  ]);
  const readme = files.find((path) => README.test(nameOf(path)));
  const isRepo = repos.some((path) => depthIn(folder, path) === 1);
  const holdsRepos = repos.some((path) => depthIn(folder, path) === 2);
  const looksLikeOne = Boolean(readme) || files.some((path) => MANIFESTS.has(nameOf(path)));
  const isOwn = isRepo || (looksLikeOne && !holdsRepos);
  if (!isOwn) return nothing;
  const start = readme ? await exec("head", ["-c", String(README_BYTES), readme], { on: machine, timeout: READ_MS }) : null;
  return { readme: (start?.stdout ?? "").replaceAll("\0", ""), logos: machine ? [] : await logosIn(folder) };
}

// `openedIn`: the folder that the app gave the Space.
export const isPrivateProject = ({ folder, machine, openedIn }) => isPrivate(machine, [folder, openedIn]);

// `{ subject, logo }`, or null when nothing is known about the project or its folder is private.
export async function describeProject(project, programs) {
  if (await isPrivateProject(project)) return null;
  const { name, folder, machine } = project;
  const { readme, logos } = await readFolder(machine, folder);
  if (!name && !readme.trim() && !logos.length) return null;
  const args = [`${appHome()}/mods/coordinator-agents/describe_icon.py`, `--with=${programs.join(",")}`, `--name=${name}`, `--readme=${readme}`, ...logos.map((logo) => `--logo=${logo}`)];
  const { code, stdout, stderr } = await exec("python3", args, { timeout: DESCRIBE_MS });
  if (code !== 0) throw new Error(stderr.trim() || "The script gave no reason.");
  return JSON.parse(stdout);
}
