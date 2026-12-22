"""Offline adapter exercise: terminal result admission never grants tool rights."""
from dataclasses import dataclass


class Rejected(ValueError):
    """Fail closed and preserve the distinction between rejection stages."""


@dataclass(frozen=True)
class Contract:
    provider: str
    attempt_id: str
    expected_terminal_id: str
    model: str
    adapter_version: str
    revision: str
    # Result ID to exact expected source receipt supplied independently by the harness.
    expected: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Receipt:
    """Models authenticated transport metadata (not provider/model JSON)."""
    provider: str
    attempt_id: str
    expected_terminal_id: str
    model: str
    adapter_version: str
    revision: str
    exit_ok: bool
    stop_requested: bool = False


@dataclass(frozen=True)
class Terminal:
    run_id: str
    successful: bool
    payload: object


def adapt_claude(events):
    # Fixture models a successful SDKResultMessage; stop control is out of band.
    terminals = [e for e in events if e.get("type") == "result"]
    if len(terminals) != 1:
        raise Rejected("terminal_count")
    e = terminals[0]
    return Terminal(e.get("session_id"), e.get("subtype") == "success"
                    and e.get("is_error") is False
                    and e.get("stop_reason") == "end_turn"
                    and e.get("deferred_tool_use") is None, e.get("structured_output"))


def adapt_responses(events):
    # Fixture attaches eagerly decoded application content to an event envelope.
    # In a real adapter decode the exact provider output item(s), not a last text part.
    events = list(events)
    kinds = {"response.completed", "response.failed", "response.incomplete", "error"}
    terminals = [e for e in events if e.get("type") in kinds]
    if len(terminals) != 1:
        raise Rejected("terminal_count")
    e = terminals[0]
    res = e.get("response")
    if not isinstance(res, dict):
        raise Rejected("terminal_failed")
    return Terminal(res.get("id"), e.get("type") == "response.completed"
                    and res.get("status") == "completed"
                    and res.get("error", object()) is None
                    and res.get("incomplete_details", object()) is None,
                    res.get("decoded_fixture_output"))


ADAPTERS = {"claude-sdk": adapt_claude, "responses-stream": adapt_responses}


def admit(events, receipt, contract):
    if receipt.exit_ok is not True or receipt.stop_requested is not False:
        raise Rejected("stop_or_transport")
    identity = ("provider", "attempt_id", "expected_terminal_id", "model",
                "adapter_version", "revision")
    if tuple(getattr(receipt, k) for k in identity) != tuple(
            getattr(contract, k) for k in identity):
        raise Rejected("transport_provenance")
    if contract.provider not in ADAPTERS:
        raise Rejected("unsupported_provider")
    if not isinstance(events, (tuple, list)) or any(not isinstance(e, dict) for e in events):
        raise Rejected("transport_schema")
    t = ADAPTERS[contract.provider](events)
    if not t.successful:
        raise Rejected("terminal_failed")
    if t.run_id != contract.expected_terminal_id:
        raise Rejected("terminal_provenance")
    payload = t.payload
    if (not isinstance(payload, dict) or set(payload) != {"revision", "results"}
            or not isinstance(payload["revision"], str) or not isinstance(payload["results"], list)):
        raise Rejected("payload_schema")
    if payload["revision"] != contract.revision:
        raise Rejected("revision")
    expected = dict(contract.expected)
    if len(expected) != len(contract.expected):
        raise Rejected("invalid_contract")
    seen = {}
    for row in payload["results"]:
        if (not isinstance(row, dict) or set(row) != {"id", "receipt_ref", "outcome"}
                or any(not isinstance(v, str) or not v for v in row.values())):
            raise Rejected("row_schema")
        if row["id"] in seen:
            raise Rejected("duplicate_id")
        seen[row["id"]] = row
    if set(seen) != set(expected):
        raise Rejected("result_set")
    if any(seen[i]["receipt_ref"] != ref for i, ref in expected.items()):
        raise Rejected("result_provenance")
    # Return immutable data only. The caller's existing authority stays unchanged.
    return tuple((i, seen[i]["outcome"]) for i in sorted(expected))
