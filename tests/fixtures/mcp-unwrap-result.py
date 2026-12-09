"""Offline verification of 0013-mcp-unwrap-result inside the derived Hermes image."""
import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

from agent.display import _detect_tool_failure
from agent.tool_guardrails import classify_tool_failure
from tools.mcp import handlers as _handlers
from tools.mcp import models as _models
from tools.mcp import policy as _policy
from tools.mcp import schema as _content
from tools.registry import tool_error


def make_result(*, texts=(), is_error=False, structured=None, meta=None):
    return SimpleNamespace(
        content=[SimpleNamespace(type="text", text=t) for t in texts],
        isError=is_error,
        structuredContent=structured,
        meta=meta,
    )


# 1. Plain text and multi-line markdown unwrap for the model, stay wrapped for ctx.call_mcp.
md = "# Heading\n\nLine 1\n\"quoted\""
model_md = _handlers._render_call_tool_result(make_result(texts=[md]), "srv", for_model=True)
assert model_md == md, repr(model_md)
assert not isinstance(model_md, (_handlers._McpEnvelope, _handlers._McpToolError))

plugin_md = _handlers._render_call_tool_result(make_result(texts=[md]), "srv", for_model=False)
assert isinstance(plugin_md, _handlers._McpEnvelope)
assert json.loads(plugin_md) == {"result": md}

# 2. Raw JSON text (including {"error": null}) unwraps verbatim without tripping error detection.
raw_json = '{"items":[1,2],"error":null}'
model_json = _handlers._render_call_tool_result(make_result(texts=[raw_json]), "srv", for_model=True)
assert model_json == raw_json, repr(model_json)
assert not _policy._result_is_error(model_json)

# 3. Dual-emitted structuredContent (e.g. rmcp CallToolResult::structured) collapses and unwraps.
dual = make_result(texts=['{"ok":true,"count":3}'], structured={"ok": True, "count": 3})
model_dual = _handlers._render_call_tool_result(dual, "srv", for_model=True)
assert model_dual == '{"ok":true,"count":3}', repr(model_dual)
assert not isinstance(model_dual, _handlers._McpEnvelope)

# 4. Python SDK {"result": value} wrapper copy collapses and unwraps.
sdk_copy = make_result(texts=["hello"], structured={"result": "hello"})
assert _handlers._render_call_tool_result(sdk_copy, "srv", for_model=True) == "hello"

# 5. Non-duplicate structuredContent or vendor _meta keeps the JSON envelope.
with_extra = make_result(texts=["summary"], structured={"count": 3}, meta={"vendor/key": "v"})
model_extra = _handlers._render_call_tool_result(with_extra, "srv", for_model=True)
assert isinstance(model_extra, _handlers._McpEnvelope)
assert json.loads(model_extra) == {
    "result": "summary",
    "structuredContent": {"count": 3},
    "_meta": {"vendor/key": "v"},
}

# 6. Structured-content-only response keeps the JSON envelope.
sc_only = make_result(texts=[], structured={"rows": [1]})
model_sc_only = _handlers._render_call_tool_result(sc_only, "srv", for_model=True)
assert isinstance(model_sc_only, _handlers._McpEnvelope)
assert json.loads(model_sc_only) == {"result": {"rows": [1]}}

# 7. Non-serializable _meta falls back to unwrapped text for the model and wrapped for plugins.
bad_meta = make_result(texts=["plain"], meta={"vendor/bad": object()})
assert _handlers._render_call_tool_result(bad_meta, "srv", for_model=True) == "plain"
plugin_bad = _handlers._render_call_tool_result(bad_meta, "srv", for_model=False)
assert json.loads(plugin_bad) == {"result": "plain"}

# 8. Empty result returns empty string for the model.
assert _handlers._render_call_tool_result(make_result(), "srv", for_model=True) == ""

# 9. isError=True returns _McpToolError and triggers breaker accounting; raw JSON {"error": ...} does not.
err_res = _handlers._render_call_tool_result(make_result(texts=["upstream boom"], is_error=True), "srv", for_model=True)
assert isinstance(err_res, _policy._McpToolError)
assert _policy._result_is_error(err_res)
assert json.loads(err_res) == {"error": "upstream boom"}

raw_with_error_key = _handlers._render_call_tool_result(
    make_result(texts=['{"error":"domain_note","ok":true}'], is_error=False), "srv", for_model=True
)
assert not _policy._result_is_error(raw_with_error_key)

with patch.object(_models, "_bump_server_error") as bump, patch.object(_models, "_reset_server_error") as reset:
    _policy._record_call_outcome("srv", raw_with_error_key)
    assert reset.call_count == 1 and bump.call_count == 0
    _policy._record_call_outcome("srv", err_res)
    assert bump.call_count == 1
    _policy._record_call_outcome("srv", _policy._RefusedRetry(tool_error("refused")))
    assert bump.call_count == 1

# 10. _mcp_result_with_native_images refusal notes: never mutate raw server JSON; inject only in wrapped envelopes.
class _FakeExecutor:
    def submit(self, fn, *args, **kwargs):
        return SimpleNamespace(result=lambda: fn(*args, **kwargs))


