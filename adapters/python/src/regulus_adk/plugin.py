"""``RegulusPlugin``: the Regulus controls in a Google ADK Python ``Runner``."""

from __future__ import annotations

import logging
from typing import Any

from google.adk.agents.base_agent import BaseAgent
from google.adk.agents.callback_context import CallbackContext
from google.adk.agents.invocation_context import InvocationContext
from google.adk.models.llm_request import LlmRequest
from google.adk.models.llm_response import LlmResponse
from google.adk.plugins.base_plugin import BasePlugin
from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext
from google.genai import types

from . import state as regulus_state
from .client import Decision, RegulusClient

log = logging.getLogger("regulus_adk")

RESULT_KEY = "regulus"
"""Key that marks a tool result or model response produced by a Regulus refusal."""


class RegulusPlugin(BasePlugin):
    """Enforces the Regulus controls by calling a Regulus control plane from ADK callbacks.

    One plugin covers what the six Java plugins do, because the decisions are made by the
    server, in the same order as the Java ``RegulusPlugins.ORDER``:

    * ``before_run_callback``: kill switch. A refusal ends the run.
    * ``before_agent_callback``: records ``agent.start``, then kill switch and data residency.
    * ``before_model_callback``: kill switch, identity expiry, policy, model risk, then PII
      redaction of every text part of the request, in place.
    * ``after_model_callback``: records ``model.call`` and redacts PII in the reply.
    * ``before_tool_callback``: kill switch, identity expiry and policy. A required
      confirmation goes through ADK's tool confirmation; the tool runs once a human confirms.
    * ``after_tool_callback``: records ``tool.call`` (argument names only).
    * error callbacks: record ``model.error``, ``tool.error`` and ``run.error``.

    It fails closed. If the control plane cannot be reached or answers with an error, every
    check is a block (code ``control_plane_unreachable``), and a failure to write an audit
    event raises ``RegulusUnavailableError``, which stops the run.

    Register it first in ``App(plugins=[...])`` so blocked calls never reach other plugins.
    """

    def __init__(
        self,
        client: RegulusClient | None = None,
        async def __aenter__(self):
            return self
        async def __aexit__(self, *exc):
            await self.close()
        ,
        base_url: str | None = None,
        token: str | None = None,
        timeout: float | None = None,
        name: str = "regulus",
    ) -> None:
        """Enforces the Regulus controls by calling a Regulus control plane from ADK callbacks.

        Raises ``ValueError`` if ``client`` is passed together with any of
        ``base_url`, ``client`` is already provided; configure those options on the
        ``RegulusClient`` instance instead.
        """
        if client is not None:
            ignored = [
                param
                for param, value in (
                    ("base_url", base_url),
                    ("token", token),
                    ("timeout", timeout),
                )
                if value is not None
            ]
            if ignored:
                joined = ", ".join(ignored)
                raise ValueError(
                    f"Cannot pass {joined} when 'client' is already provided; "
                    "configure those options on the RegulusClient instance instead."
                )
        super().__init__(name=name)
        self.client = (
            client
            if client is not None
            else RegulusClient(base_url, token=token, timeout=timeout)
        )

    # ── run and agent ────────────────────────────────────────────────────────

    async def before_run_callback(self, *, invocation_context: InvocationContext) -> types.Content | None:
        d = await self.client.check("run", _from_invocation(invocation_context),
                                    target=invocation_context.app_name)
        if d.allowed:
            return None
        if d.halts:
            invocation_context.end_invocation = True
        return _refusal_content(d)

    async def before_agent_callback(
        self, *, agent: BaseAgent, callback_context: CallbackContext
    ) -> types.Content | None:
        ctx = _from_callback(callback_context)
        await self.client.record(ctx, type="agent_invocation", operation="agent.start", resource=agent.name)
        d = await self.client.check("agent", ctx, target=agent.name)
        if d.allowed:
            return None
        if d.halts:
            _end_invocation(callback_context)
        return _refusal_content(d)

    # ── model ───────────────────────────────────────────────────────────────

    async def before_model_callback