"""Resume an ended delegate: `delegate_end.py --resume <name>`. See delegate_end.py for what it does."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import assignments  # noqa: E402
import config  # noqa: E402
import fleet  # noqa: E402
import live_without_status  # noqa: E402
from fleet import CheckError  # noqa: E402
from restore_transcript import ensure_transcript  # noqa: E402


class Refused(Exception):
    pass


def resume(herd: fleet.Fleet, domain: str, name: str) -> int:
    named = sorted((r for r in fleet.ended_records() if r["name"] == name), key=lambda r: r["ended_at"])
    if not named:
        known = ", ".join(r["name"] for r in fleet.ended_records(domain)) or "none"
        raise Refused(f"no ended delegate named {name}. Ended in {domain}: {known}")
    record = named[-1]
    path = fleet.ended_record_path(record["session"])
    if record["domain"] != domain:
        raise Refused(f"{name} is {record['domain']}'s delegate; only its own coordinator resumes it")
    runs_codex = record.get("program") == fleet.CODEX
    if runs_codex and not record.get("codex_session"):
        how = ("`codex resume` and pick its session from the list" if record.get("session_made_by_fleet")
               else f"`codex resume {record['session']}`")
        raise Refused(f"{name} ran Codex, which delegate_end.py does not resume. Run {how} in {record['cwd']}")
    effective = config.effective_config(domain)
    live = next((a for a in herd.agents if fleet.session_of(a) == record["session"]), None)
    if live is not None:
        existing = assignments.find_assignment(session=record["session"])
        existing_addr = (existing.get("handle") or {}).get("address") if existing else None
        if existing is None or existing_addr != live["address"]:
            fleet.check_runtime(live.get("runtime") or record.get("runtime"))
            coordinator = herd.coordinator_of(domain)
            handle = {
                "address": live["address"],
                "space": live.get("space") or (coordinator.get("space") if coordinator else None),
                "tab": live.get("tab"),
                "parent": live.get("parent") or (coordinator.get("address") if coordinator else None),
            }
            try:
                assignments.save_assignment({
                    "name": record["name"],
                    "domain": domain,
                    "session": record["session"],
                    "cwd": record["cwd"],
                    "runtime": "herdr",
                    "program": record.get("program") or fleet.CLAUDE,
                    "task": record.get("task") or name,
                    "brief": record.get("brief"),
                    "parked": record.get("parked"),
                    "model": record.get("model"),
                    "effort": record.get("effort"),
                    "tab_label": record.get("tab_label"),
                    "handle": handle,
                })
            except (OSError, ValueError) as error:
                raise CheckError(
                    f"{name} is running in terminal {live['address']}, but could not repair assignment record: {error}. "
                    f"Ended record stays at {path}"
                ) from error
            path.unlink()
            print(f"{name}'s session is already running in terminal {live['address']}; repaired assignment and removed the ended record")
            return 0
        path.unlink()
        print(f"{name}'s session is already running; the ended record was removed")
        return 0
    if not Path(record["cwd"]).is_dir():
        raise Refused(f"{name}'s folder is gone: {record['cwd']}. Its session is {record['session']}")
    if not runs_codex:
        ensure_transcript(record["session"], effective)
    cap = subprocess.run([sys.executable, str(Path(__file__).with_name("delegate_cap.py")), "--resuming", name],
                         capture_output=True, text=True)
    if cap.returncode != 0:
        print(cap.stdout + cap.stderr, end="")
        raise Refused("the cap check did not allow another working delegate")

    coordinator = herd.coordinator_of(domain)
    if not coordinator.get("space"):
        raise CheckError(f"terminal {coordinator['address']} has no herdr.space label, so the new tab has no space to open in")
    if fleet.find_agent(herd.agents, name):
        raise Refused(f"another live agent is already named {name}")
    task = record.get("task") or name
    tab_label = record.get("tab_label") or f"{domain} [{task}]"
    saved_model = record.get("model")
    saved_effort = record.get("effort")
    labels = {"fleet.domain": domain, "fleet.task": task, "fleet.parent": coordinator["address"]}
    if runs_codex:
        labels["fleet.agent"] = fleet.CODEX
        model_flags = ["-m", saved_model] if saved_model else []
        program = [fleet.CODEX, "--no-daemon", "resume", record["codex_session"], *model_flags]
        labels["fleet.session"] = record["session"]
        labels["codex.session"] = record["codex_session"]
    else:
        model_flags = ["--model", saved_model] if saved_model and not record.get("quiet_since") else []
        effort_flags = ["--effort", saved_effort] if saved_effort else []
        delegate_flags = [str(arg) for arg in effective["delegate_claude_args"]]
        program = [fleet.CLAUDE, *delegate_flags, "--name", tab_label,
                   "--resume", record["session"], *model_flags, *effort_flags]
    if saved_model:
        labels["fleet.model"] = saved_model
    if saved_effort:
        labels["fleet.effort"] = saved_effort
    if record.get("brief"):
        labels["fleet.brief"] = record["brief"]
    if record.get("parked"):
        labels["fleet.parked"] = "yes"
    started, handle = fleet.start_delegate(
        name, record["cwd"], tab_label, labels,
        config.with_delegate_env(program, env=effective["delegate_env"]), coordinator,
    )
    address = started["address"]
    if not (started["running"] or live_without_status.process_alive(address)):
        raise CheckError(f"no agent showed in terminal {address} within {fleet.SECONDS_TO_WAIT_FOR_AGENT} "
                         f"seconds, so the ended record stays. It shows:\n{fleet.terminal_text(address)}\n"
                         f"Remove a finished terminal with `hc rm {address}` before trying again")
    try:
        assignments.save_assignment({
            "name": name,
            "domain": domain,
            "session": record["session"],
            "cwd": record["cwd"],
            "runtime": "herdr",
            "program": record.get("program") or fleet.CLAUDE,
            "task": task,
            "brief": record.get("brief"),
                    "parked": record.get("parked"),
            "model": saved_model,
            "effort": saved_effort,
            "tab_label": tab_label,
            "handle": handle,
        })
    except (OSError, ValueError) as error:
        raise CheckError(
            f"resumed {name} in terminal {address} (session {record['session']}), "
            f"but could not save assignment record: {error}. Ended record stays at {path} so retrying --resume will repair it"
        ) from error
    path.unlink()
    if not started["running"]:
        print(live_without_status.note(address, fleet.CODEX if runs_codex else fleet.CLAUDE))
    print(f"resumed {name} as terminal {address}, tab \"{tab_label}\". Send it the work with:\n"
          f"  {fleet.SCRIPTS}/delegate_cap.py --to {name} --send \"<what arrived>\"")
    return 0
