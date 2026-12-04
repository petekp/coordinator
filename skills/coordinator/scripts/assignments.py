"""
Durable assignment records for live delegates and coordinator bindings under <state_dir>.

The coordinator scripts treat <state_dir>/delegates/<session>.json as the
single source of truth for delegate identity, ownership, task, brief, model,
effort, and runtime handle. Terminal runtimes (such as Herdr labels) receive
one-way projections of this metadata.
"""

from __future__ import annotations

import datetime as dt
import json
import os
import tempfile
from pathlib import Path

from config import CONFIG

REQUIRED_DELEGATE_FIELDS = ("name", "domain", "session", "cwd", "runtime")


def _resolved_state_dir(state_dir: Path | str | None = None) -> Path:
    if state_dir is not None:
        return Path(state_dir).expanduser()
    return Path(CONFIG["state_dir"]).expanduser()


def delegates_dir(state_dir: Path | str | None = None) -> Path:
    return _resolved_state_dir(state_dir) / "delegates"


def coordinators_dir(state_dir: Path | str | None = None) -> Path:
    return _resolved_state_dir(state_dir) / "coordinators"


def assignment_path(session_id: str, state_dir: Path | str | None = None) -> Path:
    return delegates_dir(state_dir) / f"{session_id}.json"


def coordinator_path(domain: str, state_dir: Path | str | None = None) -> Path:
    return coordinators_dir(state_dir) / f"{domain}.json"


def _write_json_atomic(path: Path, payload: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.", suffix=".tmp")
    tmp_path = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, path)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink()
        raise
    return path


def _now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def _is_valid_delegate_record(record: object) -> bool:
    if not isinstance(record, dict):
        return False
    return all(isinstance(record.get(key), str) and record[key].strip() for key in REQUIRED_DELEGATE_FIELDS)


def save_assignment(record: dict, state_dir: Path | str | None = None) -> Path:
    """Validate and atomically persist a live delegate assignment record."""
    if not _is_valid_delegate_record(record):
        missing = [key for key in REQUIRED_DELEGATE_FIELDS if not isinstance(record.get(key), str) or not record[key].strip()]
        raise ValueError(f"delegate assignment missing required fields: {', '.join(missing)}")
    path = assignment_path(record["session"], state_dir)
    created_at = record.get("created_at")
    if not created_at and path.is_file():
        try:
            existing = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(existing, dict) and isinstance(existing.get("created_at"), str):
                created_at = existing["created_at"]
        except (OSError, json.JSONDecodeError):
            pass
    now = _now_iso()
    payload = {
        "version": 1,
        "name": record["name"],
        "domain": record["domain"],
        "session": record["session"],
        "cwd": record["cwd"],
        "runtime": record["runtime"],
        "program": record.get("program") or "claude",
        "task": record.get("task"),
        "brief": record.get("brief"),
        "model": record.get("model"),
        "effort": record.get("effort"),
        "tab_label": record.get("tab_label"),
        "handle": dict(record["handle"]) if isinstance(record.get("handle"), dict) else {},
        "created_at": created_at or now,
        "updated_at": now,
    }
    return _write_json_atomic(path, payload)


def load_assignments(domain: str | None = None, state_dir: Path | str | None = None, strict: bool = False) -> list[dict]:
    """Load valid delegate assignment records. When strict is True, raise on unreadable directories or invalid files."""
    folder = delegates_dir(state_dir)
    try:
        entries = sorted(Path(entry.path) for entry in os.scandir(folder) if entry.name.endswith(".json"))
    except FileNotFoundError:
        return []
    except OSError as error:
        if strict:
            raise ValueError(f"cannot read delegate assignments directory {folder}: {error}") from error
        return []
    records = []
    for path in entries:
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as error:
            if strict:
                raise ValueError(f"invalid delegate assignment {path}: {error}") from error
            continue
        if not _is_valid_delegate_record(record):
            if strict:
                raise ValueError(f"incomplete delegate assignment {path}")
            continue
        if domain is None or record["domain"] == domain:
            records.append(record)
    return records


def find_assignment(
    *,
    session: str | None = None,
    name: str | None = None,
    address: str | None = None,
    state_dir: Path | str | None = None,
) -> dict | None:
    """Find a live assignment. When `session` is given, require an exact session match."""
    records = load_assignments(state_dir=state_dir)
    if session:
        return next((r for r in records if r["session"] == session), None)
    if name:
        match = next((r for r in records if r["name"] == name), None)
        if match is not None:
            return match
    if address:
        match = next((r for r in records if (r.get("handle") or {}).get("address") == address), None)
        if match is not None:
            return match
    return None


def remove_assignment(session_id: str, state_dir: Path | str | None = None) -> bool:
    """Remove a delegate assignment record if present. True when unlinked."""
    if not session_id:
        return False
    path = assignment_path(session_id, state_dir)
    try:
        path.unlink()
        return True
    except FileNotFoundError:
        return False


def save_coordinator(domain: str, record: dict, state_dir: Path | str | None = None) -> Path:
    """Persist a coordinator binding record keyed by domain."""
    if not domain or not isinstance(record, dict):
        raise ValueError("coordinator record requires a domain name and dictionary payload")
    payload = {"version": 1, "domain": domain, **record, "updated_at": _now_iso()}
    return _write_json_atomic(coordinator_path(domain, state_dir), payload)


def load_coordinators(state_dir: Path | str | None = None) -> dict[str, dict]:
    """Load persisted coordinator bindings keyed by domain."""
    folder = coordinators_dir(state_dir)
    if not folder.is_dir():
        return {}
    loaded = {}
    for path in sorted(folder.glob("*.json")):
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if isinstance(record, dict) and isinstance(record.get("domain"), str) and record["domain"]:
            loaded[record["domain"]] = record
    return loaded


def overlay_assignments(agents: list[dict], state_dir: Path | str | None = None) -> list[dict]:
    """Overlay durable assignment records (<state_dir>/delegates) onto live agents by positive session identity."""
    records = load_assignments(state_dir=state_dir)
    if not records:
        return agents
    by_session = {r["session"]: r for r in records if r.get("session")}
    out = []
    for agent in agents:
        if agent.get("role") == "coordinator":
            out.append(agent)
            continue
        session = agent.get("session") or ""
        record = by_session.get(session) if session else None
        if record is None:
            out.append(agent)
            continue
        merged = dict(agent)
        merged["domain"] = record["domain"]
        merged["name"] = merged.get("name") or record["name"]
        merged["session"] = record["session"]
        merged["runtime"] = record["runtime"]
        merged["by_record"] = True
        for field in ("task", "brief", "model", "effort"):
            if record.get(field):
                merged[field] = record[field]
        if record.get("tab_label") and not merged.get("tab_label"):
            merged["tab_label"] = record["tab_label"]
        out.append(merged)
    return out
