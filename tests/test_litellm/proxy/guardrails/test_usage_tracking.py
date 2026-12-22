import json
from unittest.mock import AsyncMock, MagicMock

import pytest

from litellm.proxy.guardrails.usage_tracking import process_spend_logs_guardrail_usage


@pytest.mark.asyncio
async def test_guardrail_information_from_a_request_reaches_the_usage_tables_as_scalars():
    prisma = MagicMock()
    index = prisma.db.litellm_spendlogguardrailindex.create_many = AsyncMock()
    metrics = prisma.db.litellm_dailyguardrailmetrics.upsert = AsyncMock()
    information = [
        "not an entry",
        {"guardrail_id": {"marker": 1}, "guardrail_status": "success"},
        {"guardrail_name": "pii", "policy_id": {"marker": 1}, "guardrail_status": {"marker": 1}},
    ]

    await process_spend_logs_guardrail_usage(
        prisma_client=prisma,
        logs_to_process=[
            {
                "request_id": "req-1",
                "startTime": "2026-01-02T03:04:05+00:00",
                "metadata": json.dumps({"guardrail_information": information}),
            }
        ],
    )

    (row,) = index.call_args.kwargs["data"]
    assert (row["guardrail_id"], row["policy_id"]) == ("pii", None)
    metrics.assert_awaited_once()
    assert metrics.call_args.kwargs["where"] == {"guardrail_id_date": {"guardrail_id": "pii", "date": "2026-01-02"}}
