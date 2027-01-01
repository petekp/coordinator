#!/usr/bin/env python3
"""
Inspect, validate, and safely update Coordinator's external configuration.

  config_ctl.py --detect
  config_ctl.py --check [--file PATH]
  config_ctl.py --show [--domain DOMAIN] [--json] [--file PATH]
  config_ctl.py --set KEY=VALUE [KEY=VALUE ...] [--dry-run] [--file PATH]
  config_ctl.py --unset KEY [KEY ...] [--dry-run] [--file PATH]

Uses the same schema loader and validator as the runtime scripts so edits
cannot leave an invalid config.json on disk.
"""

from __future__ import annotations

import argparse
import copy
import difflib
import json
import os
from pathlib import Path
import platform
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
from xml.parsers.expat import ExpatError

os.environ.setdefault("COORDINATOR_CONFIG_DEFER_LOAD", "1")
sys.path.insert(0, str(Path(__file__).resolve().parent))
import config  # noqa: E402
import inbox_state  # noqa: E402
from inbox_state import as_dict, as_list, read_json  # noqa: E402

TOOLS_TIMEOUT_SECONDS = 5


def _probe_tool(name: str, args: list[str] = ("--version",)) -> dict:
    path = shutil.which(name)
    if not path:
        return {"installed": False, "path": None, "version": None}
    version = None
    try:
        proc = subprocess.run([path, *args], capture_output=True, text=True, timeout=TOOLS_TIMEOUT_SECONDS)
        if proc.returncode == 0:
            first_line = (proc.stdout or proc.stderr).strip().splitlines()[:1]
            version = first_line[0].strip() if first_line else None
    except (OSError, subprocess.TimeoutExpired):
        pass
    return {"installed": True, "path": path, "version": version}


def _check_exit_zero(cmd: list[str]) -> bool:
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=TOOLS_TIMEOUT_SECONDS)
        return proc.returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _app_installed(cli_name: str, bundle_name: str) -> dict:
    cli_path = shutil.which(cli_name)
    candidates = [
        Path(f"/Applications/{bundle_name}.app"),
        Path.home() / "Applications" / f"{bundle_name}.app",
    ]
    bundle = next((str(p) for p in candidates if p.exists()), None)
    return {"installed": bool(cli_path or bundle), "cli": cli_path, "app": bundle}


def _runs_script(arguments: list, script: str, option: str) -> bool:
    if not arguments or not all(isinstance(arg, str) for arg in arguments):
        return False
    if Path(arguments[0]).name == "env":
        arguments = arguments[1:]
    if arguments and re.fullmatch(r"python(?:\d+(?:\.\d+)*)?", Path(arguments[0]).name):
        arguments = arguments[1:]
        while arguments and arguments[0] in ("-B", "-u", "-I", "-E", "-s", "-S", "-O"):
            arguments = arguments[1:]
    return len(arguments) >= 2 and Path(arguments[0]).name == script and option in arguments[1:]


def _compact_hook_installed() -> bool:
    settings = as_dict(read_json(Path.home() / ".claude" / "settings.json"))
    if settings.get("disableAllHooks"):
        return False
    entries = as_dict(settings.get("hooks")).get("SessionStart")
    for entry in map(as_dict, as_list(entries)):
        matcher = entry.get("matcher") or ""
        try:
            if matcher != "*" and not re.search(matcher, "compact"):
                continue
        except (TypeError, re.error):
            continue
        for hook in map(as_dict, as_list(entry.get("hooks"))):
            command = hook.get("command")
            if not isinstance(command, str) or hook.get("type", "command") != "command":
                continue
            try:
                arguments = shlex.split(command, comments=True)
            except ValueError:
                continue
            if _runs_script(arguments, "fleet_status.py", "--after-compaction"):
                return True
    return False


def _watcher_check_scheduled() -> bool:
    if platform.system() != "Darwin":
        return False
    for path in (Path.home() / "Library" / "LaunchAgents").glob("*.plist"):
        try:
            with path.open("rb") as source:
                job = as_dict(plistlib.load(source))
        except (OSError, ValueError, ExpatError, plistlib.InvalidFileException):
            continue
        interval = job.get("StartInterval")
        recurring = (type(interval) is int and interval > 0) or job.get("StartCalendarInterval")
        if job.get("Disabled") or not recurring:
            continue
        arguments = as_list(job.get("ProgramArguments"))
        if _runs_script(arguments, "watcher_check.py", "--send"):
            return True
    return False


