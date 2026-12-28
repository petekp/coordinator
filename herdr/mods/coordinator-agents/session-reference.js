// One line that tells an agent which session a person means, and how to message it and read its screen.
// It starts with the session's name, so it can finish a sentence such as "coordinate with". An agent can't tell by
// itself whether it runs in Herdr, so the line names the variable that Herdr sets for its sessions. Elsewhere `hc` can't
// say who sent a message or bring one back. That variable holds an address that only works on its own machine, so a
// session on another machine isn't told to answer it.

const inOneLine = (name) => name.replace(/["`]/g, "'").replace(/\s+/g, " ");
const shortened = (folder, home) => (folder === home ? "~" : folder.startsWith(`${home}/`) ? `~${folder.slice(home.length)}` : folder);

// `host`: the name of the computer whose `hc` knows this address, when known.
export function sessionReference({ session, terminal, project, folder, home, host }) {
  const isOnAnotherMachine = terminal.includes("/");
  const place = isOnAnotherMachine ? ` on ${terminal.split("/")[0]}` : "";
  const facts = [
    `terminal ${terminal}`,
    ...(project === session ? [] : [`project ${inOneLine(project)}`]),
    ...(folder ? [`folder ${isOnAnotherMachine ? folder : shortened(folder, home)}`] : []),
  ];
  const waitForAnswer = "say who you are in the message, add `--wait`, then read its screen for the answer.";
  const howToGetAnswer = isOnAnotherMachine
    ? `To get an answer, ${waitForAnswer}`
    : `If HC_TERMINAL_ID is set in your shell, ask it to answer with \`hc send\` to that address. If not, ${waitForAnswer}`;
  return `"${inOneLine(session)}" (a Herdr session${place}: ${facts.join(", ")}). `
    + `On ${host ? `the computer ${host}` : "this computer"}, message it with \`hc send ${terminal} '<message>'\`, `
    + `and read its screen with \`hc read ${terminal} --lines 100\`. ${howToGetAnswer}`;
}
