"""Register worker subagents so the orchestrator can *spawn* delegated agents.

Previously, multi-agent mode wrapped a single conversation's LLM in an
``EffortRouter`` that routed turns between a primary and a secondary model. This
module instead enables true delegation: the orchestrator keeps its own
(primary) model and the ``DelegateTool`` spawns subagents that run on the
secondary ("worker") model.

The OpenHands ``DelegateTool`` resolves a spawn's ``agent_type`` against the
global subagent registry and calls the registered ``factory_func`` with a copy
of the parent LLM. Our factory ignores that copy and builds the worker on the
secondary model, so delegated work uses the worker model rather than the
parent's. Without any registration, spawning fails ("no agent types
registered"), so this wiring is what makes delegation actually work.
"""

import logging
from typing import Callable, List, Optional, Sequence

logger = logging.getLogger(__name__)

__all__ = [
    "WORKER_AGENT_NAMES",
    "WORKER_AGENT_DESCRIPTION",
    "make_worker_factory",
    "register_worker_subagents",
]

# "default" is the agent_type the DelegateTool falls back to when the caller
# omits an explicit type, so registering it makes bare spawns work; "programmer"
# is a descriptive alias the orchestrator can target on purpose.
WORKER_AGENT_NAMES = ("default", "programmer")

WORKER_AGENT_DESCRIPTION = (
    "General-purpose programmer subagent for delegated implementation tasks "
    "(writing code, editing files, running commands). Runs on the worker model."
)


def make_worker_factory(worker_llm, agent_cls, tools: Sequence) -> Callable:
    """Build a subagent factory that always runs on ``worker_llm``.

    The returned ``factory_func(parent_llm)`` ignores the parent LLM that the
    delegate executor passes in and constructs ``agent_cls`` on the worker model
    with a private copy of ``tools``.
    """

    def factory(_parent_llm):
        return agent_cls(llm=worker_llm, tools=list(tools))

    return factory


def register_worker_subagents(
    worker_llm,
    agent_cls,
    tools: Sequence,
    names: Sequence[str] = WORKER_AGENT_NAMES,
    register_fn: Optional[Callable[..., object]] = None,
    description: str = WORKER_AGENT_DESCRIPTION,
) -> List[str]:
    """Register the worker subagent under each name; return the new names.

    Idempotent: ``register_agent`` raises ``ValueError`` for an already-registered
    name (``run()`` is called once per sample), which is swallowed so re-runs do
    not fail. ``register_fn`` is injectable for testing.
    """
    if register_fn is None:
        from openhands.sdk.subagent import register_agent as register_fn

    factory = make_worker_factory(worker_llm, agent_cls, tools)
    registered: List[str] = []
    for name in names:
        try:
            register_fn(name=name, factory_func=factory, description=description)
        except ValueError:
            logger.info("Subagent '%s' already registered; reusing", name)
            continue
        registered.append(name)
        logger.info("Registered worker subagent '%s' on the worker model", name)
    return registered
