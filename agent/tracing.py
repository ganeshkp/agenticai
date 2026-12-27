"""Optional Langfuse tracing for individual agent runs."""

from __future__ import annotations

import os
from collections.abc import Iterator
from contextlib import contextmanager
from functools import cache

from langchain_core.callbacks import BaseCallbackHandler
from langfuse import Langfuse, LangfuseAgent, propagate_attributes
from langfuse.langchain import CallbackHandler


@cache
def client() -> Langfuse:
    """Initialize the shared client after the application's environment is loaded."""
    return Langfuse(
        environment=os.getenv("LANGFUSE_TRACING_ENVIRONMENT", "development"),
    )


@contextmanager
def trace_run(
    claim_id: str, thread_id: str
) -> Iterator[tuple[LangfuseAgent | None, list[BaseCallbackHandler]]]:
    """Trace one run and flush its observations, including failed runs."""
    configured = all(
        os.getenv(name)
        for name in (
            "LANGFUSE_PUBLIC_KEY",
            "LANGFUSE_SECRET_KEY",
            "LANGFUSE_BASE_URL",
        )
    )
    enabled = os.getenv("LANGFUSE_TRACING_ENABLED", "true").lower() == "true"
    if not configured or not enabled:
        yield None, []
        return

    langfuse = client()
    try:
        with (
            propagate_attributes(
                trace_name="run-undercover-agent",
                session_id=f"{claim_id}:{thread_id}",
                metadata={"claim_id": claim_id, "thread_id": thread_id},
                tags=["undercover"],
            ),
            langfuse.start_as_current_observation(
                name="run-undercover-agent",
                as_type="agent",
                input={"claim_id": claim_id},
            ) as observation,
        ):
            yield (
                observation,
                [CallbackHandler(public_key=os.environ["LANGFUSE_PUBLIC_KEY"])],
            )
    finally:
        langfuse.flush()
