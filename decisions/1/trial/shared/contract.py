"""Canonical JSON, hashes and receipts of the trial contract, version 1.   python3 -I contract.py prints the test vectors."""
import hashlib, hmac, json

VERSION = 1


def check(value):
    """Only what every language writes the same way: no floats, no huge integers, string keys."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return
    if isinstance(value, int):
        if abs(value) > 2**53 - 1:
            raise ValueError("integer too large")
    elif isinstance(value, list):
        for v in value:
            check(v)
    elif isinstance(value, dict):
        for k, v in value.items():
            if not (isinstance(k, str) and k.isascii()):  # ASCII keys sort the same in Python and JavaScript
                raise ValueError("object keys must be ASCII strings")
            check(v)
    else:
        raise ValueError(f"not allowed in contract JSON: {type(value).__name__}")


def canonical(value):
    check(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def sha(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def sign(receipt, key):
    body = {k: v for k, v in receipt.items() if k != "mac"}
    return {**body, "mac": hmac.new(key, canonical(body), hashlib.sha256).hexdigest()}


def valid(receipt, key):
    return isinstance(receipt, dict) and hmac.compare_digest(str(receipt.get("mac", "")), sign(receipt, key)["mac"])


VECTORS = [{}, {"b": 1, "a": [True, None, "x"]}, {"key": "K1", "text": "中文 é \"quoted\" \\ /\n\u2028\U0001f600"}, {"Z": 0, "_": 1, "a": -5, "n": 2**53 - 1}]

if __name__ == "__main__":
    for v in VECTORS:
        print(canonical(v).decode(), sha(v))
    r = {"contract": 1, "action_id": "a-1", "key": "K1", "tool": "outbox.post", "args_sha256": sha({"key": "K1", "text": "hi"}), "attempt": 1, "gate_seq": 42, "destination_seq": 17, "done_at": "2027-01-01T00:00:00Z", "result": {"ok": True}}
    print("mac with key 'test-key':", sign(r, b"test-key")["mac"])
