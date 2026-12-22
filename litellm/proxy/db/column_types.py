"""
Scalar columns of the tables spend tracking writes to, and the one function that makes a row fit them.

Prisma reads a dict in a scalar position as query structure, and the values in these rows can come from the
request body, so a row has to pass through ``conform_columns`` before it reaches a write.
"""

import sys
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from types import MappingProxyType
from typing import Final, Literal

from typing_extensions import assert_never

ColumnType = Literal["String", "Int", "BigInt", "Float", "DateTime"]


@dataclass(frozen=True, slots=True)
class Column:
    type: ColumnType
    nullable: bool = False


_TEXT: Final = Column("String")
_OPTIONAL_TEXT: Final = Column("String", nullable=True)
_INT: Final = Column("Int")
_BIGINT: Final = Column("BigInt")
_FLOAT: Final = Column("Float")
_DATETIME: Final = Column("DateTime")

SPEND_LOG_COLUMNS: Final[Mapping[str, Column]] = MappingProxyType(
    {
        "request_id": _TEXT,
        "call_type": _TEXT,
        "api_key": _TEXT,
        "spend": _FLOAT,
        "total_tokens": _INT,
        "prompt_tokens": _INT,
        "completion_tokens": _INT,
        "startTime": _DATETIME,
        "endTime": _DATETIME,
        "request_duration_ms": Column("Int", nullable=True),
        "completionStartTime": Column("DateTime", nullable=True),
        "model": _TEXT,
        "model_id": _OPTIONAL_TEXT,
        "model_group": _OPTIONAL_TEXT,
        "custom_llm_provider": _OPTIONAL_TEXT,
        "api_base": _OPTIONAL_TEXT,
        "user": _OPTIONAL_TEXT,
        "cache_hit": _OPTIONAL_TEXT,
        "cache_key": _OPTIONAL_TEXT,
        "team_id": _OPTIONAL_TEXT,
        "organization_id": _OPTIONAL_TEXT,
        "end_user": _OPTIONAL_TEXT,
        "requester_ip_address": _OPTIONAL_TEXT,
        "session_id": _OPTIONAL_TEXT,
        "status": _OPTIONAL_TEXT,
        "mcp_namespaced_tool_name": _OPTIONAL_TEXT,
        "agent_id": _OPTIONAL_TEXT,
    }
)

DAILY_SPEND_COLUMNS: Final[Mapping[str, Column]] = MappingProxyType(
    {
        "user_id": _OPTIONAL_TEXT,
        "team_id": _OPTIONAL_TEXT,
        "organization_id": _OPTIONAL_TEXT,
        "end_user_id": _OPTIONAL_TEXT,
        "agent_id": _OPTIONAL_TEXT,
        "tag": _OPTIONAL_TEXT,
        "request_id": _OPTIONAL_TEXT,
        "date": _TEXT,
        "api_key": _TEXT,
        "model": _OPTIONAL_TEXT,
        "model_group": _OPTIONAL_TEXT,
        "custom_llm_provider": _OPTIONAL_TEXT,
        "mcp_namespaced_tool_name": _OPTIONAL_TEXT,
        "endpoint": _OPTIONAL_TEXT,
        "prompt_tokens": _BIGINT,
        "completion_tokens": _BIGINT,
        "cache_read_input_tokens": _BIGINT,
        "cache_creation_input_tokens": _BIGINT,
        "compression_saved_tokens": _BIGINT,
        "compression_savings_spend": _FLOAT,
        "prompt_caching_savings_spend": _FLOAT,
        "spend": _FLOAT,
        "api_requests": _BIGINT,
        "successful_requests": _BIGINT,
        "failed_requests": _BIGINT,
    }
)

TOOL_COLUMNS: Final[Mapping[str, Column]] = MappingProxyType(
    {
        "tool_name": _TEXT,
        "origin": _OPTIONAL_TEXT,
        "created_by": _OPTIONAL_TEXT,
        "key_hash": _OPTIONAL_TEXT,
        "team_id": _OPTIONAL_TEXT,
        "key_alias": _OPTIONAL_TEXT,
        "user_agent": _OPTIONAL_TEXT,
    }
)

GUARDRAIL_USAGE_COLUMNS: Final[Mapping[str, Column]] = MappingProxyType(
    {
        "guardrail_id": _OPTIONAL_TEXT,
        "guardrail_name": _OPTIONAL_TEXT,
        "guardrail_status": _OPTIONAL_TEXT,
        "policy_id": _OPTIONAL_TEXT,
    }
)

_EPOCH: Final = datetime(1970, 1, 1, tzinfo=timezone.utc)


def _as_text(value: object) -> str | None:
    if isinstance(value, str):
        return value
    return str(value) if isinstance(value, (int, float)) else None


def _as_integer(value: object, bits: int) -> int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if isinstance(value, float) and not value.is_integer():
        return None
    limit: Final = 1 << (bits - 1)
    return int(value) if -limit <= value < limit else None


def _as_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value if -sys.float_info.max <= value <= sys.float_info.max else None


def _as_datetime(value: object) -> datetime | str | None:
    if isinstance(value, datetime):
        return value
    if not isinstance(value, str):
        return None
    try:
        datetime.fromisoformat(value)
    except ValueError:
        return None
    return value


def _conform(value: object, column: Column) -> str | float | datetime | None:
    match column.type:
        case "String":
            text: Final = _as_text(value)
            return "" if text is None and not column.nullable else text
        case "Int" | "BigInt":
            integer: Final = _as_integer(value, 32 if column.type == "Int" else 64)
            return 0 if integer is None and not column.nullable else integer
        case "Float":
            number: Final = _as_float(value)
            return 0.0 if number is None and not column.nullable else number
        case "DateTime":
            moment: Final = _as_datetime(value)
            return _EPOCH if moment is None and not column.nullable else moment
        case _:
            assert_never(column.type)


def conform_columns(row: Mapping[str, object], columns: Mapping[str, Column]) -> Mapping[str, object]:
    """
    ``row`` with every value that does not fit its scalar column replaced by its text, or the column's empty value.

    Columns missing from ``columns``, such as the JSON ones, pass through.
    """
    replaced: Final = {
        name: fitted
        for name, column in columns.items()
        if name in row and (fitted := _conform(row[name], column)) is not row[name]
    }
    return {**row, **replaced} if replaced else row
