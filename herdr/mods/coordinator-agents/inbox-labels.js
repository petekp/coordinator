// What the inbox plugin reports on a session's terminal: the Asks, Finds and PRs
// counts. The colors are the inbox's own, for dark and light appearances.
export const INBOX_COUNTS = [
  ["inbox.needs-you", "#ffc107", "#745417"],
  ["inbox.findings", "#cab0ff", "#7b00e8"],
  ["inbox.prs", "#8cc8c0", "#006363"],
];

// Why the inbox plugin says a session stopped, such as "! API error: resume".
export const STOP_LABEL = "inbox.stop";
export const STOP_ICON = "mods/coordinator-agents/circle-alert.svg";
