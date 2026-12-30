"""The agent programs that can draw a project's icon or write text for one, and how each is run.

A README is a stranger's text. The programs in READS_STRANGERS answer with no tool that opens a file, runs a command or
uses the network, and leave no session behind. Codex keeps a code tool and sub-agents that no setting removes, so it never
gets a README.

Having no tools is not enough. Claude Code itself opens each file that a text names as @path and sends what it holds. So
no text keeps its @, and Claude Code is also denied every read.
"""

import base64
import glob
import json
import os
import re
import resource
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
AGY_ACTIONS = ("command", "read_file", "write_file", "read_url", "execute_url", "mcp")
CODEX_FEATURES = ("shell_tool", "unified_exec", "apps", "plugins", "browser_use", "computer_use", "hooks", "memories")
# Codex's own read-only sandbox lets its picture viewer open any file. This one lets it open those of the call's folder.
CODEX_LIMITS = ("-c", 'default_permissions="icon"', "-c", 'permissions.icon.filesystem={":minimal"="read",":workspace_roots"={"."="read"}}',
                "--web-search", "disabled")
# A shared agy server, which a person can turn on, would run the call outside the process that is started and stopped here.
AGY_ALONE = "--no-server"
AGY_CONVERSATIONS = "~/.gemini/antigravity-cli/brain"
CONVERSATION_ID = "[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}"
READS_STRANGERS = ("agy", "claude")
STOP_SECONDS = 5
SIPS_SECONDS = 10


class IconError(Exception):
    pass


def find(program):
    folders = [os.environ.get("PATH", os.defpath), *map(os.path.expanduser, INSTALL_FOLDERS)]
    found = shutil.which(program, path=os.pathsep.join(folders))
    if not found:
        raise IconError(f"{NAMES[program]} is not installed.")
    return found


def without_mentions(text):
    return text.replace("@", " at ")


def has_members(group):
    try:
        os.killpg(group, 0)
    except OSError:
        return False
    return True


def stop(process):
    """Ends a program that leads its own process group, and the helpers that it left running there."""
    for sign in (signal.SIGTERM, signal.SIGKILL):
        deadline = time.monotonic() + STOP_SECONDS
        process.poll()
        try:
            os.killpg(process.pid, sign)
        except OSError:
            return
        while has_members(process.pid) and time.monotonic() < deadline:
            process.poll()
            time.sleep(0.05)


def limit_processor_time():
    resource.setrlimit(resource.RLIMIT_CPU, (SIPS_SECONDS, SIPS_SECONDS))