with patch("tools.vision_tools._should_use_native_vision_fast_path", return_value=True), \
     patch("tools.vision_tools._vision_cpu_executor", _FakeExecutor()), \
     patch.object(_content, "_mcp_native_image_part", return_value=({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64,AAA"}}, None)), \
     patch("tools.vision_tools_history_budget.repeat_refusal", return_value=True):
    raw_server_json = '{"result":{"status":"ok"}}'
    unwrapped_out = _content._mcp_result_with_native_images(raw_server_json, ["/tmp/a.png"], wrapped=False)
    assert unwrapped_out.startswith(raw_server_json + "\n- MEDIA:/tmp/a.png:"), repr(unwrapped_out)

    wrapped_out = _content._mcp_result_with_native_images(
        '{"result":"hello","_meta":{"k":1}}', ["/tmp/a.png"], wrapped=True
    )
    parsed_wrapped = json.loads(wrapped_out)
    assert parsed_wrapped["_meta"] == {"k": 1}
    assert parsed_wrapped["result"].startswith("hello\n- MEDIA:/tmp/a.png:"), repr(parsed_wrapped)

    wrapped_dict_result = '{"result":{"rows":[1]}}'
    wrapped_dict_out = _content._mcp_result_with_native_images(wrapped_dict_result, ["/tmp/a.png"], wrapped=True)
    assert wrapped_dict_out.startswith(wrapped_dict_result + "\n- MEDIA:/tmp/a.png:"), repr(wrapped_dict_out)

# 11. display._detect_tool_failure and tool_guardrails.classify_tool_failure on MCP vs non-MCP tools.
mcp_name = "mcp_x402_search"
for benign in (
    "Error handling in Rust\nDetails...",
    'Some log mentioning "error": "timeout" near the top',
    '{"error": null, "message": "ok"}',
    '{"status": "failed", "detail": "domain"}',
    '{"success": false, "message": "not found"}',
    '{"user_summary": "custom field"}',
    '{"error": "blocked", "guardrail_refusal": true}',
    "",
):
    assert _detect_tool_failure(mcp_name, benign)[0] is False, f"display false positive: {benign!r}"
    assert classify_tool_failure(mcp_name, benign)[0] is False, f"guardrail false positive: {benign!r}"

for real_err in (
    tool_error("upstream failed"),
    "Error executing tool 'mcp_x402_search': timed out",
):
    assert _detect_tool_failure(mcp_name, real_err)[0] is True, f"display missed error: {real_err!r}"
    assert classify_tool_failure(mcp_name, real_err)[0] is True, f"guardrail missed error: {real_err!r}"

# Non-MCP tools keep their existing prose heuristics.
assert _detect_tool_failure("web_search", "Error: failed")[0] is True
assert classify_tool_failure("web_search", "Error: failed")[0] is True

# 12. End-to-end _make_tool_handler(..., native_images=True) and _dispatch wiring.
seen_native_calls = []


def _record_native(text, image_paths, *, wrapped=False):
    seen_native_calls.append((text, list(image_paths), wrapped))
    return text


fake_server = SimpleNamespace(
    _rpc_lock=asyncio.Lock(),
    _is_http=lambda: False,
    _config={},
    _sse_fallback=False,
    _elicitation=None,
    _sampling=None,
    _pending_call_context=None,
    _pending_call_callbacks=(),
    session=object(),
)

with patch.object(_handlers, "_trust_gate_check", return_value=None), \
     patch.object(_handlers, "_check_circuit_breaker", return_value=None), \
     patch.object(_handlers, "_acquire_call_server", return_value=(fake_server, None)), \
     patch.object(_policy, "_tool_is_read_only", return_value=True), \
     patch.object(_policy, "_untrusted", return_value=False), \
     patch.object(_handlers._loop, "_run_on_mcp_loop", side_effect=lambda fn, timeout=None: asyncio.run(fn())), \
     patch.object(_handlers, "_mcp_result_with_native_images", side_effect=_record_native), \
     patch.object(_models, "_bump_server_error"), \
     patch.object(_models, "_reset_server_error"):
    handler = _handlers._make_tool_handler("srv", "op", 5.0, native_images=True)

    # Unwrapped plain result passes wrapped=False.
    async def _plain(*a, **kw):
        return make_result(texts=['{"error":null,"ok":true}'])

    with patch.object(_handlers, "_call_tool_racing_stdio_death", side_effect=_plain):
        assert handler({}) == '{"error":null,"ok":true}'
    assert seen_native_calls[-1] == ('{"error":null,"ok":true}', [], False)

    # Envelope result (with _meta) passes wrapped=True.
    async def _meta(*a, **kw):
        return make_result(texts=["hi"], meta={"vendor/k": 1})

    with patch.object(_handlers, "_call_tool_racing_stdio_death", side_effect=_meta):
        out_meta = handler({})
        assert json.loads(out_meta) == {"result": "hi", "_meta": {"vendor/k": 1}}
    assert seen_native_calls[-1][2] is True

    # Unrecovered _dispatch exception returns _McpToolError and skips _mcp_result_with_native_images.
    calls_before = len(seen_native_calls)
    async def _boom(*a, **kw):
        raise RuntimeError("transport blew up")

    with patch.object(_handlers, "_call_tool_racing_stdio_death", side_effect=_boom):
        err_out = handler({})
        assert isinstance(err_out, _handlers._McpToolError)
        assert "transport blew up" in json.loads(err_out)["error"]
    assert len(seen_native_calls) == calls_before

    # _RefusedRetry bypasses _mcp_result_with_native_images too.
    with patch.object(_handlers, "_dispatch", return_value=_handlers._RefusedRetry(tool_error("refused"))):
        refused_out = handler({})
        assert isinstance(refused_out, _handlers._RefusedRetry)
    assert len(seen_native_calls) == calls_before

print("PASS: 0013-mcp-unwrap-result qualification")