def detect_environment(config_path: Path) -> dict:
    git_info = _probe_tool("git")
    claude_info = _probe_tool("claude")
    hc_info = _probe_tool("hc")
    tmux_info = _probe_tool("tmux", ("-V",))
    gh_info = _probe_tool("gh")
    herdr_app = _app_installed("herdr-app", "Herdr")
    vignette = _app_installed("vignette", "Vignette")

    claude_agents_supported = bool(claude_info["installed"] and _check_exit_zero([claude_info["path"], "agents", "--help"]))
    gh_authenticated = bool(gh_info["installed"] and _check_exit_zero([gh_info["path"], "auth", "status"]))

    cfg_valid = True
    cfg_error = None
    eff = copy.deepcopy(config.DEFAULTS)
    try:
        loaded = config.load_config(config_path)
        eff = config.effective_config(base=loaded, config_path=config_path)
    except ValueError as error:
        cfg_valid = False
        cfg_error = str(error)

    instr_path = config.instructions_path(config_path=config_path, cfg=eff)

    return {
        "os": {"system": platform.system(), "machine": platform.machine()},
        "python_version": platform.python_version(),
        "tools": {
            "git": git_info,
            "claude": {**claude_info, "agents_supported": claude_agents_supported},
            "hc": hc_info,
            "herdr_app": herdr_app,
            "tmux": tmux_info,
            "vignette": vignette,
            "gh": {**gh_info, "authenticated": gh_authenticated},
        },
        "in_herdr_session": bool(os.environ.get("HC_TERMINAL_ID")),
        "inbox_installed": inbox_state.is_installed(),
        "config_file": {
            "path": str(config_path),
            "exists": config_path.is_file(),
            "valid": cfg_valid,
            "error": cfg_error,
        },
        "instructions_file": {
            "path": str(instr_path),
            "exists": instr_path.is_file(),
        },
        "compact_hook_installed": _compact_hook_installed(),
        "watcher_check_scheduled": _watcher_check_scheduled(),
    }


def _parse_value(raw_text: str):
    if raw_text == "":
        return ""
    try:
        return json.loads(raw_text)
    except json.JSONDecodeError:
        return raw_text


def _read_raw_overrides(path: Path) -> tuple[dict, str]:
    if not path.is_file():
        return {}, ""
    old_text = path.read_text(encoding="utf-8")
    data = json.loads(old_text)
    if not isinstance(data, dict):
        raise ValueError(f"{path} holds no JSON object")
    return data, old_text


def _set_dotted(target: dict, dotted_key: str, value) -> None:
    parts = dotted_key.split(".")
    if any(not p for p in parts):
        raise ValueError(f"invalid key path: {dotted_key!r}")
    cursor = target
    for part in parts[:-1]:
        existing = cursor.get(part)
        if existing is None:
            cursor[part] = {}
        elif not isinstance(existing, dict):
            raise ValueError(f"cannot set {dotted_key}: {part!r} is not a JSON object")
        cursor = cursor[part]
    cursor[parts[-1]] = value


def _unset_dotted(target: dict, dotted_key: str) -> bool:
    parts = dotted_key.split(".")
    if any(not p for p in parts):
        raise ValueError(f"invalid key path: {dotted_key!r}")
    cursor = target
    parents: list[tuple[dict, str]] = []
    for part in parts[:-1]:
        existing = cursor.get(part)
        if not isinstance(existing, dict):
            return False
        parents.append((cursor, part))
        cursor = existing
    if parts[-1] not in cursor:
        return False
    del cursor[parts[-1]]
    for parent, key in reversed(parents):
        if isinstance(parent.get(key), dict) and not parent[key]:
            del parent[key]
    return True


def _diff_text(path: Path, old_text: str, new_raw: dict) -> str:
    new_text = json.dumps(new_raw, indent=2) + "\n"
    diff = difflib.unified_diff(
        old_text.splitlines(keepends=True),
        new_text.splitlines(keepends=True),
        fromfile=f"{path} (before)",
        tofile=f"{path} (after)",
    )
    return "".join(diff)


