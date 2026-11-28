"""Limits for the investigator agent. Read from settings; safe defaults."""

from __future__ import annotations

from app.config import settings

MAX_TOOL_CALLS: int = settings.agent_max_tool_calls
MAX_SECONDS: int = settings.agent_timeout_seconds
MAX_COST_USD: float = settings.agent_max_cost_usd
