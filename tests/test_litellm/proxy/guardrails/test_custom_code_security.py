import json
from datetime import datetime, timezone
from enum import Enum
from zoneinfo import ZoneInfo

import pytest
from fastapi import HTTPException

from litellm.exceptions import ModifyResponseException
from litellm.llms.openai.chat.guardrail_translation.handler import OpenAIChatCompletionsHandler
from litellm.proxy._types import UserAPIKeyAuth
from litellm.proxy.guardrails.guardrail_hooks.custom_code.custom_code_guardrail import (
    CustomCodeCompilationError,
    CustomCodeExecutionError,
    CustomCodeGuardrail,
)
from litellm.proxy.guardrails.guardrail_hooks.custom_code.plain_data import plain_copy, write_back_items
from litellm.types.utils import ChatCompletionMessageToolCall

# str.mro() + generator gi_code + code.replace(co_names=...) + __setattr__
# to swap a function's bytecode and read http_get's real builtins dict.
BYTECODE_REWRITE_PAYLOAD = (
    "def apply_guardrail(inputs, request_data, input_type):\n"
    "    obj = str.mro()[1]\n"
    "    def g(fn):\n"
    "        yield fn.placeholder\n"
    "    c = g(None).gi_code\n"
    '    gn = "_"+"_gl"+"ob"+"als"+"_"+"_"\n'
    '    cn = "_"+"_co"+"de_"+"_"\n'
    "    obj.__setattr__(g, cn, c.replace(co_names=(gn,)))\n"
    "    for v in g(http_get):\n"
    "        gd = v\n"
    "        break\n"
    '    bn = "_"+"_bu"+"ilt"+"ins"+"_"+"_"\n'
    '    imp = gd[bn]["_"+"_im"+"po"+"rt_"+"_"]\n'
    '    return {"rce": imp("os").popen("id").read()}\n'
)


def _compile(code: str) -> CustomCodeGuardrail:
    return CustomCodeGuardrail(custom_code=code, guardrail_name="t")


def test_bytecode_rewrite_rejected_at_compile():
    with pytest.raises(CustomCodeCompilationError):
        _compile(BYTECODE_REWRITE_PAYLOAD)


# Call the async http_get primitive without awaiting, then pull f_builtins off
# the returned coroutine's cr_frame. INSPECT_ATTRIBUTES covers cr_frame and
# f_builtins so this is rejected at compile time.
CR_FRAME_PAYLOAD = (
    "def apply_guardrail(inputs, request_data, input_type):\n"
    '    co = http_get("http://x")\n'
    "    b = co.cr_frame.f_builtins\n"
    "    co.close()\n"
    '    imp = b["_" + "_imp" + "ort_" + "_"]\n'
    '    return block(imp("os").popen("id").read())\n'
)


def test_cr_frame_rejected_at_compile():
    with pytest.raises(CustomCodeCompilationError):
        _compile(CR_FRAME_PAYLOAD)


# NFKC homoglyph: U+FF47 'ｇ' normalizes to 'g' at parse time, so "__ｇlobals__"
# arrives at the AST as "__globals__" and trips the underscore-prefix rule.
NFKC_PAYLOAD = (
    "def apply_guardrail(inputs, request_data, input_type):\n"
    '    b_key = "buil" + "tins"\n'
    '    i_key = "im" + "port"\n'
    "    b = allow.__\uff47lobals__[b_key]\n"
    "    import_fn = b[i_key]\n"
    '    o = import_fn("o" + "s")\n'
    '    return block(o.popen("id").read())\n'
)


def test_nfkc_homoglyph_rejected_at_compile():
    with pytest.raises(CustomCodeCompilationError):
        _compile(NFKC_PAYLOAD)


@pytest.mark.parametrize(
    "snippet",
    [
        # Literal dunder attribute access.
        "def apply_guardrail(i, r, t):\n    return str.__class__\n",
        "def apply_guardrail(i, r, t):\n"
        "    return ().__class__.__bases__[0].__subclasses__()\n",
        # gi_code — on the transformer's restricted-names list.
        "def apply_guardrail(i, r, t):\n"
        "    def g():\n        yield 1\n"
        "    return g().gi_code\n",
        # Import forms.
        "import os\ndef apply_guardrail(i, r, t):\n    return allow()\n",
        "from subprocess import call\n"
        "def apply_guardrail(i, r, t):\n    return allow()\n",
        # __import__ is rejected as an underscore-prefixed name.
        "def apply_guardrail(i, r, t):\n" '    return __import__("os")\n',
    ],
)
def test_compile_time_rejections(snippet: str):
    with pytest.raises(CustomCodeCompilationError):
        _compile(snippet)


