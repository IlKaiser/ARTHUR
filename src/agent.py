from asyncio import timeout
import _frozen_importlib
import os
import time

from openhands.sdk import (
    LLM,
    Agent,
    Conversation,
    Event,
    ImageContent,
    LLMConvertibleEvent,
    Message,
    Tool,
    TextContent,
    get_logger,
)
from openhands.sdk.llm.router import MultimodalRouter
from openhands.tools.file_editor import FileEditorTool
from openhands.tools.task_tracker import TaskTrackerTool
from openhands.tools.terminal import TerminalTool
from openhands.tools.apply_patch import ApplyPatchTool

from openhands.sdk.tool import register_tool
from openhands.tools.delegate import (
    DelegateTool,
    DelegationVisualizer
)

from openhands.sdk.subagent import register_agent

from openhands.sdk.context.condenser import LLMSummarizingCondenser                                                              
                                                                                    
from openhands.tools.preset.default import get_default_tools

from src.prompt import Prompt
from src.model_pricing import register_custom_model_pricing
from src.subagents import register_worker_subagents

from dotenv import load_dotenv
load_dotenv()


def run(prompt: Prompt, create_backend: bool = True, create_backend_only_uml: bool = True,
       create_frontend: bool = True, create_test: bool = True, use_spring_boot: bool = True,
        use_backend_from_description: bool = True, use_multi_agent: bool = False,
        run_dir=None) -> float:
    # When a run_dir is supplied (e.g. by the pass@k evaluator for sample
    # isolation), rebuild the prompt so every output location points at that
    # dir. Existing callers pass nothing and keep the legacy `run/{title}`.
    if run_dir is not None:
        prompt = Prompt(prompt.title, prompt.desc, run_dir=str(run_dir))

    # Make cost tracking work for custom/gateway models (e.g. kimi-k2.7-code)
    # that litellm has no built-in price for; otherwise accumulated_cost is $0.
    register_custom_model_pricing()
    llm = LLM(
        model=os.getenv("LLM_MODEL", "anthropic/claude-sonnet-4-5-20250929"),
        condenser=LLMSummarizingCondenser(                                                                                           
            llm=LLM(model="anthropic/claude-sonnet-4-5-20250929", api_key=os.getenv("LLM_API_KEY"), base_url=os.getenv("LLM_BASE_URL", None)),                                                            
            max_size=50,  
            keep_first=20   
        ),                                      
        api_key=os.getenv("LLM_API_KEY"),
        base_url=os.getenv("LLM_BASE_URL", None),
        temperature=1.0,
        top_p=0.95,
        # Maximize prompt caching: cache the (stable) system + context prefix so
        # repeated turns pay the cache-hit rate instead of full input price.
        caching_prompt=True,
        prompt_cache_retention="24h",
        usage_id="agent"
    )


    secondary_llm = LLM(
        usage_id="agent-secondary",
        model=os.getenv("SECONDARY_LLM_MODEL", "openhands/devstral-medium-2507"),
        base_url=os.getenv("LLM_BASE_URL", None),
        api_key=os.getenv("SECONDARY_LLM_API_KEY"),
        condenser=LLMSummarizingCondenser(
            llm=LLM(
                model=os.getenv("SECONDARY_LLM_MODEL"),
                base_url=os.getenv("LLM_BASE_URL", None), 
                api_key=os.getenv("SECONDARY_LLM_API_KEY"),
                top_p=0.95,
                native_tool_calling=False
            ),
            max_size=50,
            keep_first=20
        ),
        top_p=0.95,
        native_tool_calling=False,
        caching_prompt=True,
        prompt_cache_retention="24h",
    )

    # Worker subagents run on the secondary model with the coding tools, but no
    # DelegateTool so they cannot recursively spawn further subagents.
    worker_tools = [
        Tool(name=FileEditorTool.name),
        Tool(name=TaskTrackerTool.name),
        Tool(name=TerminalTool.name),
        Tool(name=ApplyPatchTool.name),
    ]

    if use_multi_agent:
        # Enable real delegation: the orchestrator keeps the primary model and
        # spawns subagents (via DelegateTool) that run on the secondary model,
        # instead of routing a single conversation between models.
        registered = register_worker_subagents(
            worker_llm=secondary_llm,
            agent_cls=Agent,
            tools=worker_tools,
        )
        print(f"--- MULTI_AGENT: worker subagents enabled: {registered or '(already registered)'} ---")

    tools = [
        Tool(name=FileEditorTool.name),
        Tool(name=TaskTrackerTool.name),
        Tool(name=TerminalTool.name),
        Tool(name=ApplyPatchTool.name),
        Tool(name=DelegateTool.name)
    ]


    agent = Agent(
        llm=llm,
        tools=tools,
        visualize=DelegationVisualizer(name="Delegator Backend"),
    )

    cwd = os.getcwd()

    backend_cost = 0.0
    frontend_cost = 0.0
    test_cost = 0.0
    backend_time = 0.0
    frontend_time = 0.0
    test_time = 0.0

    if create_backend:
        
        agent = Agent(
            llm=llm,
            tools=tools,
            visualize=DelegationVisualizer(name="Delegator Backend"),
        )

        conversation = Conversation(agent=agent, workspace=cwd)

        if use_spring_boot:
            if use_backend_from_description:
                conversation.send_message(prompt.get_backend_from_description_prompt())
            elif create_backend_only_uml:
                conversation.send_message(prompt.get_backend_prompt_only_uml())
            else:
                conversation.send_message(prompt.get_backend_prompt())
        else:
            conversation.send_message(prompt.get_backend_prompt_python())
        start_time = time.time()
        conversation.run()
        backend_time = time.time() - start_time

        backend_cost = conversation.conversation_stats.get_combined_metrics().accumulated_cost
        print(f"--- STEP_METRICS: Backend | Time: {backend_time:.2f}s | Cost: ${backend_cost:.4f} ---")

    if create_frontend:
        agent = Agent(
            llm=llm,
            tools=tools,
            visualize=DelegationVisualizer(name="Delegator Frontend"),
        )

        cwd = os.getcwd()
        conversation = Conversation(agent=agent, workspace=cwd)

        conversation.send_message(prompt.get_frontend_prompt())
        start_time = time.time()
        conversation.run()
        frontend_time = time.time() - start_time

        frontend_cost = conversation.conversation_stats.get_combined_metrics().accumulated_cost
        print(f"--- STEP_METRICS: Frontend | Time: {frontend_time:.2f}s | Cost: ${frontend_cost:.4f} ---")    

    if create_test:

        llm = LLM(
            model=os.getenv("TEST_LLM_MODEL", "anthropic/claude-sonnet-4-5-20250929"),
            condenser=LLMSummarizingCondenser(                                                                                           
                llm=LLM(model="anthropic/claude-sonnet-4-5-20250929", api_key=os.getenv("LLM_API_KEY"), base_url=os.getenv("LLM_BASE_URL", None)),                                                            
                max_size=50,  
                keep_first=20   
            ),                                      
            api_key=os.getenv("TEST_LLM_API_KEY"),
            base_url=os.getenv("TEST_LLM_BASE_URL", None),
            temperature=1.0,
            top_p=0.95,
            timeout=1000,
            # Sonnet 4.6 test stage: caching turns $3/MTok input into $0.30 on hits.
            caching_prompt=True,
            prompt_cache_retention="24h",
            usage_id="agent"
        )

        tools = [
            Tool(name=FileEditorTool.name),
            Tool(name=TaskTrackerTool.name),
            Tool(name=TerminalTool.name),
            Tool(name=DelegateTool.name)
        ]

        agent = Agent(
            llm=llm,
            tools=tools,
            visualize=DelegationVisualizer(name="Delegator Test"),
        )

        cwd = os.getcwd()
        conversation = Conversation(agent=agent, workspace=cwd)

        conversation.send_message(prompt.get_test_prompt())
        start_time = time.time()
        conversation.run()
        test_time = time.time() - start_time

        test_cost = conversation.conversation_stats.get_combined_metrics().accumulated_cost
        print(f"--- STEP_METRICS: Test Suite | Time: {test_time:.2f}s | Cost: ${test_cost:.4f} ---")

    final_cost = backend_cost + frontend_cost + test_cost
    final_time = backend_time + frontend_time + test_time
    print(f"--- FINAL_METRICS: Total Time: {final_time:.2f}s | Total Cost: ${final_cost:.4f} ---")
    return final_cost


if __name__ == "__main__":
    from src.prompt import prompt as default_prompt
    run(prompt=default_prompt)