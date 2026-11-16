"""MCP agent orchestration package."""

from importlib import import_module
from .direct_llm_agent.runner import DirectLLMAgentRunner
from .models import AgentResult, ToolCall, Trajectory, TurnRecord
from .plan_execute.models import OrchestratorResult, Plan, PlanStep, StepResult
from .plan_execute.runner import PlanExecuteRunner
from .runner import AgentRunner

# Load SDK runners when requested. The native plan-execute runner can then run
# without importing every optional SDK or its unrelated dependency tree.
_SDK_RUNNERS = {
    "ClaudeAgentRunner": ".claude_agent.runner",
    "DeepAgentRunner": ".deep_agent.runner",
    "OpenAIAgentRunner": ".openai_agent.runner",
}


def __getattr__(name):
    if name not in _SDK_RUNNERS:
        raise AttributeError(name)
    value = getattr(import_module(_SDK_RUNNERS[name], __name__), name)
    globals()[name] = value
    return value

__all__ = [
    "AgentRunner",
    "AgentResult",
    "ClaudeAgentRunner",
    "DeepAgentRunner",
    "DirectLLMAgentRunner",
    "OpenAIAgentRunner",
    "OrchestratorResult",
    "Plan",
    "PlanExecuteRunner",
    "PlanStep",
    "StepResult",
    "ToolCall",
    "Trajectory",
    "TurnRecord",
]
