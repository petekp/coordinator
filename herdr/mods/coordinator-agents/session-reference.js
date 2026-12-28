// One line that tells an agent which session a person means, and how to message it and read its screen.
// It starts with the session's name, so it can finish a sentence such as "coordinate with". An agent can't tell by
// itself whether it runs in Herdr, so the line names the variable that Herdr sets for its sessions. Elsewhere `hc` can't
// say who sent a message or bring one back.

const shortened = (folder, home) => (folder === home ? "~" : folder.startsWith(`${home}/`) ? `~${folder.slice(home.length)}` : folder);

export function sessionReference({ session, terminal, project, folder, home }) {
  const isRemote = terminal.includes("/");
  const place = isRemote ? `on ${terminal.split("/")[0]}` : "on this computer";
  const facts = [
    `terminal ${terminal}`,
    ...(project === session ? [] : [`project ${project}`]),
    ...(folder ? [`folder ${isRemote ? folder : shortened(folder, home)}`] : []),
  ];
  return `"${session}" (a Herdr session ${place}: ${facts.join(", ")}). `
    + `Message it with \`hc send ${terminal} '<message>'\`, and read its screen with \`hc read ${terminal}\`. `
    + "If HC_TERMINAL_ID is set in your shell, ask it to answer with `hc send` to that address. "
    + "If not, say who you are, add `--wait`, then read its screen for the answer.";
}
