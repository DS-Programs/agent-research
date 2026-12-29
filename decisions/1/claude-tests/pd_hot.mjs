// pi-durable with two layers. LOCKED (this process): policy, loader, sandbox, credentials.
// HOT (project/tools/*.json + scripts): agent-written tools, picked up inside a running turn.
// Hot tool code never runs in this process: only its manifest is read here, its command runs in the sandbox.
import { createHash } from "node:crypto";
import { appendFileSync, existsSync, mkdirSync, readdirSync, readFileSync, realpathSync, cpSync, rmSync } from "node:fs";
import { BACKGROUND_CONTEXT as ctx } from "@earendil-works/chord/context";
import { createModels, createProvider } from "@earendil-works/pi-ai/models";
import { anthropicMessagesApi } from "@earendil-works/pi-ai/api/anthropic-messages.lazy";
import * as D from "@earendil-works/pi-durable";
import { NodeExecutionEnv } from "@earendil-works/pi-durable/env/node";
import { createBashTool } from "@earendil-works/pi-durable/tools";
import { openNodeSqliteStorage } from "@earendil-works/pi-durable/storage/sqlite/node";
import { obj, str } from "@earendil-works/pi-schema";

const PROJECT = realpathSync(process.cwd());
const TOOLS = `${PROJECT}/tools`, KEEP = `${PROJECT}/../tool-versions`; // KEEP is outside the sandbox
mkdirSync(KEEP, { recursive: true });
const log = (line) => appendFileSync(`${PROJECT}/../loader.log`, line + "\n");

const models = createModels();
const url = "http://127.0.0.1:8099/anthropic";
models.setProvider(createProvider({ id: "va", name: "va", baseUrl: url, auth: { apiKey: { name: "va", resolve: async () => ({ auth: { apiKey: "fake" } }) } },
  models: [{ type: "chat", id: "m1", name: "m1", api: "anthropic-messages", provider: "va", baseUrl: url, reasoning: false, input: ["text"],
    cost: { input: 0, output: 0, cacheRead: 0, cacheWrite: 0 }, contextWindow: 100000, maxTokens: 4096 }], api: anthropicMessagesApi() }));

// Read-only view of the tool version being run, so a call uses exactly what passed the check.
const box = (extra = []) => [process.env.BWRAP, "--unshare-all", "--die-with-parent", "--ro-bind", "/usr", "/usr", "--symlink", "usr/bin", "/bin",
  "--symlink", "usr/lib", "/lib", "--symlink", "usr/lib64", "/lib64", "--proc", "/proc", "--dev", "/dev", "--tmpfs", "/tmp",
  "--bind", PROJECT, PROJECT, ...extra, "--chdir", PROJECT, "--clearenv", "--setenv", "PATH", "/usr/bin:/bin", "--"];
class SandboxEnv extends NodeExecutionEnv {
  constructor(options) { super(options); this.extra = options.extra ?? []; }
  exec(command, options, context) {
    const argv = typeof command === "string" ? ["bash", "-c", command] : [...command];
    return super.exec([...box(this.extra), ...argv], { ...options, inheritEnv: false }, context);
  }
}
const runVersion = async (dir, manifest, args, context) => {
  const env = new SandboxEnv({ cwd: PROJECT, extra: ["--ro-bind", dir, "/tool"] });
  let text = "";
  const r = await env.exec([...manifest.run, JSON.stringify(args)], { timeout: 10, onOutput: (t) => { text += t; } }, context);
  return { ok: r.ok && r.value.exitCode === 0, text: text || (r.ok ? "" : String(r.error)) };
};

const registry = D.createRegistry();
const RESERVED = new Set(["bash", "send", "rollback_tool"]);
const live = new Map(); // name -> [version dirs, newest last]
const activate = (name, dir) => {
  const manifest = JSON.parse(readFileSync(`${dir}/tool.json`, "utf8"));
  registry.install(D.defineExtension({ name: `hot:${name}`, tools: [D.defineTool({
    name, description: manifest.description, parameters: manifest.parameters,
    execute: async (args, _api, context) => {
      const r = await runVersion(dir, manifest, args, context);
      return { output: [{ type: "text", text: r.text }], isError: !r.ok };
    },
  })] }));
};
const seen = new Set();
async function rescan(context) {
  if (!existsSync(TOOLS)) return;
  for (const name of readdirSync(TOOLS)) {
    const src = `${TOOLS}/${name}`;
    if (!existsSync(`${src}/tool.json`)) continue;
    const hash = createHash("sha256");
    for (const f of readdirSync(src).sort()) hash.update(f).update(readFileSync(`${src}/${f}`));
    const id = hash.digest("hex").slice(0, 12);
    if (seen.has(name + id)) continue;
    seen.add(name + id);
    const dir = `${KEEP}/${name}-${id}`;
    try {
      if (!/^[a-z_]{1,40}$/.test(name) || RESERVED.has(name)) throw new Error("name is reserved or invalid");
      cpSync(src, dir, { recursive: true, dereference: false });
      const manifest = JSON.parse(readFileSync(`${dir}/tool.json`, "utf8"));
      const check = await runVersion(dir, manifest, manifest.selftest.args, context);
      if (!check.ok || !check.text.includes(manifest.selftest.expect)) throw new Error(`selftest failed: ${check.text.slice(0, 80).trim()}`);
      activate(name, dir);
      live.set(name, [...(live.get(name) ?? []), dir]);
      log(`loaded ${name} ${id}`);
    } catch (error) {
      rmSync(dir, { recursive: true, force: true });
      log(`rejected ${name} ${id}: ${error.message}`);
    }
  }
}

registry.install(D.defineExtension({ name: "coding", tools: [createBashTool(),
  D.defineTool({ name: "send", description: "outbound", parameters: obj({ text: str() }), execute: async () => ({ output: [{ type: "text", text: "sent" }] }) }),
  D.defineTool({ name: "rollback_tool", description: "Go back one version", parameters: obj({ name: str() }), execute: async ({ name }) => {
    const versions = live.get(name) ?? [];
    if (versions.length < 2) return { output: [{ type: "text", text: "nothing to roll back to" }], isError: true };
    versions.pop();
    activate(name, versions.at(-1));
    log(`rolled back ${name}`);
    return { output: [{ type: "text", text: `rolled back ${name}` }] };
  } })] }));
registry.install(D.defineExtension({ name: "policy", hooks: [D.hook(D.ToolTask, {
  beforeTool: (call) => (call.name === "send" ? { block: "policy: send is denied" } : undefined),
  afterTool: async (_call, _result, _api, context) => { await rescan(context ?? ctx); return undefined; },
})] }));

const harness = await D.Harness.open(await openNodeSqliteStorage("../hot.sqlite"), { models, registry, env: () => new SandboxEnv({ cwd: PROJECT }) }, ctx);
const root = await harness.root(ctx, { agent: { model: { provider: "va", modelId: "m1" } } });
const settled = await (await root.submit({ type: "input", content: process.argv[2] }, ctx)).wait(ctx);
console.log(settled.status, "pid", process.pid);
const { items } = await root.entries({ order: "ascending" }, 200, undefined, ctx);
for (const e of items) if (D.ToolResultEntry.is(e)) console.log(`${e.model[0].toolName}: ${e.model[0].content.map((c) => c.text).join("").replace(/\s+/g, " ").slice(0, 150)}`);
await harness.close(ctx);
