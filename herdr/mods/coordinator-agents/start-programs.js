// The programs a person can start on a machine, and where a folder they typed is.

import { exec, home, knownAgents } from "herdr";

const HOME_CHECK_MS = 10000;
const byMachine = new Map();

// `machine`: null for this computer.
export async function programsOn(machine) {
  try {
    const all = await knownAgents(machine ? { on: machine } : {});
    const programs = all.filter((p) => p.installed).map(({ key, name, icon, tint, run }) => ({ key, name, icon, tint, run }));
    if (programs.length) byMachine.set(machine, programs);
  } catch {}
  return knownProgramsOn(machine);
}

export const knownProgramsOn = (machine) => byMachine.get(machine) ?? [];

export async function homeOn(machine) {
  if (!machine) return home();
  const { code, stdout } = await exec("printenv", ["HOME"], { on: machine, timeout: HOME_CHECK_MS });
  if (code !== 0 || !stdout.trim()) throw new Error(`Couldn't find the home folder on ${machine}.`);
  return stdout.trim();
}

export const withoutEndSlash = (path) => path.replace(/(?<=.)\/+$/, "");

// "~" and "~/Code" name folders in the machine's own home.
export async function folderOn(machine, typed) {
  const folder = typed.trim();
  if (folder !== "~" && !folder.startsWith("~/")) return folder;
  return (await homeOn(machine)) + folder.slice(1);
}
