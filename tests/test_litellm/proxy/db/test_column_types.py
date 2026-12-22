import re
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path
from typing import Final

import pytest

import litellm
from litellm.proxy.db.column_types import (
    DAILY_SPEND_COLUMNS,
    GUARDRAIL_USAGE_COLUMNS,
    SPEND_LOG_COLUMNS,
    TOOL_COLUMNS,
    Column,
    conform_columns,
)

SCHEMA: Final = (Path(litellm.__file__).parent / "proxy" / "schema.prisma").read_text(encoding="utf-8")
SCALAR_FIELD: Final = re.compile(r"^\s*(\w+)\s+(String|Int|BigInt|Float|DateTime|Boolean)(\?)?(?=\s|$)", re.MULTILINE)
DATABASE_FILLED: Final = frozenset({"id", "created_at", "updated_at"})
DAILY_TABLES: Final = ("User", "Team", "Organization", "EndUser", "Agent", "Tag")
CONTAINERS: Final = ({"marker": 1}, {}, [{"marker": 1}], [], ("a",), {"a"})


def _schema_columns(model: str) -> Mapping[str, Column]:
    block = re.search(rf"^model {model} \{{(.*?)^\}}", SCHEMA, re.MULTILINE | re.DOTALL)
    assert block is not None
    return {
        name: Column(kind, nullable=optional == "?")
        for name, kind, optional in SCALAR_FIELD.findall(block.group(1))
        if name not in DATABASE_FILLED
    }


def test_spend_log_columns_match_the_schema():
    assert dict(SPEND_LOG_COLUMNS) == _schema_columns("LiteLLM_SpendLogs")


def test_daily_spend_columns_match_every_daily_table():
    tables = [_schema_columns(f"LiteLLM_Daily{name}Spend") for name in DAILY_TABLES]
    assert dict(DAILY_SPEND_COLUMNS) == {name: column for table in tables for name, column in table.items()}


def test_tool_columns_match_the_schema():
    schema = _schema_columns("LiteLLM_ToolTable")
    assert dict(TOOL_COLUMNS) == {name: schema[name] for name in TOOL_COLUMNS}


@pytest.mark.parametrize("value", CONTAINERS)
@pytest.mark.parametrize(
    "columns", [SPEND_LOG_COLUMNS, DAILY_SPEND_COLUMNS, TOOL_COLUMNS, GUARDRAIL_USAGE_COLUMNS]
)
def test_no_scalar_column_keeps_a_container(columns: Mapping[str, Column], value: object):
    conformed = conform_columns({name: value for name in columns}, columns)

    assert conformed.keys() == columns.keys()
    for name, column in columns.items():
        assert isinstance(conformed[name], (str, int, float, datetime)) or (column.nullable and conformed[name] is None)


@pytest.mark.parametrize(
    "column, value, expected",
    [
        (Column("String"), "text", "text"),
        (Column("String"), 7, "7"),
        (Column("String"), None, ""),
        (Column("String", nullable=True), None, None),
        (Column("String", nullable=True), object(), None),
        (Column("Int"), 12, 12),
        (Column("Int"), 12.0, 12),
        (Column("Int"), 12.5, 0),
        (Column("Int"), True, 0),
        (Column("Int"), "12", 0),
        (Column("Int"), 2**31 - 1, 2**31 - 1),
        (Column("Int"), 2**31, 0),
        (Column("Int", nullable=True), 2**31, None),
        (Column("BigInt"), 2**31, 2**31),
        (Column("BigInt"), 2**63, 0),
        (Column("Float"), 0.25, 0.25),
        (Column("Float"), 3, 3),
        (Column("Float"), float("nan"), 0.0),
        (Column("Float"), float("inf"), 0.0),
        (Column("Float"), 10**400, 0.0),
        (Column("Float"), "0.25", 0.0),
        (Column("DateTime"), "2026-01-02T03:04:05+00:00", "2026-01-02T03:04:05+00:00"),
        (Column("DateTime"), "yesterday", datetime(1970, 1, 1, tzinfo=timezone.utc)),
        (Column("DateTime", nullable=True), "yesterday", None),
    ],
)
def test_a_value_is_kept_only_when_it_fits_the_column(column: Column, value: object, expected: object):
    conformed = conform_columns({"c": value}, {"c": column})["c"]

    assert conformed == expected
    assert type(conformed) is type(expected)


def test_json_and_unknown_columns_pass_through_and_the_input_row_is_untouched():
    row = {"agent_id": {"marker": 1}, "messages": [{"role": "user"}], "response": {"a": 1}}

    assert conform_columns(row, SPEND_LOG_COLUMNS) == {**row, "agent_id": None}
    assert row["agent_id"] == {"marker": 1}
