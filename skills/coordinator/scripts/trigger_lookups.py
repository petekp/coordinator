"""
Whether GitHub says a `wakes: closed` or `wakes: release` trigger has happened.

Each answer is kept in <state_dir>/trigger-cache, one file per number or repo,
so that watchers ask GitHub about it once between them. A lookup that fails is
not kept, and says nothing about whether the trigger happened.

A repo whose releases or tags fill more than one page is read at most once an
hour. When the time for a check runs out between two pages, the pages read so
far are kept and the next check goes on from there.
"""
from __future__ import annotations

import fcntl
import json
import time

import fleet
import triggers
from watch_cache import save_json_atomic
from watch_prs import run_json

CHECK_SECONDS = 300
CACHE_SECONDS = 270
LONG_LIST_CACHE_SECONDS = 3600
PART_READ_KEPT_SECONDS = 7200
PART_READ_LEFT_OFF_SECONDS = 1800
NEVER_READ_TO_THE_END = "the list is too slow to read to the end in 2 hours"
CLOCK_SKEW_SECONDS = 60
PAGE_SIZE = 100
MOST_PAGES = 100
CLOSED_AS = (None, "issue closed", "pull request merged", "pull request closed without merging")


class OutOfTime(Exception):
    """The check's time ran out during a lookup. progressed is true when pages read by this call were kept."""

    def __init__(self, progressed: bool = False):
        super().__init__("out of time")
        self.progressed = progressed


def ask(path: str, deadline: float | None):
    """GitHub's answer for the path and why it gave none. deadline is a time.monotonic() value."""
    if deadline is None:
        return run_json("gh", "api", path)
    left = min(deadline - time.monotonic(), fleet.COMMAND_TIMEOUT_SECONDS)
    if left <= 0:
        raise OutOfTime()
    data, failure = run_json("gh", "api", path, timeout=left)
    if failure and time.monotonic() >= deadline:
        raise OutOfTime()
    return data, failure


def cache_path(name: str):
    return fleet.STATE_DIR / "trigger-cache" / f"{name}.json"


def saved_json(path) -> dict:
    """The file's object, or an empty one when it is missing or is not a JSON object."""
    try:
        saved = json.loads(path.read_text())
    except (OSError, ValueError, RecursionError):
        return {}
    return saved if isinstance(saved, dict) else {}


def written_at(saved: dict, key: str, now: float) -> float | None:
    """The time saved under key, or None when it is no time or lies in the future."""
    stamp = saved.get(key)
    if isinstance(stamp, bool) or not isinstance(stamp, (int, float)) or not stamp <= now + CLOCK_SKEW_SECONDS:
        return None
    return float(stamp)


def strings(value) -> bool:
    return isinstance(value, list) and all(isinstance(one, str) for one in value)


def every_page(path: str, name: str, deadline: float | None, keep):
    """keep(entry) for every entry of a paged REST list, the number of pages, and why GitHub did not give them
    all. keep returns None for an entry that is not what GitHub sends."""
    part = cache_path(f"{name}.part")
    saved = saved_json(part)
    started = written_at(saved, "started_at", time.time())
    last_added = written_at(saved, "saved_at", time.time())
    page, entries = saved.get("page"), saved.get("entries")
    readable = started is not None and isinstance(page, int) and page > 1 and isinstance(entries, list)
    expired = readable and time.time() - started >= PART_READ_KEPT_SECONDS
    if expired and last_added is not None and time.time() - last_added < PART_READ_LEFT_OFF_SECONDS:
        part.unlink(missing_ok=True)
        return None, 0, NEVER_READ_TO_THE_END
    if not readable or expired:
        started, page, entries = time.time(), 1, []
    progressed = False
    while page <= MOST_PAGES:
        try:
            data, failure = ask(f"{path}?per_page={PAGE_SIZE}&page={page}", deadline)
        except OutOfTime:
            raise OutOfTime(progressed) from None
        if failure or not isinstance(data, list):
            return None, 0, failure or "GitHub's answer held no list"
        kept = [keep(entry) for entry in data]
        if any(one is None for one in kept):
            return None, 0, "GitHub's answer held an entry that is not one of this list"
        entries += kept
        if len(data) < PAGE_SIZE:
            part.unlink(missing_ok=True)
            return entries, page, None
        page += 1
        try:
            part.parent.mkdir(parents=True, exist_ok=True)
            save_json_atomic(part, {"started_at": started, "saved_at": time.time(), "page": page,
                                    "entries": entries})
            progressed = True
        except OSError:
            pass
    part.unlink(missing_ok=True)
    return None, 0, f"{path} has more than {MOST_PAGES} pages"