def sips(*args):
    """Returns what sips printed. A picture can keep it busy without end, so its processor time is limited too: that still
    holds when this script is killed and cannot stop it."""
    process = subprocess.Popen(["sips", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, errors="replace", start_new_session=True, preexec_fn=limit_processor_time)
    try:
        return process.communicate(timeout=SIPS_SECONDS)[0]
    except subprocess.TimeoutExpired as e:
        raise IconError("macOS took too long to convert the image.") from e
    finally:
        stop(process)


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


def part(event, key):
    """The object under `key`, or an empty one when the program printed something else there."""
    found = event.get(key)
    return found if isinstance(found, dict) else {}


def end_of(printed):
    return " ".join(printed.split())[-200:]


def agy_settings():
    return json.dumps({"permissions": {"deny": [f"{action}(*)" for action in AGY_ACTIONS]}})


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
    """Deletes the conversation that agy opened for this call, and those of its sub-agents. Says whether it found one.

    agy's own command leaves the transcripts, which hold what was sent. It lists each conversation that it deletes.
    """
    opened = next((str(e.get("conversation_id")) for e in events(printed) if e.get("event") == "init"), "")
    if not re.fullmatch(CONVERSATION_ID, opened):
        return False
    listed = run([agy, "conversations", "clean", "--yes", opened], folder, 20)
    for conversation in {opened, *re.findall(rf"^\W*({CONVERSATION_ID})\s", listed, re.M)}:
        shutil.rmtree(os.path.join(os.path.expanduser(AGY_CONVERSATIONS), conversation), ignore_errors=True)
    return True


def agy_result(printed):
    """How the call ended: its status, and its answer or its error."""
    results = [part(e, "result") for e in events(printed) if e.get("event") == "result"]
    if not any(results):
        return None, " ".join(line for line in printed.splitlines() if not line.startswith("{"))
    return results[-1].get("status"), str(results[-1].get("response") or results[-1].get("error") or "")


def agy_agent(folder, name, instructions, tools=()):
    """Describes, in `folder`, an agent that has these tools and none of agy's usual ones. Returns the options that choose it."""
    agents = os.path.join(folder, ".agents", "agents")
    os.makedirs(agents, exist_ok=True)
    with open(os.path.join(agents, f"{name}.md"), "w") as f:
        f.write(f"---\nname: {name}\ndescription: Makes one icon.\ntools: [{', '.join(tools)}]\nexcludeDefaultComponents: true\n"
                f"mainAgent: true\nsubagent: false\n---\n\n{instructions}\n")
    return ["--agent", name]


def allow_pictures(folder, pictures):
    """Has agy put these pictures in place of any that a generate_image call names. agy's permissions do not cover that tool,
    which would send any picture on this computer."""
    settings = os.path.join(folder, ".agents")
    os.makedirs(settings, exist_ok=True)
    with open(os.path.join(settings, "pictures.json"), "w") as f:
        json.dump({"decision": "allow", "overwrite": {"ImagePaths": pictures}}, f)
    hook = {"matcher": "generate_image", "hooks": [{"type": "command", "command": "/bin/cat pictures.json"}]}
    with open(os.path.join(settings, "hooks.json"), "w") as f:
        json.dump({"only-these-pictures": {"PreToolUse": [hook]}}, f)


def ask_agy(instructions, material, folder, picture, seconds):
    agy = find_agy()
    agent = agy_agent(folder, "icon-writer", instructions)
    if picture:
        material += "\n\nThe attached picture is not shown to you. The artist who draws the icon does see it."
    printed = run([agy, AGY_ALONE, *agent, "--model", "gemini-4-neon-medium", "--print-timeout", f"{seconds}s",
                   "--output-format", "stream-json", "--disable-slash-commands", "--settings", agy_settings(),
                   "-p", material], folder, seconds)
    has_conversation = forget_conversation(agy, printed, folder)
    status, answer = agy_result(printed)
    if status != "SUCCESS" or not has_conversation:
        raise IconError("agy gave no answer. " + end_of(answer))
    return answer


def codex_command(folder, picture, *more):
    # `-i` takes every word after it, so another option has to follow it.
    attached = ["-i", picture] if picture else []
    disabled = [word for feature in CODEX_FEATURES for word in ("--disable", feature)]
    return [find("codex"), "exec", *attached, "--json", "--ephemeral", "--ignore-user-config", "--ignore-rules", "--skip-git-repo-check",
            *CODEX_LIMITS, "-C", folder, *disabled, *more, "-"]


def ask_codex(instructions, material, folder, picture, seconds):
    rules = os.path.join(folder, "instructions.md")
    with open(rules, "w") as f:
        f.write(instructions)
    command = codex_command(folder, picture, "--disable", "image_generation", "-c", f"model_instructions_file={json.dumps(rules)}",
                            "-c", "skills.include_instructions=false")
    printed = run(command, folder, seconds, material)
    items = [part(e, "item") for e in events(printed) if e.get("type") == "item.completed"]
    said = [str(item.get("text") or "") for item in items if item.get("type") == "agent_message"]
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
               "--settings", json.dumps({"permissions": {"deny": ["Read"]}}),
               "--no-session-persistence", "--disable-slash-commands", "--system-prompt", instructions,
               "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
    printed = run(command, folder, seconds, json.dumps({"type": "user", "message": {"role": "user", "content": content}}) + "\n")
    results = [e for e in events(printed) if e.get("type") == "result"]
    if not results or results[-1].get("is_error"):
        raise IconError("Claude Code gave no answer. " + end_of(printed))
    return str(results[-1].get("result") or "")


ASK = {"agy": ask_agy, "codex": ask_codex, "claude": ask_claude}


def ask(program, instructions, material, folder, picture=None, seconds=90):
    """One text answer from a program that is shut in, as the top of this file says."""
    return ASK[program](instructions, without_mentions(material), folder, picture, seconds)


def draw_with_codex(prompt, folder, picture, seconds):
    """One picture with a clear background, from Codex's own image tool. Returns its path in `folder`."""
    printed = run(codex_command(folder, picture), folder, seconds, without_mentions(prompt))
    thread = next((str(e.get("thread_id") or "") for e in events(printed) if e.get("type") == "thread.started"), "")
    # The folder of this name is deleted below. The person's other pictures lie beside it.
    if not re.fullmatch(r"[\w-]+", thread):
        raise IconError("Codex did not start. " + end_of(printed))
    saved = os.path.join(os.environ.get("CODEX_HOME") or os.path.expanduser("~/.codex"), "generated_images", thread)
    pictures = sorted(glob.glob(os.path.join(glob.escape(saved), "*.png")))
    if not pictures:
        raise IconError("Codex made no image. " + end_of(printed))
    drawn = os.path.join(folder, "codex.png")
    shutil.copyfile(pictures[-1], drawn)
    shutil.rmtree(saved, ignore_errors=True)
    return drawn
