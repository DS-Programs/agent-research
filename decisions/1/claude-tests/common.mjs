// Shared by all three candidates and not counted in any of their sizes: three fake vendors and the raw shell.
import { spawn } from "node:child_process";
import { createModels, createProvider } from "@earendil-works/pi-ai/models";
import { anthropicMessagesApi } from "@earendil-works/pi-ai/api/anthropic-messages.lazy";
import { openAICompletionsApi } from "@earendil-works/pi-ai/api/openai-completions.lazy";
import { openAIResponsesApi } from "@earendil-works/pi-ai/api/openai-responses.lazy";

export const WINDOW = Number(process.env.CTXWIN ?? 100000);
export const models = createModels();
const vendor = (id, path, api, impl) => models.setProvider(createProvider({
  id, name: id, baseUrl: `http://127.0.0.1:8099/${path}`,
  auth: { apiKey: { name: id, resolve: async () => ({ auth: { apiKey: "fake" } }) } },
  models: [{ type: "chat", id: "m1", name: "m1", api, provider: id, baseUrl: `http://127.0.0.1:8099/${path}`, reasoning: false,
    input: ["text"], cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, contextWindow: WINDOW, maxTokens: 4096 }],
  api: impl,
}));
vendor("va", "anthropic", "anthropic-messages", anthropicMessagesApi());
vendor("vb", "chat/v1", "openai-completions", openAICompletionsApi());
vendor("vc", "resp/v1", "openai-responses", openAIResponsesApi());

/** Run a shell command in its own process group; aborting kills the whole group. */
export const shell = (command, signal) => new Promise((resolve, reject) => {
  const p = spawn("bash", ["-c", command], { detached: true, stdio: ["ignore", "pipe", "pipe"] });
  let text = "";
  const kill = () => { try { process.kill(-p.pid, "SIGKILL"); } catch {} };
  signal?.addEventListener("abort", kill, { once: true });
  p.stdout.on("data", (d) => { text += d; });
  p.stderr.on("data", (d) => { text += d; });
  p.on("close", (code) => { signal?.removeEventListener("abort", kill); signal?.aborted ? reject(new Error("aborted")) : resolve(text + (code ? `\n[exit ${code}]` : "")); });
});

// One process per session: SQLite drops this lock when its process dies, so a crash never leaves it behind.
import { DatabaseSync } from "node:sqlite";
const lock = new DatabaseSync(`${process.env.DB}.lock`);
globalThis.sessionLock = lock; // keep it alive until exit
if (process.env.LOCK) try { lock.exec("begin exclusive"); } catch { console.log("LOCKED: another process has this session"); process.exit(3); }
