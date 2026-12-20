"""``RegulusPlugin`` inside a real ADK ``InMemoryRunner``, against a fake control plane."""

from __future__ import annotations

import httpx
import pytest

from regulus_adk import RegulusPlugin, RegulusUnavailableError
from regulus_adk import state as rs
from regulus_adk.client import RegulusClient

from conftest import FakeControlPlane, block, call_tool, final_text, make_harness, text, tool_response


async def test_pii_is_redacted_before_the_model_and_in_its_reply():
    h = make_harness([text("Noted: your NINO is AB123456C.")])
    events, _ = await h.run("My NINO is AB123456C")

    assert "AB123456C" not in h.llm.everything_sent()
    assert "<NINO_1>" in h.llm.everything_sent()
    assert final_text(events) == "Noted: your NINO is <NINO_1>."
    assert h.plane.phases() == ["run", "agent", "model", "model_output"]
    assert h.plane.operations() == ["agent.start", "model.call"]


async def test_the_context_comes_from_session_state():
    h = make_harness([text("hi")])
    await h.run("hello", {**_ok(), rs.SUBJECT_ID: "cust-9", rs.ATTRIBUTE_PREFIX + "vulnerable_customer": "false",
                          rs.IDENTITY_EXPIRES_AT: "not a date"})
    model = next(c for c in h.plane.checks if c["phase"] == "model")
    ctx = model["context"]
    assert model["target"] == "gemini-2.5-flash"
    assert ctx["app_name"] == "bank" and ctx["agent_name"] == "assistant" and ctx["user_id"] == "u1"
    assert ctx["purpose_code"] == "account-servicing" and ctx["region"] == "europe-wes