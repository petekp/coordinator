"""
A fleet watcher's GitHub poll: the pull requests it watches and, with --domain,
new issues, pull requests and default branch failures in the domain's repos.
"""
import time
from functools import partial

from watch_cache import failures_carried_over, github_blind_line, merge_failures, pr_poll_delay
from watch_default_branch import default_branch_lines
from watch_domain import adopt_earlier_pr, copy_to_same_pr, domain_pull_requests, slug_spec, watched_pr_specs
from watch_issues import domain_watch_sources, open_since, opened_lines
from watch_prs import confirm_reviews, hold_unknown_conflict, pr_events, pr_snapshot


class GithubWatch:
    """What the GitHub poll keeps between polls and between watchers. A disabled one polls nothing."""

    def __init__(self, saved, started_at, domain, given_prs, enabled, inbox_enabled, new_prs_enabled):
        self.domain = domain
        self.given_prs = given_prs
        self.enabled = enabled
        self.inbox_enabled = inbox_enabled
        self.new_prs_enabled = new_prs_enabled
        self.prs_seen = saved.get("prs", {})
        self.domain_prs = set()
        if domain and enabled:
            self.domain_prs = {slug_spec(spec, self.prs_seen) for spec in saved.get("watched_prs", [])} - {None}
            for spec in self.domain_prs:
                adopt_earlier_pr(self.prs_seen, spec)
        self.issues_seen = saved.get("issues") if isinstance(saved.get("issues"), dict) else {}
        runs = saved.get("default_branch_runs")
        self.default_branch_seen = runs if isinstance(runs, dict) else {}
        self.failing_since = failures_carried_over(saved, started_at)
        self.open_numbers = {}
        self.failed_polls = 0
        self.polled_repos = []
        self.failed = {}

    def specs(self):
        return list(dict.fromkeys(self.given_prs + sorted(self.domain_prs)))

    def saved_fields(self):
        return {"prs": self.prs_seen, "watched_prs": self.specs(), "issues": self.issues_seen,
                "default_branch_runs": self.default_branch_seen, "github_failing_since": self.failing_since}

    def poll(self, known_agents):
        """The lines this poll adds. known_agents is None while the fleet has not been read, which leaves the
        domain's repos unsearched."""
        if not self.enabled:
            return []
        searched = self._find_domain_prs(known_agents)
        specs = self.specs()
        for spec in specs:
            adopt_earlier_pr(self.prs_seen, spec)
        now_prs, failed = pr_snapshot(specs)
        failed = merge_failures({slug: why for slug, why in searched.items() if why}, failed)
        owned, lines = [], []
        if self.domain and known_agents is not None:
            try:
                owned, backlog_text, inbox_text = domain_watch_sources(
                    self.domain, known_agents, inbox_enabled=self.inbox_enabled
                )
            except Exception:
                owned = []
            else:
                opened, self.issues_seen, opened_failed = opened_lines(
                    owned, self.issues_seen, time.time(), partial(open_since, pulls=self.new_prs_enabled),
                    backlog_text, inbox_text)
                broken, self.default_branch_seen, default_branch_failed = default_branch_lines(
                    owned, self.default_branch_seen)
                lines = [*opened, *broken]
                failed = merge_failures(default_branch_failed, opened_failed, failed)
        confirm_reviews(self.prs_seen, now_prs)
        hold_unknown_conflict(self.prs_seen, now_prs)
        lines += pr_events(self.prs_seen, now_prs)
        self.prs_seen = {**self.prs_seen, **now_prs}
        copy_to_same_pr(self.prs_seen, now_prs)
        self.failed_polls = self.failed_polls + 1 if failed else 0
        self.failed = failed
        self.polled_repos = list(dict.fromkeys(
            [spec.rsplit("#", 1)[0] for spec in specs] + list(searched) + sorted(owned)))
        return lines

    def _find_domain_prs(self, known_agents):
        """Update the pull requests the domain's notes name. Returns each searched repo, with why its search
        failed or None."""
        if not self.domain or known_agents is None:
            return {}
        try:
            named_prs, open_numbers, search_failed, backlog_text = domain_pull_requests(self.domain, known_agents)
        except Exception:
            return {}
        self.open_numbers = open_numbers
        for spec in named_prs | self.domain_prs:
            adopt_earlier_pr(self.prs_seen, spec)
        also_given = {slug_spec(spec, self.prs_seen) for spec in self.given_prs} - {None}
        self.domain_prs = watched_pr_specs(named_prs, self.domain_prs, open_numbers, search_failed, self.prs_seen,
                                           backlog_text) - also_given
        return {**{slug: None for slug in open_numbers}, **search_failed}

    def seconds_to_next_poll(self, base):
        return pr_poll_delay(self.failed_polls, base)

    def blind_line(self, clock, default_seconds):
        """The line that ends the watch when a repo's queries have failed too long, or None."""
        for repo in self.polled_repos:
            line = github_blind_line(repo, self.failed.get(repo), self.failing_since, clock, default_seconds)
            if line:
                return line
        return None
