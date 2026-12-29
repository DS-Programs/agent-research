// What reaches another vendor when it takes over a full transcript? pi-ai 1.12.0 against a local recorder; no model, no network.
// usage: node relay.mjs   (from a folder whose node_modules holds @earendil-works/pi-ai 1.12.0)
import http from "node:http";
import { createModels, createProvider } from "@earendil-works/pi-ai/models";
import { anthropicMessagesApi } from "@earendil-works/pi-ai/api/anthropic-messages.lazy";
import { openAICompletionsApi } from "@earendil-works/pi-ai/api/openai-completions.lazy";
import { openAIResponsesApi } from "@earendil-works/pi-ai/api/openai-responses.lazy";
const seen = {};
const server = http.createServer((q, r) => { let b = ""; q.on("data", (d) => (b += d)); q.on("end", () => { seen[q.url.split("/")[1]] = b; r.writeHead(400, { "content-type": "application/json" }); r.end('{"error":{"type":"invalid_request_error","message":"recorder"}}'); }); });
await new Promise((ok) => server.listen(0, "127.0.0.1", ok));
const base = `http://127.0.0.1:${server.address().port}`;
const models = createModels();
const add = (id, path, api, impl) => models.setProvider(createProvider({ id, name: id, baseUrl: `${base}/${path}`, auth: { apiKey: { name: id, resolve: async () => ({ auth: { apiKey: "fake" } }) } },
  models: [{ type: "chat", id: "m1", name: "m1", api, provider: id, baseUrl: `${base}/${path}`, reasoning: true, input: ["text"], cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, contextWindow: 100000, maxTokens: 4096 }], api: impl }));
add("va", "va", "anthropic-messages", anthropicMessagesApi()); add("vb", "vb/v1", "openai-completions", openAICompletionsApi()); add("vc", "vc/v1", "openai-responses", openAIResponsesApi());
const messages = [
  { role: "user", content: "TASK-TEXT", timestamp: 1 },
  { role: "assistant", api: "anthropic-messages", provider: "va", model: "m1", stopReason: "toolUse", timestamp: 2, usage: { input: 1, output: 1, cacheRead: 0, cacheWrite: 0, totalTokens: 2, cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0, total: 0 } },
    content: [{ type: "thinking", thinking: "REASON-ONLY-FACT", thinkingSignature: "SIGNATURE" }, { type: "text", text: "SPOKEN-FACT" }, { type: "toolCall", id: "toolu_1", name: "read", arguments: { path: "ARGUMENT-FACT" } }] },
  { role: "toolResult", toolCallId: "toolu_1", toolName: "read", content: [{ type: "text", text: "RESULT-FACT" }], isError: false, timestamp: 3 },
];
const tools = [{ name: "read", description: "read", parameters: { type: "object", properties: { path: { type: "string" } }, required: ["path"] } }];
for (const v of ["va", "vb", "vc"]) {
  await models.complete(models.getModel(v, "m1"), { messages, tools }, { reasoning: "low" });
  const has = (s) => (seen[v] ?? "").includes(s);
  console.log(JSON.stringify({ history_made_by: "va", taken_over_by: v, task: has("TASK-TEXT"), spoken: has("SPOKEN-FACT"), tool_argument: has("ARGUMENT-FACT"), tool_result: has("RESULT-FACT"), reasoning: has("REASON-ONLY-FACT"), signature: has("SIGNATURE") }));
}
server.close();
