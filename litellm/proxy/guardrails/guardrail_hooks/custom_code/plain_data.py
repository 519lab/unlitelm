"""
Plain-data copies for sandboxed guardrail code.

The sandbox blocks underscore names, but a live object's public attributes still lead back into the proxy, so
guardrail code only ever receives builtin scalars, dicts and lists that it does not share with the request.
"""

from collections.abc import Mapping, Sequence
from datetime import datetime, timezone
from enum import Enum
from typing import Final

from pydantic import BaseModel

from litellm.constants import DEFAULT_MAX_RECURSE_DEPTH


class _Omitted:
    __slots__ = ()


_OMITTED: Final = _Omitted()


def _plain_scalar(value: object) -> object:
    raw: Final[object] = value.value if isinstance(value, Enum) else value
    if raw is None or isinstance(raw, bool):
        return raw
    # The unbound base-class calls turn a subclass instance into the exact builtin.
    if isinstance(raw, str):
        return str.__str__(raw)
    if isinstance(raw, int):
        return int.__int__(raw)
    if isinstance(raw, float):
        return float.__float__(raw)
    if type(raw) is datetime:
        return raw if raw.tzinfo is None else raw.astimezone(timezone.utc)
    return _OMITTED


def _plain_copy(value: object, *, dump_models: bool, parents: frozenset[int]) -> object:
    if id(value) in parents:
        return _OMITTED
    if len(parents) > DEFAULT_MAX_RECURSE_DEPTH:
        # Raising blocks the request; leaving the value out would hide it from the guardrail
        raise ValueError(f"guardrail data is nested more than {DEFAULT_MAX_RECURSE_DEPTH} levels deep")
    inside: Final = parents | {id(value)}
    if isinstance(value, BaseModel):
        return _plain_copy(value.model_dump(), dump_models=dump_models, parents=inside) if dump_models else _OMITTED
    if isinstance(value, Mapping):
        pairs: Final = (
            (_plain_scalar(key), _plain_copy(item, dump_models=dump_models, parents=inside))
            for key, item in value.items()
        )
        return {key: item for key, item in pairs if key is not _OMITTED and item is not _OMITTED}
    if isinstance(value, (list, tuple)):
        items: Final = (_plain_copy(item, dump_models=dump_models, parents=inside) for item in value)
        return [None if item is _OMITTED else item for item in items]
    return _plain_scalar(value)


def plain_copy(value: object, *, dump_models: bool = False) -> object:
    """
    Copy of ``value`` built only from builtin scalars, dicts and lists.

    Anything else is left out of a dict and becomes ``None`` in a list, so list positions hold. Pydantic models
    count as anything else unless ``dump_models`` is set, because a dump can expose fields the caller never meant
    to share.
    """
    copied: Final = _plain_copy(value, dump_models=dump_models, parents=frozenset())
    return None if copied is _OMITTED else copied


def plain_fields(fields: Mapping[str, object], *, dump_models: bool = False) -> Mapping[str, object]:
    copied: Final = _plain_copy(fields, dump_models=dump_models, parents=frozenset())
    return copied if isinstance(copied, dict) else {}


def write_back_items(original: list[object], before: Sequence[object], after: Sequence[object]) -> None:
    """
    Apply the difference between two plain copies of ``original`` to ``original`` itself.

    Request handlers read a new message list as a full rewrite and then skip the guardrail's text changes, so edits
    made in place have to stay in the same list and, where possible, the same dicts.
    """
    if len(before) != len(after):
        original[:] = after
        return
    for index, (old, new) in enumerate(zip(before, after)):
        if new == old:
            continue
        item = original[index]
        if not (isinstance(item, dict) and isinstance(old, dict) and isinstance(new, dict)):
            original[index] = new
            continue
        item.update({key: value for key, value in new.items() if key not in old or value != old[key]})
        for key in old.keys() - new.keys():
            item.pop(key, None)
