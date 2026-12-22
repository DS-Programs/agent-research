from dataclasses import replace
from copy import deepcopy
import unittest

from terminal_gate import Contract, Receipt, Rejected, admit


def fixture(kind):
    payload = {"revision": "rev-3", "results": [
        {"id": "b", "receipt_ref": "source-B", "outcome": "second"},
        {"id": "a", "receipt_ref": "source-A", "outcome": "first"}]}
    if kind == "claude-sdk":
        terminal = {"type": "result", "session_id": "run-1", "subtype": "success",
                    "is_error": False, "stop_reason": "end_turn", "structured_output": payload}
        events = [{"type": "assistant"}, terminal]
    else:
        terminal = {"type": "response.completed", "response": {
            "id": "run-1", "status": "completed", "error": None,
            "incomplete_details": None, "decoded_fixture_output": payload}}
        events = [{"type": "response.output_text.done"}, terminal]
    identity = (kind, "local-attempt-1", "run-1", "test-model", "mock-adapter@1", "rev-3")
    return events, terminal, payload, Receipt(*identity, True), Contract(
        *identity, (("b", "source-B"), ("a", "source-A")))


class TerminalTest(unittest.TestCase):
    def test_contract_cases_for_both_wire_shapes(self):
        for kind in ("claude-sdk", "responses-stream"):
            for scenario, stage in {
                "good": None, "stopped": "stop_or_transport", "bad_exit": "stop_or_transport",
                "missing_terminal": "terminal_count", "double_terminal": "terminal_count",
                "bad_transport_provenance": "transport_provenance",
                "terminal_other_run": "terminal_provenance",
                "model_fallback": "transport_provenance",
                "adapter_drift": "transport_provenance",
                "transport_other_terminal": "transport_provenance", "error_terminal": "terminal_failed",
                "missing_payload": "payload_schema", "revision": "revision",
                "missing_id": "result_set", "extra_id": "result_set",
                "duplicate_id": "duplicate_id", "spoofed_source": "result_provenance",
                "authority_claim": "payload_schema", "row_tool_claim": "row_schema",
                "empty_outcome": "row_schema", "non_string_outcome": "row_schema",
            }.items():
                with self.subTest(provider=kind, case=scenario):
                    events, terminal, payload, receipt, contract = fixture(kind)
                    if scenario == "stopped": receipt = replace(receipt, stop_requested=True)
                    if scenario == "bad_exit": receipt = replace(receipt, exit_ok=False)
                    if scenario == "bad_transport_provenance": receipt = replace(receipt, attempt_id="other")
                    if scenario == "model_fallback": receipt = replace(receipt, model="fallback")
                    if scenario == "adapter_drift": receipt = replace(receipt, adapter_version="mock-adapter@2")
                    if scenario == "transport_other_terminal": receipt = replace(receipt, expected_terminal_id="other")
                    if scenario == "missing_terminal": events.pop()
                    if scenario == "double_terminal": events.append(deepcopy(terminal))
                    if scenario == "terminal_other_run":
                        if kind == "claude-sdk": terminal["session_id"] = "other"
                        else: terminal["response"]["id"] = "other"
                    if scenario == "error_terminal":
                        if kind == "claude-sdk": terminal["is_error"] = True
                        else: terminal["type"] = "response.incomplete"
                    if scenario == "missing_payload":
                        if kind == "claude-sdk": terminal.pop("structured_output")
                        else: terminal["response"].pop("decoded_fixture_output")
                    if scenario == "revision": payload["revision"] = "rev-2"
                    if scenario == "missing_id": payload["results"].pop()
                    if scenario in {"extra_id", "duplicate_id"}:
                        row = dict(payload["results"][0])
                        if scenario == "extra_id": row["id"] = "unexpected"
                        payload["results"].append(row)
                    if scenario == "spoofed_source": payload["results"][0]["receipt_ref"] = "source-A"
                    if scenario == "authority_claim": payload["allowed_tools"] = ["publish"]
                    if scenario == "row_tool_claim": payload["results"][0]["tool"] = "publish"
                    if scenario == "empty_outcome": payload["results"][0]["outcome"] = ""
                    if scenario == "non_string_outcome": payload["results"][0]["outcome"] = 42
                    if stage:
                        with self.assertRaisesRegex(Rejected, f"^{stage}$"):
                            admit(events, receipt, contract)
                    else:
                        self.assertEqual(admit(events, receipt, contract),
                                         (("a", "first"), ("b", "second")))

    def test_completed_token_with_failed_status_is_not_success(self):
        events, terminal, _, receipt, contract = fixture("responses-stream")
        terminal["response"]["status"] = "failed"
        with self.assertRaisesRegex(Rejected, "^terminal_failed$"):
            admit(events, receipt, contract)

    def test_successful_result_does_not_require_being_last_event(self):
        events, _, _, receipt, contract = fixture("claude-sdk")
        events.append({"type": "system", "subtype": "usage_update"})
        self.assertEqual(len(admit(events, receipt, contract)), 2)

    def test_nominal_claude_success_with_nonfinal_stop_does_not_admit(self):
        for update in ({"stop_reason": "max_tokens"}, {"stop_reason": None},
                       {"deferred_tool_use": {"id": "mock-only"}}):
            events, terminal, _, receipt, contract = fixture("claude-sdk")
            terminal.update(update)
            with self.assertRaisesRegex(Rejected, "^terminal_failed$"):
                admit(events, receipt, contract)
