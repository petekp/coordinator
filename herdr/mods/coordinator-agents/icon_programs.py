"""The agent programs that can draw a project's icon or write text for one, and how each is run.

A README is a stranger's text. The programs in READS_STRANGERS answer with no tool that opens a file, runs a command or
uses the network, and leave no session behind. Codex keeps a code tool and sub-agents that no setting removes, so it never
gets a README.
"""

import base64
import glob
import json
import os
import re
import shutil
import signal
import subprocess
import tempfile
import time

# An app opened from the Dock can lack these folders in its PATH. The programs' installers use them.
INSTALL_FOLDERS = ("~/.local/bin", "/opt/homebrew/bin", "/usr/local/bin")
NAMES = {"agy": "The Antigravity CLI (agy)", "codex": "Codex", "claude": "Claude Code"}
# With a key in its environment, a program bills that key instead of the account the person signed in to.
KEYS = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CODEX_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY")
AGY_ACTIONS = ("command", "write_file", "read_url", "execute_url", "mcp")
CODEX_FEATURES = ("shell_tool", "unified_exec", "apps", "plugins", "browser_use", "computer_use", "hooks", "memories")
AGY_CONVERSATIONS = "~/.gemini/antigravity-cli/brain"
CONVERSATION_ID = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
WRITER = "icon-writer"
READS_STRANGERS = ("agy", "claude")


class IconError(Exception):
    pass


def find(program):
    folders = [os.environ.get("PATH", os.defpath), *map(os.path.expanduser, INSTALL_FOLDERS)]
    found = shutil.which(program, path=os.pathsep.join(folders))
    if not found:
        raise IconError(f"{NAMES[program]} is not installed.")
    return found


def stop(process):
    for sign in (signal.SIGTERM, signal.SIGKILL):
        if process.poll() is not None:
            return
        try:
            os.killpg(process.pid, sign)
            process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            pass


def run(command, folder, seconds, typed="", is_done=lambda: False):
    """Runs a program until it ends, `is_done` or its time is up. Returns all it printed."""
    environment = {k: v for k, v in os.environ.items() if k not in KEYS and not k.startswith("CLAUDE_CODE_PLUGIN")}
    with tempfile.TemporaryFile("w+", dir=folder) as given, tempfile.TemporaryFile("w+", dir=folder, errors="replace") as printed:
        given.write(typed)
        given.seek(0)
        try:
            process = subprocess.Popen(command, cwd=folder, env=environment, stdin=given, stdout=printed, stderr=printed, start_new_session=True)
        except OSError as e:
            raise IconError(f"{command[0]} did not start. {e.strerror}.") from e
        deadline = time.monotonic() + seconds
        try:
            while time.monotonic() < deadline and process.poll() is None and not is_done():
                time.sleep(0.5)
        finally:
            stop(process)
        printed.seek(0)
        return printed.read()


def events(printed):
    """The JSON objects among the lines a program printed."""
    found = []
    for line in printed.splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict):
            found.append(event)
    return found


def end_of(printed):
    return " ".join(printed.split())[-200:]


def agy_settings(*more_denied):
    return json.dumps({"permissions": {"deny": [f"{action}(*)" for action in (*AGY_ACTIONS, *more_denied)]}})


