from __future__ import annotations

"""Retry helpers for Supabase query execution."""

from typing import Any
import time


def execute_with_retry(
    query: Any, *, max_retries: int = 3, operation: str = ""
) -> Any:
    """Execute a query with simple linear backoff.

    ``operation`` is retained for observability/call-site context even though it
    is not logged directly here.
    """

    del operation

    last_exc: Exception | None = None
    for attempt in range(1, max_retries + 1):
        try:
            return query.execute()
        except Exception as exc:  # noqa: BLE001
            last_exc = exc
            if attempt < max_retries:
                time.sleep(2 * attempt)
                continue
            break

    assert last_exc is not None
    raise last_exc
