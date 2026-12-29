// Candidate "pd": pi-durable owns the loop and the journal. usage: node pd.mjs VENDOR PROMPT ("-" resumes)
import { BACKGROUND_CONTEXT as ctx } from "@earendil-works/chord/context";
import * as D from "@earendil-works/pi-durable";
import { NodeExecutionEnv } from "@earendil-works/pi-durable/env/node";
import { createBashTool } from "@earendil-works/pi-durable/tools";
import { openNodeSqliteStorage } from "@earendil-works/pi-durable/storage/sqlite/node";
import { models, WINDOW } from "./common.mjs";

const registry = D.createRegistry();
registry.install(D.defineExtension({ name: "coding", tools: [createBashTool()],
  // Without this a reply cut off by the output limit ends the run as if it were the answer.
  hooks: process.env.NOYIELD ? [] : [D.hook(D.GenerationTask, { onYield: (answer) => answer.stopReason === "length" ? { kind: "continue", continue: "Your last call was cut off by the output limit and did not run. Send it again." } : undefined })] }));
const harness = await D.Harness.open(await openNodeSqliteStorage(process.env.DB), { models, registry,
  env: () => new NodeExecutionEnv({ cwd: process.cwd() }),
  settings: { retry: { enabled: true, maxRetries: 4, baseDelayMs: 300 },
    compaction: { reserveTokens: WINDOW / 4, keepRecentTokens: WINDOW / 4, backgroundTokens: 0 } } }, ctx);
const [, , provider, prompt] = process.argv;
const root = await harness.root(ctx, { agent: { model: { provider, modelId: "m1" } } });
process.on("SIGINT", () => root.abort(ctx));
if (prompt === "-") { harness.resume(); await root.waitForIdle(ctx); console.log("idle"); }
else {
  await root.configure({ model: { provider, modelId: "m1" } }, ctx);
  const settled = await (await root.submit({ type: "input", content: prompt }, ctx)).wait(ctx);
  const answer = settled.status === "done" ? await root.commit((tx) => tx.entry(D.AssistantEntry, settled.answer), ctx) : undefined;
  console.log(answer ? answer.model[0].content.map((c) => c.text ?? "").join("") : `ERROR ${JSON.stringify(settled)}`);
}
await harness.close(ctx);