def release_entry(release):
    """The release's tag, or "" for a draft or pre-release."""
    if not isinstance(release, dict):
        return None
    tag = release.get("tag_name")
    if release.get("draft") or release.get("prerelease"):
        return ""
    return tag if isinstance(tag, str) else None


def tag_entry(tag):
    name = tag.get("name") if isinstance(tag, dict) else None
    return name if isinstance(name, str) else None


def fetch_closed(slug: str, number: int, deadline: float | None):
    data, failure = ask(f"repos/{slug}/issues/{number}", deadline)
    state = data.get("state") if isinstance(data, dict) else None
    if failure or state not in ("open", "closed"):
        return None, failure or "GitHub's answer held no state"
    pull_request = data.get("pull_request")
    if pull_request is not None and not isinstance(pull_request, dict):
        return None, "GitHub's answer held a pull request that cannot be read"
    if state == "open":
        happened = None
    elif pull_request is None:
        happened = "issue closed"
    elif pull_request.get("merged_at"):
        happened = "pull request merged"
    else:
        happened = "pull request closed without merging"
    return {"happened": happened}, None


def fetch_versions(slug: str, name: str, deadline: float | None):
    """The tags of the repo's published releases, or of its version tags when it has no releases at all."""
    releases, pages, failure = every_page(f"repos/{slug}/releases", name, deadline, release_entry)
    if releases is None:
        return None, failure
    if releases:
        return {"source": "release", "tags": [tag for tag in releases if tag], "pages": pages}, None
    tags, pages, failure = every_page(f"repos/{slug}/tags", f"{name}__tags", deadline, tag_entry)
    if tags is None:
        return None, failure
    return {"source": "tag", "tags": tags, "pages": pages}, None


def is_closed_answer(answer) -> bool:
    return isinstance(answer, dict) and "happened" in answer and answer["happened"] in CLOSED_AS


def is_versions_answer(answer) -> bool:
    return (isinstance(answer, dict) and answer.get("source") in ("release", "tag") and strings(answer.get("tags"))
            and isinstance(answer.get("pages"), int))


def shared(name: str, fetch, is_answer):
    """The answer another watcher got lately, or else fetch()'s, and why that failed."""
    path = cache_path(name)
    asked_at = time.time()

    def cached():
        saved = saved_json(path)
        fetched_at, answer = written_at(saved, "fetched_at", time.time()), saved.get("answer")
        return (fetched_at, answer) if fetched_at is not None and is_answer(answer) else (None, None)

    fetched_at, answer = cached()
    if answer is not None:
        keep_for = LONG_LIST_CACHE_SECONDS if answer.get("pages", 1) > 1 else CACHE_SECONDS
        if asked_at - fetched_at < keep_for:
            return answer, None
    answer, failure = fetch()
    if answer is None:
        return None, failure
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(f"{path}.lock", "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            newer_at, newer = cached()
            if newer is not None and newer_at > asked_at:
                return newer, None
            save_json_atomic(path, {"fetched_at": asked_at, "answer": answer})
    except OSError:
        pass
    return answer, None


def answered(trigger: triggers.Trigger, deadline: float | None):
    slug = trigger.repo
    name = slug.replace("/", "__")
    if trigger.kind == "closed":
        answer, failure = shared(f"closed__{name}__{trigger.number}",
                                 lambda: fetch_closed(slug, trigger.number, deadline), is_closed_answer)
        return (answer["happened"], None) if answer else (None, failure)
    answer, failure = shared(f"release__{name}", lambda: fetch_versions(slug, f"release__{name}", deadline),
                             is_versions_answer)
    if not answer:
        return None, failure
    wanted = triggers.version_of(trigger.version)
    found = [(version, tag) for tag in answer["tags"]
             for version in [triggers.version_of(tag)] if version and triggers.at_least(version, wanted)]
    return (f"{answer['source']} {max(found)[1]} is out" if found else None), None


def look_up(trigger: triggers.Trigger, deadline: float | None = None):
    """What happened, or None when nothing has, and why the lookup failed, or None. Raises OutOfTime when
    deadline passes first."""
    try:
        return answered(trigger, deadline)
    except OutOfTime:
        raise
    except Exception as error:
        return None, f"{type(error).__name__}: {error}"[:200]
