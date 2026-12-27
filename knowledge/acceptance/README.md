# M1 agent acceptance · pinned 2026-12-25

這不是新 Harness，也不改正式 MCP server；是現有 Codex／Claude Code 查詢同一份資料的可重跑驗收。以 2026-12-25 當時 105 筆 canonical corpus 的 SHA-256 `bb3ed04648d01d8b92bb5761d35269b6471814d6a22bd979f08b5edd5b26195f` 固定真值：retrieval topic **8 methods、9 exact evidence paths**，含後來加入的 retained snapshot refs。12/23 alpha 歷史 fixture 的 7/8 不適用。固定語料已隨附於 [fixtures/corpus-2026-12-25.jsonl](../fixtures/corpus-2026-12-25.jsonl)，逐位元等同 Git commit [6ac52765539963e6bcf023a6154b75e5ca1c2dff](https://github.com/DS-Programs/agent-research/blob/6ac52765539963e6bcf023a6154b75e5ca1c2dff/knowledge/corpus.jsonl) 的 `knowledge/corpus.jsonl`。

## 兩層結果

- `task.md`（guided: 明示工具及程序）與 `task-unguided.md`（只給自然語言任務及輸出契約，不提示工具名）使用相同 `answer.schema.json`、同一份固定 `oracle-2026-12-25.json`。輸出分別評分方法、完整路徑與綁定、locator/source revision/URL、RepeatMem 的兩個實作／論文主張、seed 範圍和 stale revision 拒絕。
- `audited_mcp.py` 將真實本地 stdio server 包裝為驗收專用的唯讀工具。記錄受控的 tools/call request 與返回清單 ID、游標、revision、projection path/來源 URL、錯誤種類和 response bytes，與最終答案分開評分。四頁 limit=2、完整合法 projection（允許分批）、一次故意錯 revision 拒絕，順序及回傳契約不可缺。Trace 必須由本次 server 產生，新檔採 exclusive create，不附加舊 trace；缺 trace 只可報答案分數，不算端到端成功。
- `score.py` 精確 set/multiset 比對，不由 LLM 自評，錯來源、漏項、重複、錯版本、語意判斷及錯游標都 fail。這是針對特定工作流程的驗收，不接受「只找到 top-k」；其他工具路線即使答對也可獨立取得答案分數，但不通過預設的路徑契約。Trace 本身**不是**加密簽章或防模型作弊 attestation；若需要具備安全證據，仍須檢閱 host 工具事件，確認沒有讀取 oracle、shell、網路或額外工具。不要讓被測 Agent 接觸 oracle 檔；使用空工作目錄及獨立唯讀 MCP。非安全產品，不變更宿主的權限。

## 不消耗模型額度：SDK 參考臂

從 `knowledge/` 執行（SDK 為測試依賴，產品本身不需要安裝）：

```sh
python3 kb.py --corpus fixtures/corpus-2026-12-25.jsonl validate
python3 kb.py --corpus fixtures/corpus-2026-12-25.jsonl --db /tmp/kb-acceptance-2026-12-25.sqlite build
python3 acceptance/sdk_reference.py /tmp/kb-sdk-reference-new --corpus fixtures/corpus-2026-12-25.jsonl --db /tmp/kb-acceptance-2026-12-25.sqlite
python3 acceptance/score.py /tmp/kb-sdk-reference-new/answer.json --trace /tmp/kb-sdk-reference-new/trace.jsonl
python3 -m unittest test_acceptance -v
```

此 reference 用實際官方 MCP SDK 1.29.0 連線、取回四頁清單及一個完整投影，故意用 64 個 0 的 revision 再查一次並確認 tool error；語意欄位是測試程式對實際回傳 claim 的固定斷言，不是 LLM 推理。可查看 `reference-sdk/` 的真實傳輸 trace 與評分。

如果 corpus 因研究擴充而更改，**不要**自動製造新答案然後以相同測試冒充既有真值。使用上方隨附的固定語料與獨立索引，不覆寫正式知識庫的 corpus 或 index；所有參考臂與啟動器呼叫均明確傳入 `--corpus` 及 `--db`，並檢查 oracle SHA。評估新語料需新版本 oracle。

## Codex CLI 實際模型（自願執行）

```sh
# 預覽命令，不啟動 model、不寫輸出目錄
python3 acceptance/run_codex.py /tmp/kb-codex-guided --arm guided --corpus fixtures/corpus-2026-12-25.jsonl --db /tmp/kb-acceptance-2026-12-25.sqlite
# 明確 opt-in，使用現有、已授權的 Codex 帳號或模型。會消耗其額度，API 可能計費。
python3 acceptance/run_codex.py /tmp/kb-codex-guided --arm guided --corpus fixtures/corpus-2026-12-25.jsonl --db /tmp/kb-acceptance-2026-12-25.sqlite --execute
python3 acceptance/run_codex.py /tmp/kb-codex-unguided --arm unguided --corpus fixtures/corpus-2026-12-25.jsonl --db /tmp/kb-acceptance-2026-12-25.sqlite --execute
```

Launcher 不改 Codex 全域設定、不搬移憑證、不安裝外部工具、不設定 trust、不允許無 sandbox 執行；使用空目錄、read-only sandbox、never approval、ephemeral、忽略 user config、明確 MCP stdio 及 JSON schema，限制單次 180 秒。可選 `--model` 指定現有帳號合法可用模型，預設使用 CLI 預設。以 [OpenAI Cookbook 的非互動評測方式](https://developers.openai.com/cookbook/examples/codex/iterating-development-workflows-with-codex) 為參考。CLI 版本可能有異，請勿為了跑通而關閉 sandbox 或繞過環境限制。

`result.json` 顯示 exit code、answer/trace/event 實際 bytes（空檔不是成果）、判定和耗時。原始 client events/stderr 只留本機（可能包含環境資料）；先檢查 `events.jsonl` 有真實 model turn/tool events 且未呼叫其他工具，確認實際模型版本（不確定則標未知），才標為模型驗收。若 CLI 初始化失敗、需核准、額度或服務阻塞，判定 blocked，不是一個模型答錯的樣本。

## Claude Code（同一固定 oracle，手動連線方式）

依 [Claude Code MCP](https://code.claude.com/docs/en/mcp) 及 [CLI reference](https://code.claude.com/docs/en/cli-reference)，自行在已授權的隔離測試環境使用新、空的工作目錄，把 `shared_knowledge` MCP 的 command 指定為實際 Python 絕對路徑，arguments 為：
`[/absolute/path/knowledge/acceptance/audited_mcp.py, --corpus, /absolute/path/knowledge/fixtures/corpus-2026-12-25.jsonl, --db, /tmp/kb-acceptance-2026-12-25.sqlite, --trace, /absolute/path/new-trace.jsonl]`。
必須先依 SDK 參考臂的方式，以固定語料建立可信、匹配 oracle 的獨立索引；trace 檔不得已存在。不要關閉宿主的權限或 sandbox。使用 `task.md` 或 `task-unguided.md`，附上 `answer.schema.json` 內容，不提供 oracle；將 Agent 最終 JSON 存為局部 `answer.json`，再用 `score.py answer.json --trace new-trace.jsonl`。只允許本 MCP 查詢，所有其他工具拒絕，使用 client 的記錄確認 model 與實際工具行為；若無法提供完整 evidence，不把手工答案冒充 Claude 結果。

目前未安裝 Claude Code CLI，以上是聯接說明而非已實測 Claude CLI。Codex launcher 的預覽及一次明確 opt-in 啟動嘗試完成，模型未啟動；具體環境錯誤見下方。

## 2026-12-25 測試結果與研究定位

- 真實 SDK 參考臂通過 8/8 方法、9/9 路徑、4 分頁、1 projection、1 stale error；7 個 tools/call（含列 topic），本機整體約 193 ms（含 subprocess/stdio 初始化），wire 回應 50,002 UTF-8 bytes（包含 structuredContent 與 text 重複，不是模型實際 token/context 或端到端模型時間）。`reference-sdk/` 是固定此次實測。
- 12 個答案及 9 個 trace 負向 mutation 皆拒絕；整體 47 項 unittest（原 43 + 4 新測試組）Python 3.12.16、MCP SDK 1.29.0 無 skip。未變更 canonical corpus、schema、core、index format 或正式 MCP server。
- Codex CLI 0.172.0-alpha.2 查得 ChatGPT 登入狀態，但 read-only ephemeral 啟動在 in-process app-server 初始化失敗：`Read-only file system (os error 30)`。0 筆 model events、0 MCP calls；改用可寫空白 CODEX_HOME 的唯讀登入狀態檢查結果未登入，沒有搬移憑證或降低 sandbox。Claude Code 不在測試環境。**兩者模型驗收尚未完成。**
- [ActiveTool Discovery v1](https://arxiv.org/abs/2612.22756v1) 作者對其工具選擇實驗報告，明確引導與自由選擇的前提能力選擇率有顯著差異；[MCP-Atlas v1](https://arxiv.org/abs/2602.00933v1) 將自然語言任務的工具尋找、執行及最終主張分開評估。這支持 guided/unguided 與 answer/trace 獨立記分；**不是**把外部論文數字視為本文模型成績或保證。下一步：取得授權可執行的現有 Agent 後，在固定 oracle 比較兩臂；提升大規模索引與 version/scope 查詢後再做新固定驗收、勿改動舊真值。
