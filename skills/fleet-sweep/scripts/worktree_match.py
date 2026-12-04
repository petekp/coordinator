"""Match deleted process working directories to coordinator-managed worktrees."""

from __future__ import annotations

import os
import re

FORBIDDEN_ROOTS = {"/"}


def _path_variants(path: str) -> tuple[str, ...]:
    norm = os.path.normpath(os.path.expanduser(path))
    real = os.path.realpath(norm)
    return (norm,) if norm == real else (norm, real)


def _inside(path: str, folder: str, *, strict: bool = False) -> bool:
    for p in _path_variants(path):
        for f in _path_variants(folder):
            base = f.rstrip("/")
            if p == base:
                if not strict:
                    return True
            elif (p + "/").startswith(base + "/"):
                return True
    return False


def _template_regexes(repo: str, template: str) -> list[re.Pattern[str]]:
    if not template or "<name>" not in template:
        return []
    forbidden = {os.path.realpath(os.path.expanduser("~")), os.path.realpath(repo)}
    parent_raw = os.path.dirname(os.path.abspath(os.path.expanduser(repo)))
    parent_variants = list(dict.fromkeys(_path_variants(parent_raw)))
    for pv in parent_variants:
        forbidden.add(pv)
    forbidden |= FORBIDDEN_ROOTS

    repo_name = os.path.basename(os.path.abspath(repo))
    compiled: list[re.Pattern[str]] = []
    seen_patterns: set[str] = set()
    for parent in parent_variants:
        expanded = os.path.expanduser(
            template.replace("<parent>", parent).replace("<repo>", repo_name)
        )
        prefix, suffix = expanded.split("<name>", 1)
        prefix_clean = prefix.rstrip("/")
        prefix_resolved = os.path.realpath(prefix_clean) if prefix_clean else "/"
        has_suffix_structure = bool(suffix.strip("/"))
        if prefix_resolved in forbidden and not has_suffix_structure:
            continue
        for variant_prefix in _path_variants(prefix_clean or "/"):
            raw_joined = expanded.replace(prefix_clean, variant_prefix, 1) if prefix_clean else expanded
            parts = raw_joined.split("<name>")
            pattern = "^" + "[^/]+".join(re.escape(part) for part in parts) + "(?:/.*)?$"
            if pattern not in seen_patterns:
                seen_patterns.add(pattern)
                compiled.append(re.compile(pattern))
    return compiled


def is_deleted_coordinator_worktree(
    path: str,
    repos: list[str],
    template: str = "",
    known_paths: set[str] | list[str] = (),
) -> bool:
    """True when `path` clearly belonged to a coordinator worktree or repo .scratch."""
    if not path:
        return False
    for known in known_paths:
        if known and _inside(path, known, strict=False):
            return True
    for repo in repos:
        repo_abs = os.path.abspath(os.path.expanduser(repo))
        parent = os.path.dirname(repo_abs)
        if _inside(path, os.path.join(parent, "worktrees"), strict=True):
            return True
        if _inside(path, os.path.join(repo_abs, ".scratch"), strict=True):
            return True
        for pattern in _template_regexes(repo_abs, template):
            if any(pattern.match(variant) for variant in _path_variants(path)):
                return True
    return False
