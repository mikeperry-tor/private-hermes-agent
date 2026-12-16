"""Offline image-build checks for 0017-pre-tool-call-fail-closed and 0018-cron-smart-approval."""

import os
from types import SimpleNamespace
from unittest.mock import patch

from agent.agent_runtime_helpers import _pre_tool_block_message
from agent.tool_executor import _pre_tool_block
from approval import context as approval_ctx
from approval import gate, smart
from cron.scheduler import _CronRunScope
from tools.calls import CallIds, _pre_dispatch_guards


def _fake_llm_response(text: str):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=text), finish_reason="stop")])


def check_pre_tool_call_fail_closed():
    sentinel = "private-dispatch-sentinel"
    with patch("hermes_cli.plugins._dispatch_pre_tool_call_hooks", side_effect=RuntimeError(sentinel)):
        args, blocked = _pre_dispatch_guards("terminal", {"command": "ls"}, False, CallIds(), [])
        assert args == {"command": "ls"}
        assert blocked is not None and blocked[1] == "plugin_block"
        assert "BLOCKED" in blocked[2] and "RuntimeError" in blocked[2] and sentinel not in blocked[2], blocked

        ref = SimpleNamespace(name="terminal", args={"command": "ls"}, task_id="t1", call_id="c1", trace=[])
        agent = SimpleNamespace(session_id="s1", _current_turn_id="", _current_api_request_id="")
        block_msg, out_args = _pre_tool_block(agent, ref)
        assert block_msg and "BLOCKED" in block_msg and "RuntimeError" in block_msg and sentinel not in block_msg
        assert out_args == {"command": "ls"}

        block_msg2, out_args2 = _pre_tool_block_message(agent, "terminal", {"command": "ls"}, "t1", "c1", [])
        assert block_msg2 and "BLOCKED" in block_msg2 and "RuntimeError" in block_msg2 and sentinel not in block_msg2
        assert out_args2 == {"command": "ls"}


def check_cron_smart_and_always_llm():
    def _cfg(mode: str, *, policy: str = "", cron_policy: str = ""):
        return {
            "mode": "manual",
            "cron_mode": mode,
            "single_query_mode": "deny",
            "unattended_mode": "deny",
            "smart_policy": policy,
            "cron_smart_policy": cron_policy,
            "deny": [],
            "denial_breaker_threshold": 3,
        }

    with patch.dict(os.environ, {"HERMES_CRON_SESSION": "1"}, clear=False), \
         patch.object(gate, "_is_single_query_approval_context", return_value=False), \
         patch.object(gate, "_is_unattended_platform_approval_context", return_value=False), \
         patch.object(gate, "_is_unattended_turn_approval_context", return_value=False), \
         patch.object(gate, "_is_interactive_cli", return_value=False), \
         patch.object(gate, "_is_gateway_approval_context", return_value=False), \
         patch.object(gate, "_yolo_active", return_value=False):
        tok = approval_ctx.set_current_session_key("cron:build-check:1")
        try:
            with patch.object(approval_ctx, "_get_approval_config", return_value=_cfg("smart")):
                with patch.object(gate, "_smart_verdict", return_value="approve") as mock_v:
                    res = gate.check_execute_code_guard("print(1)", "ssh")
                    assert res["approved"] is True and mock_v.call_count == 1, res
                with patch.object(gate, "_smart_verdict", return_value="escalate"):
                    res = gate.check_execute_code_guard("print(1)", "ssh")
                    assert res["approved"] is False and res.get("smart_denied") is True, res
                with patch.object(gate, "_smart_verdict") as mock_v:
                    res = gate._run_approval_gate(
                        pattern_key="ssh_config_write", description="SSH config write",
                        display_target="<write to ~/.ssh/config>", autoapprove_log_prefix="test",
                    )
                    assert res["approved"] is False and mock_v.call_count == 0, res

            with patch.object(approval_ctx, "_get_approval_config", return_value=_cfg("always_llm")), \
                 patch.object(gate, "_command_matches_permanent_allowlist", return_value=True):
                with patch.object(gate, "_smart_verdict", return_value="deny") as mock_v:
                    res = gate.check_all_command_guards("python3 poc.py", "ssh")
                    assert res["approved"] is False and mock_v.call_count == 1, res
        finally:
            approval_ctx.reset_current_session_key(tok)
            gate._reset_denials("cron:build-check:1")


def check_cron_policy_and_scope():
    captured = {}

    def _fake_call_llm(**kwargs):
        captured["messages"] = kwargs["messages"]
        return _fake_llm_response("DENY")

    scope = _CronRunScope({"id": "job-1", "name": "sec-intake", "prompt": "Deduplicate intake reports"}, "job-1", "exec-1", None)
    scope.enter()
    try:
        assert approval_ctx.get_current_session_key() == scope.task_id
        assert approval_ctx.get_cron_job_context() == ("sec-intake", "Deduplicate intake reports")
        with patch.object(approval_ctx, "_get_approval_config", return_value={
            "smart_policy": "INTERACTIVE_RULE",
            "cron_smart_policy": "NEVER_RUN_POCS_RULE",
        }), \
             patch("agent.auxiliary_client.call_llm", side_effect=_fake_call_llm), \
             patch("agent.auxiliary_client._get_task_timeout", return_value=30), \
             patch.object(smart, "_verdict_reasoning", return_value={"enabled": False}):
            assert smart._smart_approve("python3 /tmp/poc.py", "cron always_llm review") == "deny"
            assert "NEVER_RUN_POCS_RULE" in captured["messages"][0]["content"]
            assert "INTERACTIVE_RULE" not in captured["messages"][0]["content"]
            assert "<cron_job_task>" in captured["messages"][1]["content"]

        # Unreadable policy fails closed to escalate in cron.
        failed = approval_ctx.FailedConfigRead({"cron_smart_policy": ""}, error=RuntimeError("bad yaml"))
        with patch.object(approval_ctx, "_get_approval_config", return_value=failed):
            assert smart._smart_approve("python3 /tmp/poc.py", "cron always_llm review") == "escalate"
    finally:
        scope.exit()
    assert approval_ctx.get_cron_job_context() is None


check_pre_tool_call_fail_closed()
check_cron_smart_and_always_llm()
check_cron_policy_and_scope()
print("PASS: pre_tool_call fail-closed and cron smart/always_llm approvals")
