"""Model providers behind one small interface. LLM_PROVIDER picks one, or else whichever key is set:

- anthropic: Claude. Haiku for Q&A, cards and tags; Sonnet for quizzes and grading.
- gemini: Google's free tier, for a demo that costs nothing.
- openai_compatible: any endpoint that speaks the OpenAI chat API with JSON schema output
  (Groq, OpenRouter, a local Ollama ...). Set LLM_BASE_URL, FAST_MODEL and SMART_MODEL.
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ValidationError

UNUSABLE = "The model returned an unusable answer. Try again."


class LLMError(Exception):
    """`status` is the HTTP status the API should return."""

    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


@dataclass
class Reply:
    text: str = ""
    parsed: BaseModel | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    problem: LLMError | None = None  # the call was made (and billed) but its output can't be used


class Provider(Protocol):
    def complete(self, *, model: str, effort: str, system: str, messages: list[dict], max_tokens: int,
                 schema: type[BaseModel] | None = None) -> Reply: ...


def _translate(sdk, e: Exception, key_name: str) -> LLMError:
    """The Anthropic and OpenAI SDKs share these exception names."""
    if isinstance(e, (sdk.AuthenticationError, sdk.PermissionDeniedError)):
        return LLMError(f"The AI provider rejected {key_name}.", 503)
    if isinstance(e, sdk.RateLimitError):
        return LLMError("The AI service is busy or out of quota. Try again in a minute.", 503)
    if isinstance(e, sdk.APIStatusError):
        return LLMError(f"The AI service returned an error ({e.status_code}).")
    return LLMError("Could not reach the AI service.")


def _finish(reply: Reply, raw: str, schema: type[BaseModel] | None, *, refused: bool, cut_off: bool) -> Reply:
    if refused:
        reply.problem = LLMError("The model declined this request.", 422)
    elif cut_off:
        reply.problem = LLMError("The model's answer was cut off. Try fewer items or a narrower topic.")
    elif schema is None:
        reply.text = raw.strip()
    else:
        try:
            reply.parsed = schema.model_validate_json(raw)
        except ValidationError:
            reply.problem = LLMError(UNUSABLE)
    return reply


class AnthropicProvider:
    def __init__(self, client=None):
        import anthropic
        self.sdk, self.client = anthropic, client or anthropic.Anthropic()

    def complete(self, *, model, effort, system, messages, max_tokens, schema=None) -> Reply:
        output_config: dict = {"effort": effort}
        if schema:
            output_config["format"] = {"type": "json_schema", "schema": self.sdk.transform_schema(schema)}
        try:
            r = self.client.messages.create(model=model, max_tokens=max_tokens, system=system, messages=messages,
                                            output_config=output_config)
        except self.sdk.APIError as e:
            raise _translate(self.sdk, e, "ANTHROPIC_API_KEY") from e
        raw = "".join(b.text for b in r.content if b.type == "text")
        return _finish(Reply(input_tokens=r.usage.input_tokens, output_tokens=r.usage.output_tokens), raw, schema,
                       refused=r.stop_reason == "refusal", cut_off=r.stop_reason == "max_tokens")


class OpenAICompatibleProvider:
    def __init__(self, base_url: str, api_key: str, key_name: str, client=None):
        import openai
        self.sdk, self.key_name = openai, key_name
        self.client = client or openai.OpenAI(base_url=base_url, api_key=api_key, timeout=60, max_retries=1)

    def complete(self, *, model, effort, system, messages, max_tokens, schema=None) -> Reply:
        kw = {}
        if schema:
            from anthropic import transform_schema  # adds additionalProperties: false, which strict mode needs
            kw["response_format"] = {"type": "json_schema", "json_schema": {
                "name": schema.__name__, "strict": True, "schema": transform_schema(schema)}}
        try:
            r = self.client.chat.completions.create(
                model=model, max_tokens=max_tokens, reasoning_effort=effort,
                messages=[{"role": "system", "content": system}, *messages], **kw)
        except self.sdk.APIError as e:
            raise _translate(self.sdk, e, self.key_name) from e
        reply = Reply(input_tokens=r.usage.prompt_tokens if r.usage else 0,
                      output_tokens=r.usage.completion_tokens if r.usage else 0)
        if not r.choices:
            reply.problem = LLMError(UNUSABLE)
            return reply
        choice = r.choices[0]
        refused = choice.finish_reason == "content_filter" or bool(getattr(choice.message, "refusal", None))
        return _finish(reply, choice.message.content or "", schema, refused=refused,
                       cut_off=choice.finish_reason == "length")


GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
# provider -> (fast model, smart model)
DEFAULT_MODELS = {
    "anthropic": ("claude-haiku-5-5", "claude-sonnet-5-5"),
    # On the free tier the bigger gemini-3.8-flash is often overloaded: a quiz took 116 s in December 2026.
    "gemini": ("gemini-3.5-flash-lite", "gemini-3.5-flash-lite"),
    "openai_compatible": ("", ""),
}
KEY_NAMES = {"anthropic": "ANTHROPIC_API_KEY", "gemini": "GEMINI_API_KEY", "openai_compatible": "LLM_API_KEY"}


def default_provider() -> str:
    """LLM_PROVIDER, or the provider whose key is set."""
    if name := os.getenv("LLM_PROVIDER"):
        return name.strip().lower()
    return next((name for name, key in KEY_NAMES.items() if os.getenv(key)), "anthropic")


def make_provider(name: str) -> Provider:
    key_name = KEY_NAMES[name]
    key = os.getenv(key_name, "")
    if not key:
        raise LLMError(f"This needs an AI key. Add {key_name} to the app's secrets or .env, then restart it.", 503)
    if name == "anthropic":
        return AnthropicProvider()
    base_url = GEMINI_URL if name == "gemini" else os.getenv("LLM_BASE_URL", "")
    if not base_url:
        raise LLMError("Set LLM_BASE_URL for the openai_compatible provider.", 503)
    return OpenAICompatibleProvider(base_url, key, key_name)
