// Candidate "core": own journal around pi-agent-core's loop and pi-ai. usage: node core.mjs VENDOR PROMPT ("-" resumes)
import { DatabaseSync } from "node:sqlite";
import { runAgentLoop, runAgentLoopContinue } from "@earendil-works/pi-agent-core";
import { isContextOverflow } from "@earendil-works/pi-ai/utils/overflow";
import { retryAssistantCall } from "@earendil-works/pi-ai/utils/retry";
import { models, shell, WINDOW } from "./common.mjs";

const RETRY = { enabled: true, maxRetries: 4, baseDelayMs: 300 };
const db = new DatabaseSync(process.env.DB);
db.exec("pragma journal_mode=wal; pragma synchronous=full; create table if not exists log(seq integer primary key, event text)");
const append = (event) => db.prepare("insert into log(event) values(?)").run(JSON.stringify(event));
const events = () => db.prepare("select seq, event from log order by seq").all().map((r) => ({ seq: r.seq, ...JSON.parse(r.event) }));

const reply = (call, text, isError) => ({ role: "toolResult", toolCallId: call.id, toolName: call.name, content: [{ type: "text", text }], isError, timestamp: Date.now() });
// The loop reports parallel results only when the whole round is done, so finished calls are journaled in `finished`
// and unfinished rounds are repaired here.
function view(repair = false) {
  const all = events();
  const summary = all.findLast((e) => e.type === "summary");
  const list = all.filter((e) => e.type === "message" && (!summary || e.seq > summary.upto));
  const results = new Map(list.filter((e) => e.message.role === "toolResult").map((e) => [e.message.toolCallId, e]));
  const finished = new Map(all.filter((e) => e.type === "finished").map((e) => [e.id, e.message]));
  const started = new Set(all.filter((e) => e.type === "started").map((e) => e.id));
  // The loop declares tools through system messages in the transcript; dropping them silently removes every tool.
  const system = summary ? all.filter((e) => e.type === "message" && e.message.role === "system" && e.seq <= summary.upto) : [];
  const out = summary ? [...system, { seq: summary.upto, message: { role: "user", content: summary.text, timestamp: 0 } }] : [];
  for (const e of list) {
    if (e.message.role === "toolResult") continue;
    out.push(e);
    for (const c of e.message.role === "assistant" ? e.message.content.filter((c) => c.type === "toolCall") : []) {
      if (!results.has(c.id) && repair) {
        const message = finished.get(c.id) ?? reply(c, started.has(c.id)
          ? "Interrupted: this call may have run in part. It was not run again; check before repeating it."
          : "Interrupted before it ran.", true);
        results.set(c.id, { seq: append({ type: "message", message }).lastInsertRowid, message });
      }
      if (results.has(c.id)) out.push(results.get(c.id));
    }
  }
  return out;
}

const cancel = new AbortController();
process.on("SIGINT", () => cancel.abort());
const signal = cancel.signal;
const bash = {
  name: "bash", label: "bash", description: "Run a command",
  parameters: { type: "object", properties: { command: { type: "string" } }, required: ["command"] },
  execute: async (id, args, sig) => {
    append({ type: "started", id });
    const result = { content: [{ type: "text", text: await shell(args.command, sig) }], details: undefined };
    append({ type: "finished", id, message: reply({ id, name: "bash" }, result.content[0].text, false) });
    return result;
  },
};

const size = (list) => list.reduce((n, e) => n + JSON.stringify(e.message).length / 4, 0);
async function compact(model) {
  const out = view();
  let cut = out.length, kept = 0;
  while (cut > 1 && kept < WINDOW / 4) kept += size([out[--cut]]);
  while (cut < out.length && out[cut].message.role === "toolResult") cut++; // never split a call from its result
  if (cut < 2) return false;
  const text = out.slice(0, cut).map((e) => `${e.message.role}: ${JSON.stringify(e.message.content).slice(0, 2000)}`).join("\n");
  const r = await retryAssistantCall(() => models.complete(model, { messages: [{ role: "user", timestamp: 0, content:
    `<conversation>\n${text}\n</conversation>\n\nSummarize it for another model that will continue the work. Keep goals, decisions, open work and exact names.` }] }, { signal }), RETRY, signal);
  if (r.stopReason !== "stop") return false;
  append({ type: "summary", upto: out[cut - 1].seq, text: `Summary of the earlier conversation:\n${r.content.map((c) => c.text ?? "").join("")}` });
  return true;
}

const [, , vendor, prompt] = process.argv;
const model = models.getModel(vendor, "m1");
const context = () => ({ messages: view().map((e) => e.message), tools: [bash] });
const config = {
  model, convertToLlm: (messages) => messages,
  prepareRequest: async () => {
    if (size(view()) <= WINDOW * 0.75 || !(await compact(model))) return undefined;
    return { context: context() };
  },
};
let last;
const emit = (event) => {
  if (event.type !== "message_end") return;
  last = event.message;
  if (last.role !== "assistant" || !["error", "aborted"].includes(last.stopReason)) append({ type: "message", message: last });
};
// Retry inside the stream function, so that a failed attempt never reaches the loop or the journal.
const stream = (m, c, options) => {
  const result = retryAssistantCall(() => models.complete(m, c, options), RETRY, signal);
  return { result: () => result, async *[Symbol.asyncIterator]() { const r = await result; yield ["error", "aborted"].includes(r.stopReason) ? { type: "error", reason: r.stopReason, error: r } : { type: "done", reason: r.stopReason, message: r }; } };
};
view(true);
const resume = () => runAgentLoopContinue(context(), config, emit, signal, stream);
if (prompt !== "-") await runAgentLoop([{ role: "user", content: prompt, timestamp: Date.now() }], context(), config, emit, signal, stream);
else if (["user", "toolResult"].includes(view().at(-1)?.message.role)) await resume();
if (last?.stopReason === "error" && isContextOverflow(last, WINDOW) && (await compact(model))) await resume();
console.log(last?.stopReason === "error" ? `ERROR ${last.errorMessage}` : (last?.content ?? []).map((c) => c.text ?? "").join(""));