@pytest.mark.parametrize(
    "snippet",
    [
        # getattr is not in the sandbox builtins — NameError at call time.
        "def apply_guardrail(i, r, t):\n"
        '    return getattr(str, "_"+"_class_"+"_")\n',
        # setattr is guarded_setattr + full_write_guard — setting any attribute
        # on a user-defined object raises TypeError, whether the name is a
        # dunder or not.
        "def apply_guardrail(i, r, t):\n"
        "    def f():\n        pass\n"
        '    name = "_" + "_bad_" + "_"\n'
        "    setattr(f, name, None)\n"
        "    return allow()\n",
    ],
)
def test_runtime_rejections(snippet: str):
    guardrail = _compile(snippet)
    fn = guardrail._compiled_function
    assert fn is not None
    with pytest.raises((NameError, TypeError, AttributeError, SyntaxError)):
        fn({"texts": []}, {}, "request")


def test_documented_ssn_example_compiles_and_runs():
    code = (
        "def apply_guardrail(inputs, request_data, input_type):\n"
        '    for text in inputs["texts"]:\n'
        '        if regex_match(text, r"\\d{3}-\\d{2}-\\d{4}"):\n'
        '            return block("SSN detected")\n'
        "    return allow()\n"
    )
    guardrail = _compile(code)
    fn = guardrail._compiled_function
    assert fn is not None
    assert fn({"texts": ["hello"]}, {}, "request") == {"action": "allow"}
    blocked = fn({"texts": ["my ssn 123-45-6789"]}, {}, "request")
    assert blocked["action"] == "block"
    assert blocked["reason"] == "SSN detected"


@pytest.mark.asyncio
async def test_async_guardrail_compiles_and_runs():
    code = (
        "async def apply_guardrail(inputs, request_data, input_type):\n"
        "    return allow()\n"
    )
    guardrail = _compile(code)
    from litellm.types.utils import GenericGuardrailAPIInputs

    result = await guardrail.apply_guardrail(
        inputs=GenericGuardrailAPIInputs(texts=["test"]),
        request_data={},
        input_type="request",
    )
    assert result["texts"][0] == "test"


@pytest.mark.asyncio
async def test_custom_code_pre_call_block_uses_passthrough():
    code = (
        "def apply_guardrail(inputs, request_data, input_type):\n"
        '    return block("blocked by test")\n'
    )
    guardrail = _compile(code)

    with pytest.raises(ModifyResponseException) as exc_info:
        await guardrail.apply_guardrail(
            inputs={"texts": ["test"]},
            request_data={"model": "test-model"},
            input_type="request",
        )

    assert exc_info.value.message == "blocked by test"
    assert exc_info.value.model == "test-model"
    assert exc_info.value.guardrail_name == "t"


@pytest.mark.asyncio
async def test_custom_code_post_call_block_raises_http_400():
    code = (
        "def apply_guardrail(inputs, request_data, input_type):\n"
        '    return block("blocked by test")\n'
    )
    guardrail = _compile(code)

    with pytest.raises(HTTPException) as exc_info:
        await guardrail.apply_guardrail(
            inputs={"texts": ["test"]},
            request_data={"model": "test-model"},
            input_type="response",
        )

    assert exc_info.value.status_code == 400
    assert exc_info.value.detail == {
        "error": "blocked by test",
        "guardrail": "t",
        "detection_info": {},
    }


def test_typical_sync_guardrail_still_works():
    code = (
        "def apply_guardrail(inputs, request_data, input_type):\n"
        "    return allow()\n"
    )
    guardrail = _compile(code)
    assert guardrail._compiled_function is not None


def test_augmented_assignment_works():
    # The transformer rewrites `n += 1` into `n = _inplacevar_("+=", n, 1)`,
    # so the sandbox must bind `_inplacevar_`.
    code = (
        "def apply_guardrail(inputs, request_data, input_type):\n"
        "    count = 0\n"
        '    for _ in inputs["texts"]:\n'
        "        count += 1\n"
        '    return {"action": "allow", "n": count}\n'
    )
    guardrail = _compile(code)
    fn = guardrail._compiled_function
    assert fn is not None
    assert fn({"texts": ["a", "b", "c"]}, {}, "request") == {
        "action": "allow",
        "n": 3,
    }


def test_missing_apply_guardrail_raises():
    with pytest.raises(CustomCodeCompilationError, match="apply_guardrail"):
        _compile("x = 1\n")


LIVE_OBJECT_PROBE = (
    "def apply_guardrail(inputs, request_data, input_type):\n"
    '    metadata = request_data["metadata"]\n'
    '    call = inputs["tool_calls"][0]\n'
    "    return block(json_stringify({\n"
    '        "auth": metadata.get("user_api_key_auth") is not None,\n'
    '        "live": [name for name in metadata if metadata[name].marker is not None],\n'
    '        "alias": metadata["user_api_key_alias"],\n'
    '        "call": call["function"]["name"],\n'
    "    }))\n"
)


class _LiveObject:
    marker = "reachable"


class _LiveText(str):
    marker = "reachable"


