"""Canonical JSON, hashes and receipts of the trial contract, version 1. contract.mjs does the same in JavaScript.
usage: contract.py write PATH   writes the test vectors          contract.py check PATH   checks this program against them"""
import hashlib, hmac, json, re, sys

VERSION, DEPTH = 1, 32
KEY = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")  # never looks like a number: JavaScript moves such keys to the front
RECEIPT = {"contract": int, "action_id": str, "key": str, "tool": str, "args_sha256": str, "attempt": int, "gate_seq": int, "destination_seq": int, "done_at": str, "result": dict, "mac": str}


def check(value, depth=0):
    """Only what every language reads and writes the same way."""
    if depth > DEPTH:
        raise ValueError("nested too deeply")
    if isinstance(value, bool) or value is None:
        return
    if isinstance(value, str):
        value.encode()  # half a surrogate pair is not a character
    elif isinstance(value, int):
        if abs(value) > 2**53 - 1:
            raise ValueError("integer too large")
    elif isinstance(value, list):
        for v in value:
            check(v, depth + 1)
    elif isinstance(value, dict):
        for k, v in value.items():
            if not (isinstance(k, str) and KEY.fullmatch(k)):
                raise ValueError(f"key not allowed: {k!r}")
            check(v, depth + 1)
    else:
        raise ValueError(f"not allowed in contract JSON: {type(value).__name__}")


def canonical(value):
    check(value)
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode()


def read(raw):
    """The only way in. Bytes that are not already canonical are refused, so repeated keys, 1.0, spaces and escapes all fall here."""
    try:
        value = json.loads(raw.decode())
        same = canonical(value) == raw
    except RecursionError:
        raise ValueError("nested too deeply") from None
    if not same:
        raise ValueError("not canonical")
    return value


def sha(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def sign(receipt, key):
    body = {k: v for k, v in receipt.items() if k != "mac"}
    return {**body, "mac": hmac.new(key, canonical(body), hashlib.sha256).hexdigest()}


def valid(receipt, key):
    """True or false for anything at all, never an exception. The signature covers every other field."""
    if not isinstance(receipt, dict) or set(receipt) != set(RECEIPT) or any(type(receipt[k]) is not t for k, t in RECEIPT.items()):
        return False
    if receipt["contract"] != VERSION or not re.fullmatch(r"[0-9a-f]{64}", receipt["mac"]):
        return False
    try:
        return hmac.compare_digest(receipt["mac"], sign(receipt, key)["mac"])
    except ValueError:
        return False


# --- test vectors ---
GOOD = [{}, {"b": 1, "a": [True, None, "x"]}, {"key": "K1", "text": "中文 é \"quoted\" \\ /\n\u2028\U0001f600"}, {"Z": 0, "a_b": 1, "a": -5, "n": 2**53 - 1}, {"aB": {"b": [], "a": {}}, "a1": 1, "a10": 2, "a2": 3},
        {"text": "".join(map(chr, range(32))) + "\x7f\x80\ufeff\ufffe"}]
BAD = {"key like a number": '{"10":"a","2":"b"}', "key __proto__": '{"__proto__":1}', "empty key": '{"":1}', "key not ASCII": '{"é":1}', "the same key twice": '{"a":1,"a":1}', "wrong order": '{"b":1,"a":2}',
       "space": '{"a": 1}', "line end": '{"a":1}\n', "byte order mark": '\ufeff{"a":1}', "1.0": '{"a":1.0}', "exponent": '{"a":1e2}', "fraction": '{"a":0.5}', "minus zero": '{"a":-0}', "too large": '{"a":9007199254740992}',
       "NaN": '{"a":NaN}', "half a surrogate pair": '{"a":"\\ud800"}', "needless escape": '{"a":"\\u0041"}', "escaped slash": '{"a":"\\/"}', "upper case escape": '{"a":"\\u001F"}', "33 levels": {"levels": 34}, "100000 levels": {"levels": 100000}, "nothing": ""}
FIRST = {"contract": 1, "action_id": "a-1", "key": "K1", "tool": "outbox.post", "args_sha256": sha({"key": "K1", "text": "hi"}), "attempt": 1, "gate_seq": 42, "destination_seq": 17, "done_at": "2027-01-01T00:00:00Z", "result": {"seq": 17}}


def vectors():
    good = sign(FIRST, b"test-key")
    bad = {f"{k} changed": {**good, k: v} for k, v in {"contract": 2, "action_id": "a-2", "key": "K2", "tool": "note.write", "args_sha256": "0" * 64, "attempt": 2, "gate_seq": 43, "destination_seq": 18, "done_at": "2027-01-02T00:00:00Z", "result": {"seq": 18}}.items()}
    bad |= {f"{k} missing": {x: v for x, v in good.items() if x != k} for k in good} | {"one field more": {**good, "note": "x"}, "attempt is a string": {**good, "attempt": "1"}, "attempt is true": {**good, "attempt": True}, "result is a list": {**good, "result": []},
            "mac not ASCII": {**good, "mac": "中"}, "mac upper case": {**good, "mac": good["mac"].upper()}, "mac short": {**good, "mac": good["mac"][:-1]}, "mac with a line end": {**good, "mac": good["mac"] + "\n"}, "mac is null": {**good, "mac": None}, "not an object": [good], "null": None, "text": "x"}
    return {"good": [{"json": canonical(v).decode(), "sha256": sha(v)} for v in GOOD], "bad": BAD | {"not UTF-8": {"hex": b'{"a":"\xff"}'.hex()}}, "receipt_key": "test-key", "receipt": good, "bad_receipts": bad}


def differences(v):
    out = [g["json"][:60] for g in v["good"] if canonical(read(g["json"].encode())) != g["json"].encode() or sha(json.loads(g["json"])) != g["sha256"]]
    for name, raw in v["bad"].items():
        try:
            read(raw.encode() if isinstance(raw, str) else bytes.fromhex(raw["hex"]) if "hex" in raw else b"[" * raw["levels"] + b"]" * raw["levels"])
            out.append(name)
        except ValueError:
            pass
    key = v["receipt_key"].encode()
    return out + ([] if valid(v["receipt"], key) else ["the right receipt"]) + ([] if not valid(v["receipt"], b"other") else ["other key"]) + [n for n, r in v["bad_receipts"].items() if valid(r, key)]


if __name__ == "__main__":
    if sys.argv[1] == "write":
        with open(sys.argv[2], "w") as f:
            json.dump(vectors(), f, indent=1)
            f.write("\n")
    else:
        v = json.load(open(sys.argv[2]))
        wrong = differences(v)
        print("wrong:", *wrong) if wrong else print(f"{len(v['good'])} good, {len(v['bad'])} bad, {len(v['bad_receipts']) + 2} receipts: all as expected")
        sys.exit(bool(wrong))
