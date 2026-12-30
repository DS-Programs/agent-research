// Three fake vendors behind pi-ai, the shell for each system, and the session lock.
import { spawn, spawnSync } from "node:child_process";
import { createModels, createProvider } from "@earendil-works/pi-ai/models";
import { anthropicMessagesApi } from "@earendil-works/pi-ai/api/anthropic-messages.lazy";
import { openAICompletionsApi } from "@earendil-works/pi-ai/api/openai-completions.lazy";
import { openAIResponsesApi } from "@earendil-works/pi-ai/api/openai-responses.lazy";

export const WINDOW = Number(process.env.CTXWIN ?? 100000);
export const models = createModels();
const vendor = (id, path, api, impl) => models.setProvider(createProvider({
  id, name: id, baseUrl: `http://127.0.0.1:${process.env.LLM_PORT}/${path}`,
  auth: { apiKey: { name: id, resolve: async () => ({ auth: { apiKey: "fake" } }) } },
  models: [{ type: "chat", id: "m1", name: "m1", api, provider: id, baseUrl: `http://127.0.0.1:${process.env.LLM_PORT}/${path}`, reasoning: false,
    input: ["text"], cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, contextWindow: WINDOW, maxTokens: 4096 }],
  api: impl,
}));
vendor("va", "anthropic", "anthropic-messages", anthropicMessagesApi());
vendor("vb", "chat/v1", "openai-completions", openAICompletionsApi());
vendor("vc", "resp/v1", "openai-responses", openAIResponsesApi());

const WIN = process.platform === "win32";
/** Run a shell command; aborting kills the command and everything it started. */
export const shell = (command, signal) => new Promise((resolve, reject) => {
  const p = WIN
    ? spawn("cmd.exe", ["/d", "/s", "/c", `"${command}"`], { windowsVerbatimArguments: true, stdio: ["ignore", "pipe", "pipe"] })
    : spawn("sh", ["-c", command], { detached: true, stdio: ["ignore", "pipe", "pipe"] });
  let text = "";
  let note = "";
  const kill = () => {
    try {
      if (!WIN) return void process.kill(-p.pid, "SIGKILL");
      const r = spawnSync("taskkill", ["/pid", String(p.pid), "/t", "/f"], { encoding: "utf8" });
      if (r.error || r.status) note = ` (taskkill failed: ${r.error?.message ?? `${r.status} ${r.stderr}`})`;
    } catch (error) { note = ` (kill failed: ${error.message})`; }
  };
  signal?.addEventListener("abort", kill, { once: true });
  p.stdout.on("data", (d) => { text += d; });
  p.stderr.on("data", (d) => { text += d; });
  p.on("close", (code) => { signal?.removeEventListener("abort", kill); signal?.aborted ? reject(new Error("aborted" + note)) : resolve(text + (code ? `\n[exit ${code}]` : "")); });
});

// One process per session: SQLite drops this lock when its process dies, so a crash never leaves it behind.
import { DatabaseSync } from "node:sqlite";
import { writeSync } from "node:fs";
const lock = new DatabaseSync(`${process.env.DB}.lock`);
globalThis.sessionLock = lock; // keep it alive until exit
try { lock.exec("begin exclusive"); } catch { writeSync(1, "LOCKED: another process has this session\n"); process.exit(3); }