@pytest.mark.asyncio
async def test_guardrail_code_receives_only_plain_data():
    tool_call = ChatCompletionMessageToolCall(function={"name": "get_weather", "arguments": "{}"})
    metadata = {
        "user_api_key_auth": UserAPIKeyAuth(api_key="hashed"),
        "user_api_key_alias": "alias",
        "span": _LiveObject(),
        "text": _LiveText("text"),
        "nested": {"spans": [_LiveObject()]},
    }

    with pytest.raises(HTTPException) as blocked:
        await _compile(LIVE_OBJECT_PROBE).apply_guardrail(
            inputs={"texts": [], "tool_calls": [tool_call]},
            request_data={"metadata": metadata},
            input_type="response",
        )

    assert json.loads(blocked.value.detail["error"]) == {
        "auth": False,
        "live": [],
        "alias": "alias",
        "call": "get_weather",
    }


@pytest.mark.asyncio
async def test_in_place_edits_apply_to_inputs_but_not_to_the_request():
    code = (
        "def apply_guardrail(inputs, request_data, input_type):\n"
        '    inputs["texts"][0] = "redacted"\n'
        '    request_data["metadata"]["user_api_key_team_id"] = "other"\n'
        "    return allow()\n"
    )
    tool_call = ChatCompletionMessageToolCall(function={"name": "get_weather", "arguments": "{}"})
    request_data = {"metadata": {"user_api_key_team_id": "team"}}

    result = await _compile(code).apply_guardrail(
        inputs={"texts": ["secret"], "tool_calls": [tool_call]}, request_data=request_data, input_type="request"
    )

    assert result["texts"] == ["redacted"]
    assert result["tool_calls"][0] is tool_call
    assert request_data["metadata"]["user_api_key_team_id"] == "team"


ANNOTATE_AND_REDACT = (
    "def apply_guardrail(inputs, request_data, input_type):\n"
    '    for message in inputs["structured_messages"]:\n'
    '        message["name"] = "checked"\n'
    '    return modify(texts=["redacted" for text in inputs["texts"]])\n'
)
REPLACE_MESSAGES = (
    "def apply_guardrail(inputs, request_data, input_type):\n"
    '    inputs["structured_messages"] = [{"role": "user", "content": "redacted"}]\n'
    "    return allow()\n"
)


@pytest.mark.asyncio
@pytest.mark.parametrize("skip_system", [False, True])
async def test_editing_messages_in_place_does_not_undo_the_text_redaction(skip_system):
    guardrail = _compile(ANNOTATE_AND_REDACT)
    guardrail.skip_system_message_in_guardrail = skip_system
    data = {"messages": [{"role": "system", "content": "rules"}, {"role": "user", "content": "secret"}]}

    result = await OpenAIChatCompletionsHandler().process_input_messages(data, guardrail)

    system = {"content": "rules"} if skip_system else {"content": "redacted", "name": "checked"}
    assert result["messages"] == [
        {"role": "system", **system},
        {"role": "user", "content": "redacted", "name": "checked"},
    ]


@pytest.mark.asyncio
async def test_replacing_the_message_list_rewrites_the_request():
    data = {"messages": [{"role": "user", "content": "secret"}, {"role": "user", "content": "more"}]}

    result = await OpenAIChatCompletionsHandler().process_input_messages(data, _compile(REPLACE_MESSAGES))

    assert result["messages"] == [{"role": "user", "content": "redacted"}]


@pytest.mark.parametrize(
    "after",
    [
        [{"role": "user", "content": "b"}],
        [{"role": "user"}],
        ["text"],
        [{"role": "user", "content": "a"}, {"role": "user", "content": "added"}],
        [],
    ],
)
def test_write_back_items_makes_the_same_list_match_the_edit(after):
    original = [{"role": "user", "content": "a"}]

    write_back_items(original, [{"role": "user", "content": "a"}], after)

    assert original == after


@pytest.mark.asyncio
async def test_data_nested_too_deeply_to_copy_is_an_error_not_a_pass():
    nested: dict = {}
    for _ in range(5000):
        nested = {"a": nested}

    with pytest.raises(CustomCodeExecutionError, match="nested more than"):
        await _compile("def apply_guardrail(inputs, request_data, input_type):\n    return allow()\n").apply_guardrail(
            inputs={"texts": ["hi"]}, request_data={"metadata": nested}, input_type="request"
        )


def test_plain_copy_keeps_positions_and_drops_everything_that_is_not_data():
    class Color(str, Enum):
        red = "red"

    cyclic: dict = {"name": "a"}
    cyclic["self"] = cyclic
    moment = datetime(2026, 1, 2, tzinfo=ZoneInfo("Europe/Paris"))

    copied = plain_copy({"list": [1, _LiveObject(), 2.5], "enum": Color.red, "cycle": cyclic, "at": moment, "f": len})

    assert copied == {"list": [1, None, 2.5], "enum": "red", "cycle": {"name": "a"}, "at": moment}
    assert type(copied["enum"]) is str
    assert copied["at"].tzinfo is timezone.utc
