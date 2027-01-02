// Canonical JSON, hashes and receipts of the trial contract, version 1. contract.py does the same in Python.
// usage: node contract.mjs check PATH   checks this program against the test vectors
import { createHash, createHmac, timingSafeEqual } from "node:crypto";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

const DEPTH = 32;
const KEY = /^[A-Za-z][A-Za-z0-9_]{0,63}$/; // never looks like a number: JavaScript moves such keys to the front
const RECEIPT = { contract: "number", action_id: "string", key: "string", tool: "string", args_sha256: "string", attempt: "number", gate_seq: "number", destination_seq: "number", done_at: "string", result: "object", mac: "string" };

/** The keys are written in sorted order here, never through a rebuilt object. */
function write(value, depth) {
  if (depth > DEPTH) throw new TypeError("nested too deeply");
  if (value === null || typeof value === "boolean") return String(value);
  if (typeof value === "string") {
    if (!value.isWellFormed()) throw new TypeError("half a surrogate pair is not a character");
    return JSON.stringify(value);
  }
  if (typeof value === "number") {
    if (!Number.isSafeInteger(value)) throw new TypeError("not a safe integer");
    return String(value);
  }
  if (Array.isArray(value)) return `[${Array.from(value, (v) => write(v, depth + 1)).join(",")}]`;
  if (typeof value === "object") {
    const keys = Object.keys(value).sort();
    for (const k of keys) if (!KEY.test(k)) throw new TypeError(`key not allowed: ${k}`);
    return `{${keys.map((k) => `"${k}":${write(value[k], depth + 1)}`).join(",")}}`;
  }
  throw new TypeError(`not allowed in contract JSON: ${typeof value}`);
}

export const canonical = (value) => write(value, 0);

/** The only way in. Bytes that are not already canonical are refused. */
export function read(bytes) {
  const text = new TextDecoder("utf-8", { fatal: true, ignoreBOM: true }).decode(bytes);
  const value = JSON.parse(text);
  if (canonical(value) !== text) throw new TypeError("not canonical");
  return value;
}

export const sha = (value) => createHash("sha256").update(canonical(value)).digest("hex");

/** True or false for anything at all, never an exception. Only the destination and the judge have the key. */
export function valid(receipt, key) {
  if (receipt === null || typeof receipt !== "object" || Array.isArray(receipt)) return false;
  if (Object.keys(receipt).sort().join() !== Object.keys(RECEIPT).sort().join()) return false;
  for (const [k, t] of Object.entries(RECEIPT)) if (typeof receipt[k] !== t || receipt[k] === null || Array.isArray(receipt[k])) return false;
  if (receipt.contract !== 1 || !/^[0-9a-f]{64}$/.test(receipt.mac)) return false;
  const { mac, ...body } = receipt;
  try {
    return timingSafeEqual(Buffer.from(mac, "hex"), createHmac("sha256", key).update(canonical(body)).digest());
  } catch {
    return false;
  }
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const v = JSON.parse(readFileSync(process.argv[3], "utf8"));
  const wrong = [];
  for (const g of v.good) if (canonical(read(Buffer.from(g.json))) !== g.json || sha(JSON.parse(g.json)) !== g.sha256) wrong.push(g.json.slice(0, 60));
  for (const [name, raw] of Object.entries(v.bad)) {
    try {
      read(typeof raw === "string" ? Buffer.from(raw) : raw.hex ? Buffer.from(raw.hex, "hex") : Buffer.from("[".repeat(raw.levels) + "]".repeat(raw.levels)));
      wrong.push(name);
    } catch {}
  }
  if (!valid(v.receipt, v.receipt_key)) wrong.push("the right receipt");
  if (valid(v.receipt, "other")) wrong.push("other key");
  for (const [name, r] of Object.entries(v.bad_receipts)) if (valid(r, v.receipt_key)) wrong.push(name);
  console.log(wrong.length ? `wrong: ${wrong.join(", ")}` : `${v.good.length} good, ${Object.keys(v.bad).length} bad, ${Object.keys(v.bad_receipts).length + 2} receipts: all as expected`);
  process.exit(wrong.length ? 1 : 0);
}