def find_agy():
    """agy's path. Raises when nobody is signed in, before agy can ask for a sign-in."""
    agy = find("agy")
    try:
        is_signed_in = subprocess.run([agy, "login", "--status"], stdin=subprocess.DEVNULL, capture_output=True, timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        is_signed_in = False
    if not is_signed_in:
        raise IconError("agy is not signed in.")
    return agy


def forget_conversation(agy, printed, folder):
    """Deletes the conversation that agy opened for this call, and those of its sub-agents.

    agy's own command leaves the transcripts, which hold what was sent. It lists each conversation that it deletes.
    """
    opened = next((str(e.get("conversation_id")) for e in events(printed) if e.get("event") == "init"), "")
    if not re.fullmatch(CONVERSATION_ID, opened):
        return
    listed = run([agy, "conversations", "clean", "--yes", opened], folder, 20)
    for conversation in {opened, *re.findall(rf"^\W*({CONVERSATION_ID})\s", listed, re.M)}:
        shutil.rmtree(os.path.join(os.path.expanduser(AGY_CONVERSATIONS), conversation), ignore_errors=True)


def agy_result(printed):
    """How the call ended: its status, and its answer or its error."""
    results = [e.get("result") or {} for e in events(printed) if e.get("event") == "result"]
    if not results:
        return None, " ".join(line for line in printed.splitlines() if not line.startswith("{"))
    return results[-1].get("status"), results[-1].get("response") or results[-1].get("error") or ""


def ask_agy(instructions, material, folder, picture, seconds):
    agy = find_agy()
    agents = os.path.join(folder, ".agents", "agents")
    os.makedirs(agents, exist_ok=True)
    with open(os.path.join(agents, f"{WRITER}.md"), "w") as f:
        f.write(f"---\nname: {WRITER}\ndescription: Writes one text.\ntools: []\nexcludeDefaultComponents: true\n"
                f"mainAgent: true\nsubagent: false\n---\n\n{instructions}\n")
    if picture:
        material += "\n\nThe attached picture is not shown to you. The artist who draws the icon does see it."
    printed = run([agy, "--agent", WRITER, "--model", "gemini-4-neon-medium", "--print-timeout", f"{seconds}s",
                   "--output-format", "stream-json", "--disable-slash-commands", "--settings", agy_settings("read_file"),
                   "-p", material], folder, seconds)
    forget_conversation(agy, printed, folder)
    status, answer = agy_result(printed)
    if status != "SUCCESS":
        raise IconError("agy gave no answer. " + end_of(answer))
    return answer


def codex_command(folder, picture, *more):
    # `-i` takes every word after it, so another option has to follow it.
    attached = ["-i", picture] if picture else []
    disabled = [word for feature in CODEX_FEATURES for word in ("--disable", feature)]
    return [find("codex"), "exec", *attached, "--json", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check",
            "-s", "read-only", "-C", folder, *disabled, *more, "-"]


def ask_codex(instructions, material, folder, picture, seconds):
    rules = os.path.join(folder, "instructions.md")
    with open(rules, "w") as f:
        f.write(instructions)
    command = codex_command(folder, picture, "--disable", "image_generation", "-c", f"model_instructions_file={json.dumps(rules)}",
                            "-c", "skills.include_instructions=false")
    printed = run(command, folder, seconds, material)
    said = [e["item"].get("text", "") for e in events(printed)
            if e.get("type") == "item.completed" and e["item"].get("type") == "agent_message"]
    if not said:
        raise IconError("Codex gave no answer. " + end_of(printed))
    return said[-1]


def ask_claude(instructions, material, folder, picture, seconds):
    content = [{"type": "text", "text": material}]
    if picture:
        with open(picture, "rb") as f:
            data = base64.b64encode(f.read()).decode()
        content.insert(0, {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": data}})
    command = [find("claude"), "-p", "--model", "sonnet", "--tools", "", "--strict-mcp-config", "--setting-sources", "",
               "--no-session-persistence", "--disable-slash-commands", "--system-prompt", instructions,
               "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    printed = run(command, folder, seconds, json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n")
    results = [e for e in events(printed) if e.get("type") == "result"]
    if not results or results[-1].get("is_error"):
        raise IconError("Claude Code gave no answer. " + end_of(printed))
    return results[-1].get("result") or ""


ASK = {"agy": ask_agy, "codex": ask_codex, "claude": ask_claude}


def ask(program, instructions, material, folder, picture=None, seconds=90):
    """One text answer from a program that is shut in, as the top of this file says."""
    return ASK[program](instructions, material, folder, picture, seconds)


def draw_with_codex(prompt, folder, picture, seconds):
    """One picture with a clear background, from Codex's own image tool. Returns its path in `folder`."""
    printed = run(codex_command(folder, picture), folder, seconds, prompt)
    threads = [e["thread_id"] for e in events(printed) if e.get("type") == "thread.started"]
    if not threads:
        raise IconError("Codex did not start. " + end_of(printed))
    saved = os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "generated_images", threads[0])
    pictures = sorted(glob.glob(os.path.join(glob.escape(saved), "*.png")))
    if not pictures:
        raise IconError("Codex made no image. " + end_of(printed))
    drawn = os.path.join(folder, "codex.png")
    shutil.copyfile(pictures[-1], drawn)
    shutil.rmtree(saved, ignore_errors=True)
    return drawn
