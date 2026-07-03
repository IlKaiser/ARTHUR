"""Tests for worker-subagent registration (delegation instead of routing)."""

from src.subagents import (
    WORKER_AGENT_NAMES,
    make_worker_factory,
    register_worker_subagents,
)


class FakeAgent:
    def __init__(self, llm, tools):
        self.llm = llm
        self.tools = tools


PARENT_LLM = object()
WORKER_LLM = object()
TOOLS = ["FileEditor", "Terminal"]


def test_factory_builds_agent_on_worker_llm_not_parent():
    factory = make_worker_factory(WORKER_LLM, FakeAgent, TOOLS)
    agent = factory(PARENT_LLM)  # the executor passes a copy of the parent LLM
    assert agent.llm is WORKER_LLM  # delegated work runs on the worker model
    assert agent.tools == TOOLS
    assert agent.tools is not TOOLS  # defensive copy, not the shared list


def test_register_registers_each_name_and_returns_them():
    captured = {}

    def fake_register(name, factory_func, description):
        captured[name] = (factory_func, description)

    names = register_worker_subagents(
        WORKER_LLM, FakeAgent, TOOLS, register_fn=fake_register
    )
    assert names == list(WORKER_AGENT_NAMES)
    assert set(captured) == set(WORKER_AGENT_NAMES)
    # the registered factory really targets the worker llm
    factory_func = captured[WORKER_AGENT_NAMES[0]][0]
    assert factory_func(PARENT_LLM).llm is WORKER_LLM


def test_register_is_idempotent_when_name_exists():
    # register_agent raises ValueError on a duplicate name; that must be swallowed
    seen = []

    def fake_register(name, factory_func, description):
        if name in seen:
            raise ValueError("already exists")
        seen.append(name)

    first = register_worker_subagents(WORKER_LLM, FakeAgent, TOOLS, register_fn=fake_register)
    second = register_worker_subagents(WORKER_LLM, FakeAgent, TOOLS, register_fn=fake_register)
    assert first == list(WORKER_AGENT_NAMES)
    assert second == []  # nothing newly registered on the second run/sample


def test_register_partial_when_some_names_exist():
    seen = {WORKER_AGENT_NAMES[0]}

    def fake_register(name, factory_func, description):
        if name in seen:
            raise ValueError("already exists")
        seen.add(name)

    newly = register_worker_subagents(WORKER_LLM, FakeAgent, TOOLS, register_fn=fake_register)
    assert WORKER_AGENT_NAMES[0] not in newly
    assert WORKER_AGENT_NAMES[1] in newly
