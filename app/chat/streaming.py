"""Server-Sent Events (SSE) streamer for Chat Assistant with 15s proxy heartbeat."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import threading
from collections.abc import AsyncIterator, Iterator
from typing import Any

from fastapi import HTTPException, Request

from app.auth import User
from app.chat.agent import ChatLLMCall, run_chat_turn
from app.db.session import SessionLocal

logger = logging.getLogger("app.chat.streaming")

DEFAULT_HEARTBEAT_SECONDS = 15.0


def format_sse(event_type: str, data: Any) -> str:
    """Format one SSE event frame."""
    payload = json.dumps(data, default=str)
    return f"event: {event_type}\ndata: {payload}\n\n"


def _iter_text_chunks(text: str, chunk_size: int = 24) -> Iterator[str]:
    """Split completed response text into smooth word-boundary chunks for progressive UI display."""
    if not text:
        return
    idx = 0
    n = len(text)
    while idx < n:
        end = min(idx + chunk_size, n)
        if end < n:
            space = text.rfind(" ", idx, end)
            if space > idx:
                end = space + 1
        yield text[idx:end]
        idx = end


async def stream_chat_turn(
    *,
    thread_id: str,
    user: User,
    user_message: str,
    attached_record_id: str | None = None,
    attached_filename: str | None = None,
    request: Request | None = None,
    llm_call: ChatLLMCall | None = None,
    use_checkpointer: bool = True,
    heartbeat_interval_seconds: float = DEFAULT_HEARTBEAT_SECONDS,
) -> AsyncIterator[str]:
    """Run one chat turn in a worker thread and stream SSE frames + heartbeats."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    def _push(item: dict[str, Any] | None) -> None:
        with contextlib.suppress(RuntimeError):
            loop.call_soon_threadsafe(queue.put_nowait, item)

    def _worker() -> None:
        db = SessionLocal()
        try:
            result = run_chat_turn(
                db,
                thread_id=thread_id,
                user=user,
                user_message=user_message,
                attached_record_id=attached_record_id,
                attached_filename=attached_filename,
                llm_call=llm_call,
                use_checkpointer=use_checkpointer,
                on_event=lambda ev: _push(ev),
            )
            content = result.get("content") or ""
            for piece in _iter_text_chunks(content):
                _push({"type": "delta", "text": piece})
            _push({"type": "done", **result})
        except HTTPException as exc:
            _push(
                {
                    "type": "error",
                    "status_code": exc.status_code,
                    "detail": str(exc.detail),
                }
            )
        except Exception as exc:
            logger.exception("Streaming chat turn failed: %s", exc)
            _push(
                {
                    "type": "error",
                    "status_code": 500,
                    "detail": f"Chat failed: {exc}",
                }
            )
        finally:
            db.close()
            _push(None)

    thread = threading.Thread(target=_worker, daemon=True)
    thread.start()
    yield format_sse("status", {"type": "status", "message": "Thinking..."})

    while True:
        if request is not None and await request.is_disconnected():
            break
        try:
            item = await asyncio.wait_for(queue.get(), timeout=heartbeat_interval_seconds)
        except TimeoutError:
            yield ": heartbeat\n\n"
            continue

        if item is None:
            break

        ev_type = str(item.get("type") or "message")
        yield format_sse(ev_type, item)
