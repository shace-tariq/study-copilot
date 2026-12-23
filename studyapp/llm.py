"""Every model call goes through here: daily caps, a usage log and one error type."""
from __future__ import annotations

from datetime import datetime, time
from types import SimpleNamespace
from typing import TypeVar

from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from .config import config
from .db import LLMCall, User, utcnow
from .providers import LLMError, Provider, Reply, make_provider

__all__ = ["LLM", "LLMError", "cost_usd"]
T = TypeVar("T", bound=BaseModel)

# USD per million input / output tokens, for the figure on the progress page. Others show as 0.
PRICES = {"claude-haiku-5-5": (0.10, 0.50), "claude-sonnet-5-5": (2.0, 10.0), "claude-sonnet-5-6": (2.0, 10.0)}

_provider: Provider | None = None


def get_provider() -> Provider:
    global _provider
    if _provider is None:
        _provider = make_provider(config.llm_provider)
    return _provider


def cost_usd(model: str, input_tokens: int, output_tokens: int) -> float:
    i, o = PRICES.get(model, (0.0, 0.0))
    return (input_tokens * i + output_tokens * o) / 1e6


class LLM:
    """The model, on behalf of one user."""

    def __init__(self, db: Session, user: User, provider: Provider | None = None):
        self.db, self.user, self._given = db, user, provider

    def _check_cap(self) -> None:
        since = datetime.combine(utcnow().date(), time.min)
        today = select(func.count()).select_from(LLMCall).where(LLMCall.created_at >= since)
        limit = config.guest_daily_calls if self.user.is_guest else config.user_daily_calls
        if self.db.scalar(today.where(LLMCall.user_id == self.user.id)) >= limit:
            hint = " Create a free account for more." if self.user.is_guest else ""
            raise LLMError(f"You've used today's {limit} AI requests.{hint}", 429)
        if self.db.scalar(today) >= config.site_daily_calls:
            raise LLMError("The site has reached its AI limit for today. Reviews and saved quizzes still work.", 429)

    def _call(self, purpose: str, model: str, **kw) -> Reply:
        provider = self._given or get_provider()
        self._check_cap()
        reply = provider.complete(model=model, **kw)
        self.db.add(LLMCall(user_id=self.user.id, purpose=purpose, model=model,
                            input_tokens=reply.input_tokens, output_tokens=reply.output_tokens))
        self.db.commit()  # logged even when the output is unusable: it was still paid for
        if reply.problem:
            raise reply.problem
        return reply

    def parse(self, purpose: str, *, model: str, effort: str, system: str, user: str, schema: type[T],
              max_tokens: int = 16000) -> T:
        """One request whose reply is validated against `schema`."""
        return self._call(purpose, model, effort=effort, system=system, schema=schema, max_tokens=max_tokens,
                          messages=[{"role": "user", "content": user}]).parsed

    def as_client(self, purpose: str, effort: str):
        """Looks like an Anthropic client to ragdocs.answer_question, so project 1's Q&A gets the same
        caps, logging and choice of provider without a change to that package."""
        def create(*, model, max_tokens, system, messages):
            r = self._call(purpose, model, effort=effort, system=system, messages=messages, max_tokens=max_tokens)
            return SimpleNamespace(content=[SimpleNamespace(type="text", text=r.text)],
                                   usage=SimpleNamespace(input_tokens=r.input_tokens, output_tokens=r.output_tokens))
        return SimpleNamespace(messages=SimpleNamespace(create=create))
