"""One small client per API format. Keys and server addresses come from the environment, read by the SDKs."""
import json

# Claude models that accept the effort, caching and refusal fallback settings below.
CURRENT_CLAUDE = {"claude-fable-5-2", "claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"}


class Anthropic:
    def __init__(self, model, system, task, tools):
        import anthropic
        client = anthropic.Anthropic()
        self.messages = [{"role": "user", "content": task}]
        self.request = {"model": model, "max_tokens": 16000, "system": system,
                        "tools": [{"name": t.name, "description": t.description, "input_schema": t.input_schema}
                                  for t in tools]}
        self.api = client.messages
        if model in CURRENT_CLAUDE:
            self.api = client.beta.messages
            self.request.update(output_config={"effort": "high"}, cache_control={"type": "ephemeral"},
                                betas=["server-side-fallback-2026-07-01"], fallbacks="default")

    def ask(self):
        """The tool calls the AI wants next, as (id, name, arguments); none when it is done."""
        response = self.api.create(messages=self.messages, **self.request)
        if response.stop_reason in ("refusal", "max_tokens"):
            raise RuntimeError(f"the AI stopped early: {response.stop_reason}")
        self.messages.append({"role": "assistant", "content": response.content})
        return [(b.id, b.name, b.input) for b in response.content if b.type == "tool_use"]

    def reply(self, results):
        """results: (id, text, failed) for each call."""
        self.messages.append({"role": "user", "content": [
            {"type": "tool_result", "tool_use_id": call, "content": text, "is_error": failed}
            for call, text, failed in results]})


class OpenAI:
    def __init__(self, model, system, task, tools):
        import openai
        self.api = openai.OpenAI().chat.completions
        self.model = model
        self.messages = [{"role": "system", "content": system}, {"role": "user", "content": task}]
        self.tools = [{"type": "function", "function": {
            "name": t.name, "description": t.description, "parameters": t.input_schema}} for t in tools]

    def ask(self):
        """The tool calls the AI wants next, as (id, name, arguments); none when it is done."""
        choice = self.api.create(model=self.model, messages=self.messages, tools=self.tools).choices[0]
        if choice.finish_reason in ("length", "content_filter"):
            raise RuntimeError(f"the AI stopped early: {choice.finish_reason}")
        calls = choice.message.tool_calls or []
        message = {"role": "assistant", "content": choice.message.content}
        if calls:
            message["tool_calls"] = [c.model_dump() for c in calls]
        self.messages.append(message)
        return [(c.id, c.function.name, parse(c.function.arguments)) for c in calls]

    def reply(self, results):
        """results: (id, text, failed) for each call."""
        self.messages += [{"role": "tool", "tool_call_id": call, "content": text} for call, text, _ in results]


def parse(arguments):
    """The arguments as a dict, or None if the AI wrote something else."""
    try:
        value = json.loads(arguments or "{}")
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


PROVIDERS = {"anthropic": Anthropic, "openai": OpenAI}