def cmd_check(path: Path) -> int:
    try:
        config.load_config(path)
    except ValueError as error:
        print(f"INVALID {path}: {error}", file=sys.stderr)
        return 2
    status = "present" if path.is_file() else "not created (using defaults)"
    print(f"VALID {path} ({status})")
    raw, _ = _read_raw_overrides(path)
    layers = [("", raw), *((f"{group}.{name}.", layer) for group in ("profiles", "domains")
                           for name, layer in (raw.get(group) or {}).items())]
    ignored = [f"{prefix}inbox_store" for prefix, layer in layers if "inbox_store" in layer]
    if ignored:
        print(f"IGNORED {' and '.join(ignored)}: Inbox's summaries have one folder, so no setting names it. "
              f"Remove with --unset {' '.join(ignored)}")
    return 0


def cmd_show(path: Path, domain: str | None, as_json: bool) -> int:
    try:
        loaded = config.load_config(path)
        raw, _ = _read_raw_overrides(path)
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"config_ctl: {error}", file=sys.stderr)
        return 2
    eff = config.effective_config(domain=domain, base=loaded, config_path=path)
    instr_path, instr_text = config.load_instructions(domain=domain, config_path=path, cfg=eff)
    if as_json:
        print(json.dumps({
            "config_file": str(path),
            "domain": domain,
            "overrides": raw,
            "effective": eff,
            "instructions_file": str(instr_path) if instr_path else None,
        }, indent=2))
        return 0
    scope = f"domain={domain}" if domain else "global"
    print(f"Config: {path} ({scope})")
    print(f"Overrides: {', '.join(sorted(raw)) if raw else 'none (all defaults)'}")
    for key in sorted(eff):
        marker = "*" if eff[key] != config.DEFAULTS.get(key) else " "
        print(f" {marker} {key}: {json.dumps(eff[key])}")
    if instr_path:
        print(f"Instructions: {instr_path} ({len(instr_text)} chars)")
    else:
        default_instr = config.instructions_path(domain=domain, config_path=path, cfg=eff)
        print(f"Instructions: none ({default_instr})")
    return 0


def cmd_mutate(path: Path, *, sets: list[str], unsets: list[str], dry_run: bool) -> int:
    try:
        raw, old_text = _read_raw_overrides(path)
        updated = copy.deepcopy(raw)
        for assignment in sets:
            if "=" not in assignment:
                raise ValueError(f"expected KEY=VALUE, got {assignment!r}")
            key, val_text = assignment.split("=", 1)
            key = key.strip()
            parts = key.split(".")
            sets_deprecated_key = (len(parts) == 1 and key in config.DEPRECATED_KEYS) or (
                len(parts) == 3 and parts[0] in ("profiles", "domains") and parts[2] in config.DEPRECATED_OVERRIDE_KEYS
            )
            if sets_deprecated_key:
                raise ValueError(f"{key} is deprecated and ignored; remove it with --unset")
            _set_dotted(updated, key, _parse_value(val_text))
        for key in unsets:
            _unset_dotted(updated, key.strip())
        config.validate_config_dict(updated, str(path))
    except (OSError, ValueError, json.JSONDecodeError) as error:
        print(f"config_ctl: {error}", file=sys.stderr)
        return 2

    diff = _diff_text(path, old_text, updated)
    if dry_run:
        print(diff or "No changes.")
        return 0
    config.save_config(updated, path)
    print(diff or f"Updated {path} (no diff).")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--detect", action="store_true", help="probe machine capabilities and config status as JSON")
    mode.add_argument("--check", action="store_true", help="validate config.json using Coordinator's schema")
    mode.add_argument("--show", action="store_true", help="print effective configuration")
    mode.add_argument("--set", dest="sets", nargs="+", metavar="KEY=VALUE", help="set one or more keys")
    mode.add_argument("--unset", dest="unsets", nargs="+", metavar="KEY", help="unset one or more keys back to default")
    parser.add_argument("--file", metavar="PATH", help="target config.json instead of COORDINATOR_CONFIG/default")
    parser.add_argument("--domain", help="show effective config merged with this domain's overrides")
    parser.add_argument("--json", action="store_true", help="machine-readable output for --show")
    parser.add_argument("--dry-run", action="store_true", help="validate and print diff without writing")
    args = parser.parse_args()

    path = Path(args.file).expanduser() if args.file else config.CONFIG_FILE
    if args.detect:
        print(json.dumps(detect_environment(path), indent=2))
        return 0
    if args.check:
        return cmd_check(path)
    if args.show:
        return cmd_show(path, args.domain, args.json)
    if args.sets:
        return cmd_mutate(path, sets=args.sets, unsets=[], dry_run=args.dry_run)
    return cmd_mutate(path, sets=[], unsets=args.unsets, dry_run=args.dry_run)


if __name__ == "__main__":
    sys.exit(main())
