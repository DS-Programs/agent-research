// The small own loop from decision 1: own journal, only pi-ai below it. usage: node own.mjs VENDOR PROMPT ("-" resumes)
// Changed for this test: one shell per system (common.mjs), crash points, and "cancel" on standard input instead of Ctrl-C.
import { DatabaseSync } from "node:sqlite";
import { writeFileSync } from "node:fs";
import { isContextOverflow } from "@earendil-works/pi-ai/utils/overflow";
import { retryAssistantCall } from "@earendil-works/pi-ai/utils/retry";
import { models, shell, WINDOW } from "./common.mjs";

const TOOLS = [{ name: "bash", description: "Run a command", parameters: { type: "object", properties: { command: { type: "string" } }, required: ["command"] } }];
const RETRY = { enabled: true, maxRetries: 4, baseDelayMs: 300 };

// journal: append only; the model's view is computed from it
const db = new DatabaseSync(process.env.DB);
db.exec("pragma journal_mode=wal; pragma synchronous=full; create table if not exists log(seq integer primary key, event text)");
const [crashAt, crashCount] = (process.env.CRASH ?? "").split(":");
let passed = 0;
const point = (name) => { if (name === crashAt && ++passed === Number(crashCount)) { writeFileSync(`${process.env.DB}.crashed`, process.env.CRASH); process.kill(process.pid, "SIGKILL"); } };
const append = (event) => db.prepare("insert into log(event) values(?)").run(JSON.stringify(event));
const events = () => db.prepare("select seq, event from log order by seq").all().map((r) => ({ seq: r.seq, ...JSON.parse(r.event) }));

// view: latest summary + what follows it, with every call answered in call order
function view() {
  const all = events();
  const summary = all.findLast((e) => e.type === "summary");
  const list = all.filter((e) => e.type === "message" && (!summary || e.seq > summary.upto));
  const results = new Map(list.filter((e) => e.message.role === "toolResult").map((e) => [e.message.toolCallId, e]));
  const started = new Set(all.filter((e) => e.type === "started").map((e) => e.id));
  const out = summary ? [{ seq: summary.upto, message: { role: "user", content: summary.text, timestamp: 0 } }] : [];
  const pending = [];
  for (const e of list) {
    if (e.message.role === "toolResult") continue;
    out.push(e);
    for (const c of e.message.role === "assistant" ? e.message.content.filter((c) => c.type === "toolCall") : [])
      results.has(c.id) ? out.push(results.get(c.id)) : pending.push({ call: c, stop: e.message.stopReason, started: started.has(c.id) });
  }
  return { out, pending };
}

const cancel = new AbortController();
process.stdin.on("data", (d) => { if (String(d).includes("cancel")) cancel.abort(); });
const signal = cancel.signal;

async function execute({ call, stop, started }) {
  let text, isError = true;
  if (stop === "length") text = "Not run: the output limit cut this call short. Send it again.";
  else if (started) text = "Interrupted: this call may have run in part. It was not run again; check before repeating it.";
  else if (signal.aborted) text = "Cancelled before it ran.";
  else if (call.name !== "bash" || typeof call.arguments?.command !== "string") text = "Unknown tool or bad arguments.";
  else {
    append({ type: "started", id: call.id });
    point("started");
    try { text = await shell(call.arguments.command, signal); isError = false; }
    catch (error) { text = `Cancelled while running; it may have run in part. ${error.message}`; }
  }
  point("tool-done");
  append({ type: "message", message: { role: "toolResult", toolCallId: call.id, toolName: call.name, content: [{ type: "text", text }], isError, timestamp: Date.now() } });
  point("result-saved");
}

const size = (list) => list.reduce((n, e) => n + JSON.stringify(e.message).length / 4, 0);
async function compact(model) {
  const { out } = view();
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
await Promise.all(view().pending.map(execute));
if (prompt !== "-") append({ type: "message", message: { role: "user", content: prompt, timestamp: Date.now() } });
const tail = view().out.at(-1)?.message; // killed after the final answer was saved: nothing is left to ask
const finished = tail?.role === "assistant" && !tail.content.some((c) => c.type === "toolCall");
for (let overflowed = false; !signal.aborted && !finished; ) {
  if (size(view().out) > WINDOW * 0.75) await compact(model);
  const messages = view().out.map((e) => e.message);
  point("before-request");
  const r = await retryAssistantCall(() => models.complete(model, { messages, tools: TOOLS }, { signal }), RETRY, signal);
  if (r.stopReason === "aborted") break;
  if (!overflowed && isContextOverflow(r, WINDOW) && (overflowed = await compact(model))) continue;
  if (r.stopReason === "error") { console.log("ERROR", r.errorMessage); break; }
  overflowed = false;
  point("reply-received");
  append({ type: "message", message: r });
  point("reply-saved");
  await Promise.all(view().pending.map(execute));
  if (!r.content.some((c) => c.type === "toolCall")) { console.log(r.content.map((c) => c.text ?? "").join("")); break; }
}
process.stdin.destroy();
