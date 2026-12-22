"""
In-memory buffer for tool registry upserts.

Unlike SpendUpdateQueue (which aggregates increments), ToolDiscoveryQueue
uses set-deduplication: each unique tool_name is only queued once per flush
cycle (~30s). The seen-set is cleared on every flush so that call_count
increments in subsequent cycles rather than stopping after the first flush.
"""

from typing import List, Set, cast

from litellm._logging import verbose_proxy_logger
from litellm.proxy._types import ToolDiscoveryQueueItem
from litellm.proxy.db.column_types import TOOL_COLUMNS, conform_columns


class ToolDiscoveryQueue:
    """
    In-memory buffer for tool registry upserts.

    Deduplicates by tool_name within each flush cycle: a tool is only queued
    once per ~30s batch, so call_count increments once per flush cycle the
    tool appears in (not once per invocation, but not once per pod lifetime
    either). The seen-set is cleared on flush so subsequent batches can
    re-count the same tool.
    """

    def __init__(self) -> None:
        self._seen_tool_names: Set[str] = set()
        self._pending: List[ToolDiscoveryQueueItem] = []

    def add_update(self, item: ToolDiscoveryQueueItem) -> None:
        """Enqueue a tool discovery item if tool_name has not been seen before."""
        # Tool names are read from the request body, so they can be any JSON value
        item = cast(  # cast-ok: the conformed copy has the item's keys
            ToolDiscoveryQueueItem, conform_columns(item, TOOL_COLUMNS)
        )
        tool_name = item.get("tool_name", "")
        if not tool_name:
            return
        if tool_name in self._seen_tool_names:
            verbose_proxy_logger.debug("ToolDiscoveryQueue: skipping already-seen tool %s", tool_name)
            return
        self._seen_tool_names.add(tool_name)
        self._pending.append(item)
        verbose_proxy_logger.debug(
            "ToolDiscoveryQueue: queued new tool %s (origin=%s)",
            tool_name,
            item.get("origin"),
        )

    def flush(self) -> List[ToolDiscoveryQueueItem]:
        """Return and clear all pending items. Resets seen-set so the next
        flush cycle can re-count the same tools."""
        items, self._pending = self._pending, []
        self._seen_tool_names.clear()
        return items
