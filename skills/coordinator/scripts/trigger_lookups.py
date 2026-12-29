"""
Whether GitHub says a `wakes: closed` or `wakes: release` trigger has happened.

Each answer is kept in <state_dir>/trigger-cache, one file per number or repo,
so that watchers ask GitHub about it once between them. A lookup that fails is
not kept, and says nothing about whether the trigger happened.
"""
from __future__ import annotations

import fcntl
import time

import fleet
import triggers
from watch_cache import load_json, save_json_atomic
from watch_prs import run_json

CHECK_SECONDS = 300
CACHE_SECONDS = 270
PAGE_SIZE = 100
MOST_PAGES = 100


def every_page(path: str):
    """Every entry of a paged REST list, and why GitHub did not give them all. One of the two is None."""
    found = []
    for page in range(1, MOST_PAGES + 1):
        data, failure = run_json("gh", "api", f"{path}?per_page={PAGE_SIZE}&page={page}")
        if failure or not isinstance(data, list):
            return None, failure or "GitHub's answer held no list"
        found += data
        if len(data) < PAGE_SIZE:
            return found, None
    return None, f"{path} has more than {MOST_PAGES} pages"


def fetch_closed(slug: str, number: int):
    data, failure = run_json("gh", "api", f"repos/{slug}/issues/{number}")
    state = data.get("state") if isinstance(data, dict) else None
    if failure or state not in ("open", "closed"):
        return None, failure or "GitHub's answer held no state"
    pull_request = data.get("pull_request")
    if state == "open":
        happened = None
    elif pull_request is None:
        happened = "issue closed"
    elif pull_request.get("merged_at"):
        happened = "pull request merged"
    else:
        happened = "pull request closed without merging"
    return {"happened": happened}, None


def fetch_versions(slug: str):
    """The tags of the repo's published releases, or of its version tags when it has no releases at all."""
    releases, failure = every_page(f"repos/{slug}/releases")
    if releases is None:
        return None, failure
    if releases:
        published = [one for one in releases if not (one.get("draft") or one.get("prerelease"))]
        return {"source": "release", "tags": [one.get("tag_name") or "" for one in published]}, None
    tags, failure = every_page(f"repos/{slug}/tags")
    if tags is None:
        return None, failure
    return {"source": "tag", "tags": [one.get("name") or "" for one in tags]}, None


def shared(name: str, fetch):
    """The answer another watcher got within CACHE_SECONDS, or else fetch()'s, and why that failed."""
    path = fleet.STATE_DIR / "trigger-cache" / f"{name}.json"
    asked_at = time.time()
    saved = load_json(path)
    if isinstance(saved, dict) and 0 <= asked_at - saved.get("fetched_at", 0) < CACHE_SECONDS:
        return saved["answer"], None
    answer, failure = fetch()
    if answer is None:
        return None, failure
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(f"{path}.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            saved = load_json(path)
            if isinstance(saved, dict) and saved.get("fetched_at", 0) > asked_at:
                return saved["answer"], None
            save_json_atomic(path, {"fetched_at": asked_at, "answer": answer})
    except OSError:
        pass
    return answer, None


def look_up(trigger: triggers.Trigger):
    """What happened, or None when nothing has, and why the lookup failed, or None."""
    slug = trigger.repo
    name = slug.replace("/", "__")
    if trigger.kind == "closed":
        answer, failure = shared(f"closed__{name}__{trigger.number}", lambda: fetch_closed(slug, trigger.number))
        return (answer["happened"], None) if answer else (None, failure)
    answer, failure = shared(f"release__{name}", lambda: fetch_versions(slug))
    if not answer:
        return None, failure
    wanted = triggers.version_of(trigger.version)
    found = [(version, tag) for tag in answer["tags"]
             for version in [triggers.version_of(tag)] if version and triggers.at_least(version, wanted)]
    return (f"{answer['source']} {max(found)[1]} is out" if found else None), None
