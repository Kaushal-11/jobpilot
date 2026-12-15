"""Agent 1 graph.

intake -> (wait_for_jd) -> extract -> gap_analysis -> await_input -> tailor
       -> cover_letter -> contacts -> drafts -> review -> END

`wait_for_jd`, `await_input` and `review` pause the run with a LangGraph interrupt.
From `review`, the user approves (END) or the graph jumps back to `gap_analysis`,
`tailor` or `contacts` to rerun that step and everything after it.
"""

from typing import Literal

from langgraph.checkpoint.base import BaseCheckpointSaver
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph

from app.agent.nodes import AgentDeps, make_nodes
from app.agent.outreach_nodes import make_outreach_nodes
from app.agent.state import JobState
from app.models import Job, JobStatus

AgentGraph = CompiledStateGraph[JobState, None, JobState, JobState]
StartNode = Literal["intake", "gap_analysis", "tailor", "contacts"]
REVIEW_TARGETS: tuple[str, ...] = ("gap_analysis", "tailor", "contacts")


def _after_intake(state: JobState) -> Literal["extract", "wait_for_jd"]:
    return "extract" if state.get("jd_ready") else "wait_for_jd"


def build_graph(deps: AgentDeps, checkpointer: BaseCheckpointSaver[str]) -> AgentGraph:
    nodes = {**make_nodes(deps), **make_outreach_nodes(deps)}
    builder = StateGraph(JobState)
    for name, fn in nodes.items():
        if name == "review":
            builder.add_node(name, fn, destinations=(*REVIEW_TARGETS, END))
        else:
            builder.add_node(name, fn)

    def route_start(state: JobState) -> StartNode:
        """A fresh run starts where the job is, so a rerun does not redo earlier steps."""
        with deps.session_factory() as session:
            job = session.get(Job, state["job_id"])
            if job is None:
                return "intake"
            if job.status == JobStatus.ANALYZING and job.jd_extract:
                return "gap_analysis"
            if job.status == JobStatus.TAILORING:
                return "tailor"
            if job.status == JobStatus.CONTACTS:
                return "contacts"
            return "intake"

    builder.add_conditional_edges(START, route_start)
    builder.add_conditional_edges("intake", _after_intake)
    builder.add_edge("wait_for_jd", "extract")
    builder.add_edge("extract", "gap_analysis")
    builder.add_edge("gap_analysis", "await_input")
    builder.add_edge("await_input", "tailor")
    builder.add_edge("tailor", "cover_letter")
    builder.add_edge("cover_letter", "contacts")
    builder.add_edge("contacts", "drafts")
    builder.add_edge("drafts", "review")
    return builder.compile(checkpointer=checkpointer)


def thread_config(job_id: int) -> dict[str, dict[str, str]]:
    """One LangGraph thread per job, so a job's run can always be resumed."""
    return {"configurable": {"thread_id": f"job-{job_id}"}}
