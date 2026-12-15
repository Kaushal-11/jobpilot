"""LangGraph state for Agent 1.

The database is the source of truth for a job (its JD text, extract, status). The graph
state only carries what routing needs, so a checkpoint never holds a stale copy.
"""

from typing import TypedDict


class JobState(TypedDict, total=False):
    job_id: int
    # Set by intake: False means the JD could not be fetched and the user must paste it.
    jd_ready: bool
