"""
The asks a domain's notes hold, for a status that has no inbox to read them from.
"""

from __future__ import annotations

import backlog
import notes_files


def notes_asks(domain: str) -> list[dict]:
    """One row for each sentence of the domain's Open section that holds an ask, in the shape fleet_status.py lists."""
    return [dict(holder="notes", kind="ask", ask=text, count=1, since=None)
            for text in backlog.open_asks(notes_files.open_section_of(domain))]
