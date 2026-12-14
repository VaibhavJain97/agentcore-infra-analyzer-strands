"""
A scripted stand-in for the LLM, so the whole pipeline can run offline.

Each agent gets a ScriptedModel with a list of steps. On every model turn the
model takes the next step: a function that looks at the tool results so far
and returns (tool_name, tool_input). The real Strands agent loop then runs the
real tool, exactly as it would with Bedrock. The last step of every script is
the structured-output tool, which Strands names after the pydantic model
(e.g. "TriageResult").

This tests all the wiring - agents-as-tools, tool schemas, git, PR API, SNS,
AWS reads, structured output - but not the LLM's judgement. That part is
what the live E2E run (e2e/run_live_e2e.py) is for.
"""
import ast
import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from strands.models.model import Model


@dataclass
class Ctx:
    prompt: str  # the first user message the agent received
    results: list[Any]  # parsed results of every tool call so far, in order

    def find(self, pattern: str) -> str:
        """First regex group matched in the prompt."""
        match = re.search(pattern, self.prompt)
        if not match:
            raise AssertionError(f"{pattern!r} not found in prompt:\n{self.prompt}")
        return match.group(1)


Step = Callable[[Ctx], tuple[str, dict]]


def _parse_tool_result(block: dict) -> Any:
    texts = [c["text"] for c in block.get("content", []) if "text" in c]
    text = "\n".join(texts)
    for parse in (json.loads, ast.literal_eval):
        try:
            return parse(text)
        except (ValueError, SyntaxError):
            continue
    return text


class ScriptedModel(Model):
    def __init__(self, name: str, steps: list[Step]):
        self.name = name
        self.steps = list(steps)
        self.calls: list[tuple[str, dict]] = []  # every tool call this model made
        self.system_prompts: list[str] = []
        self.tool_names_seen: list[list[str]] = []

    # --- Model interface -------------------------------------------------
    def update_config(self, **model_config: Any) -> None:
        pass

    def get_config(self) -> dict:
        return {"model_id": f"scripted-{self.name}"}

    async def structured_output(self, output_model, prompt, system_prompt=None, **kwargs):
        raise NotImplementedError("agents use structured_output_model, which goes through stream()")
        yield  # pragma: no cover

    async def stream(self, messages, tool_specs=None, system_prompt=None, **kwargs):
        self.system_prompts.append(system_prompt or "")
        self.tool_names_seen.append([t["name"] for t in tool_specs or []])

        prompt = "\n".join(c.get("text", "") for c in messages[0]["content"]) if messages else ""
        results = [
            _parse_tool_result(block["toolResult"])
            for msg in messages
            if msg["role"] == "user"
            for block in msg["content"]
            if "toolResult" in block
        ]
        if not self.steps:
            raise AssertionError(f"[{self.name}] model called more times than scripted; results so far: {results}")
        tool_name, tool_input = self.steps.pop(0)(Ctx(prompt=prompt, results=results))
        self.calls.append((tool_name, tool_input))

        tool_use_id = f"{self.name}-{len(self.calls)}"
        yield {"messageStart": {"role": "assistant"}}
        yield {"contentBlockStart": {"start": {"toolUse": {"toolUseId": tool_use_id, "name": tool_name}}}}
        yield {"contentBlockDelta": {"delta": {"toolUse": {"input": json.dumps(tool_input)}}}}
        yield {"contentBlockStop": {}}
        yield {"messageStop": {"stopReason": "tool_use"}}
        yield {
            "metadata": {
                "usage": {"inputTokens": 1, "outputTokens": 1, "totalTokens": 2},
                "metrics": {"latencyMs": 1},
            }
        }


def call(tool_name: str, tool_input: dict | Callable[[Ctx], dict]) -> Step:
    """A step that calls a tool; input may be computed from the prompt and earlier results."""

    def step(ctx: Ctx) -> tuple[str, dict]:
        return tool_name, tool_input(ctx) if callable(tool_input) else tool_input

    return step
