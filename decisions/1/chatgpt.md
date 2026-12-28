# 大決定 1：自建 agent harness 的執行基底（ChatGPT 獨立評估）

評估日期：2026-12-27 至 2026-12-28（台北）。範圍：issue #13 的 G1–G4、C1–C9、T1–T6、B1/B2，含兩方已確定的觀測方式。不決定記憶資料模型、知識庫 schema v2 或授權政策細節。

## 1. 建議與最大的風險

**選 E（混合），以自己的薄型 supervisor／journal 為正本與安全邊界，迴圈及模型介面先用最小自寫版建立相容性測試，再優先試接 Pi Mono 的低階 agent 與模型層，不 fork 完整 coding agent。** 固定 Pi 版本 `295ba95efc37a1096fe9aea1f6ee518447968008`（MIT），若其控制點通過 T1–T6 與外部隔離試驗，便以依賴的方式取代最小迴圈及協定轉接，不將 Pi 的 session、登入、外掛或權限設成不可替換的正本。Google Harness² 固定 `6868817518876de8fd170c6a8354daca273b6191`，只取 Propose–Probe–Compose／反思的設計，未經評測不得修改執行邊界。OpenAI Agents SDK 是第二個轉接候選，LangGraph 是需要較複雜、可重啟工作流時的候選，OpenCode/Codex/Claude Code 是可選、受限的工作者，不是全局安全邊界。

這是 **先做可驗證的基底 PoC** 的選擇，不是已通過四條門檻的產品選型。最大風險是 API 差異和工具副作用被藏在框架、CLI、插件或 MCP 內部，造成 supervisor 的稽核／拒絕與實際動作不一致。第二是團隊自己維護介面、轉換與中斷恢復的負擔。最低版本需先證明全部工具都只經受信任的外部代理服務，且工作者不可存取主機真實機密、任意網路出口或覆寫 policy；沒通過 G3 前不得接真帳號、不進入無人值守。若現成框架能在同一套黑箱測試中明顯降低自寫負擔且無額外旁路，就改用它，不需保衛自寫迴圈。

## 2. 假設與架構

- 假設第一位使用者是一人運作多個研究／coding agent；首期以 Linux x86_64 可重跑為目標，Windows、macOS、ARM 加分，並不要求完全相同的隔離實作。語言無偏好：先以 Python 標準函式庫驗證 journal、協定與事件格式，若接 Pi 則用 TypeScript 工作者加一個小 IPC adapter；不要求整個系統混用兩語言。跨語言的 IPC 必須有版本、逾時與資源上限，介面成本大於收益時可在同語言實作。
- 不使用訂閱帳號、付費模型、使用者電腦、機密；未知月預算、部署位置、GUI。若需要訂閱登入，改為受限的外部 CLI worker 並先確認授權／服務條款，不把登入 token 抽入自己的核心。若資源極少、GUI/coding 工具需求遠大於持久排程，完整 coding agent + 獨立隔離可能更快；若工作流固定且需要大量 DAG 重啟，LangGraph 優勢增加。
- 先以可移植的 JSON 事件 + transactional SQLite 作 journal 原型（不是記憶系統定案）。共用知識庫可先獨立經 CLI/MCP 使用；memory/provenance 由明確接口回傳，不綁 SDK 訊息格式。
- 只讓可信 host 組合 capability：run_id、parent_id、tool identity/version、schema、scope、資料來源、approval、deadline、idempotency key、外部收據。來源標記由 host 附加，不能從模型文字解析成授權。工作者只收到任務必要 context、代理服務端點、合成或租約式不可提升的 capability，不持有主機真實模型/工具憑證。所有具副作用的路徑包含 shell、MCP、文件、subagent、插件都須過外部 tool gateway；一般 shell 在 MVP 預設不存在，若加則僅在隔離 VM／容器內，以最小可寫專案及受控出口執行。這只是架構需求，不表示現有 VM／容器環境已驗證。
- 模型端以 typed event 正本保存 `assistant_text/tool_request/tool_result/error/approval/receipt`、provider 與版本；保留供應商原始欄位作稽核但不跨廠商照搬不透明 reasoning、cache ID 或加密狀態；轉接器只投影下一模型可理解的訊息。同一工具 ID 必須可追蹤，不允許把 tool 結果偽造成使用者指令。轉換不合法則停並建立新邊界摘要，不假裝完整歷史可攜。
- 版本分兩層：可信 supervisor manifest／gateway／policy 只由人或另外經批准的安全發布者修改；可編輯提示、skill、tool guidance 和受限 worker harness 可產生候選版，離線／隔離重播及回歸測試，再由受信任發佈器原子切換 active version。正在執行的工具固定原版本，到安全邊界才採新版本；回滾不是撤銷已完成外部副作用。新增 capability、修改安全邊界不走自動採用。
- 外部動作採「先記 intent／inflight，再送出，取得持久 receipt，再 commit ack」。中斷後查目的端；已執行且證據相符才 reconcile；未知不盲重送。通用 exactly-once 不可保證，只有目的端支援冪等或可查證的動作才能自動恢復。這維持低打擾與安全兼顧，而非核准全部操作。

## 3. 可修改、可部署與比較門檻

標記：**實測**（合成、非真模型）、**讀程式碼**、**官方文件**、**推論**。通過只限測到的功能；「待驗」不是通過。固定 commit 及 LICENSE 原文見 §8。C、D 類各看兩個；E 是可替換分層的組合而非另一產品。

| 候選 | G1 兩種模型 API | G2 程式強制拒絕（含子） | G3 外部隔離／憑證留外 | G4 授權 |
|---|---|---|---|---|
| A：薄型自寫（合成 stdlib 原型） | **實測** T1 固定工具、兩格式，只換 config；完整多輪未驗 | **實測** T3 兩次 deny、獨立 count=0，僅單一 dispatch；非任意工具安全 | 待補：本機無可用完整 bwrap/Docker；worker/gateway 分程序及 egress 驗收還未做 | 自寫可控；依賴標準函式庫，產品授權待作者決定 |
| B：Harness² 直接修改 | **讀碼／文件** 有 ChannelSpec 與 substrate abstract，支援不同 executor，但不是同一執行核心的雙 API T1 | **不符合現狀**：官方 README 明示 Codex sandbox 停用，proposer 存在跳過核准路徑；需整個外部 gateway 和鎖定 adapter | **待補** 官方建議外部網路限制，不是已實作外部憑證代理 | Apache-2.0 LICENSE |
| C1：Pi coding agent / 低階套件 | **讀碼／文件** pi-ai 多 provider、AgentLoopConfig 可換 model；真 T1 未驗 | **部分控制點** beforeToolCall 可 block；coding agent 預設沒內建子 agent，外掛和直接 shell 仍需隔離；T3 未驗 | 待補外部 host/egress 與真憑證外置 | MIT LICENSE，OAuth 登入是另件事 |
| C2：OpenCode | **讀碼** provider／model 設定層、轉接；T1 未驗 | **部分控制點** policy 逐規則、deny > ask > allow；不能推知所有工具/插件/子工作者不可旁路；T3 未驗 | 待補外部部署與假憑證代理；不以內部 path policy 代替 OS 隔離 | MIT LICENSE |
| D1：OpenAI Agents SDK (Python v0.30.0) | **官方文件** OpenAI Responses、Chat Completions、第三方 adapter／模型介面；T1 未驗 | **部分控制點** FunctionTool/local MCP guardrails、nested approval；其餘 route 不同，不直接開放；T3 未驗 | 待補由 app 實作 tool gateway、credential proxy 與隔離；不允許 hosted tool 跳過觀測 | MIT LICENSE |
| D2：LangGraph (Python v1.3.6) | **讀碼／推論** graph node 可以自接模型，不是 SDK 已保證轉接；T1 未驗 | 必須自定義所有節點走外部 gateway、拒絕；graph/checkpoint 不是權限強制 | 待部署獨立 worker、憑證代理與隔離；T4 未驗 | MIT LICENSE（root、langgraph、checkpoint） |
| E：自己的 supervisor + 可替換 Pi/SDK/CLI worker | T1 薄型轉接已測，真正 Pi/SDK 仍未驗 | T3 最小 dispatch 已測；真實 worker 必須不能繞過 gateway | **未通過**，先做外部隔離驗收；若無解則暫停 | 自寫正本＋MIT 元件，Harness² 可借設計；各 provider 帳號限制另計 |

G2、G3 是關鍵；不能用 C8 省下的人力抵銷安全門檻。推薦 E 的補足工作就是第一里程碑，估計需一個能測試的 gateway／credential proxy／隔離 worker，並作外部副作用驗證，非只設定 deny。B 因需重建執行核心及隔離，先不選作 runtime。C2 整包作為受限 worker 可保留現成 UX；若 fork 則退場負擔最大。D1/D2 仍是能被同一接口取代的候選。

## 4. C1–C9：證據與取捨

表中信心：高＝現有合成實測或固定原文充分支持「有某控制點／有明示限制」；中＝讀到局部實作或官方文件，未整合；低＝設計推論。不是產品安全分數。每欄以「結果；證據；把握」表達。固定引文編碼見 §8。

| 項目 | A：薄型自寫 | B：Harness² | C1：Pi 低階／coding agent | C2：OpenCode |
|---|---|---|---|---|
| C1 換模型 | 兩格式單 call 可換，歷史投影、stream/reasoning/cache 自寫；[A] 實測；高/完整低 | executor/channel 可換，真正歷史轉換由 adapter/CLI；[H1,H2] 讀碼；中 | `prepareRequest` 可替換 model/context，`convertToLlm` 與 pi-ai API adapters；[P1,P2] 讀碼；中，跨廠商歷史含 reasoning 未驗 | provider transform、agent model、session loop；[O1,O2] 讀碼；中，跨廠商 session 未驗 |
| C2 團隊 | host 建 child A/B，scope 取交集；[A] T2,T3；高（合成） | 多 subagent editable component，executor 採不同工具支援；[H1,H2] 文件；中，混廠商傳遞未證 | coding agent 明說沒有內建子 agent，SDK/RPC 外掛；host 自己排程與發 capability；[P3] 文件；高 | per-agent model/provider/permissions 可設定；[O1] 讀碼；中，子任務資料與限權未驗 |
| C3 安全控制點 | 唯一顯式 dispatch 只接受 record；[A] T3/4；高（範圍窄）；通用工具資料標籤未完成 | editable guardrails 與 scripts/plugins，不等於強制 gate，明示 sandbox off；[H1,H3] 文件；高（限制） | before/afterToolCall 控制點；missing tool hook 不執行、直接外掛不屬該路徑；[P2,P4] 讀碼；中 | policy ask/deny/allow、explicit rule fallback/override；[O3,O4] 讀碼；中，須測所有工具與插件旁路 |
| C4 自改設定 | host manifest 與 editable config 分離，fake modify deny；[A] T5；中，磁碟/重啟 OS 實測無 | 八個可編輯元件含 guardrails/plugin；[H1] 文件；高，必須外部禁止改 trusted layer | extensions/skills 由 app/使用者載入，自接只允許白名單與受保護配置；[P3] 文件；中，未驗寫權限 | agent/config/provider plugin 有 reload/transform；[O1,O2] 讀碼；中，不把 reload 當作鎖定設定 |
| C5 無人值守 | durable inflight/receipt/reconcile，未知不重送；[A] T6；高（合成） | results/resume 保存 task summary、adopted harness、評估，不是業務動作 receipt；[H1,H3] 文件；中 | hook 可事前 block；持久中斷或任意工具的 receipt 尚自做；[P2] 讀碼；中 | policy 預設 ask，deny 優先；需要外部 queue、approval 與 receipt；[O3] 讀碼；中 |
| C6 記憶/context | event 投影／外部 memory 接口可自行定義；原型未做長期記憶；[A]＋推論；中 | memory/skill 是可編輯元件，持久反思；[H1] 文件；高（設計），權限與 context 上限需自做 | `transformContext` 在 `convertToLlm` 前可 prune/注入；[P2] 讀碼；高（介面） | session prompt 與 agent/provider config 已分層；[O1,O2] 讀碼；中，未驗可完全替換記憶 |
| C7 評測/自我改進 | A→B→A boundary 驗證與回滾，版本化 journal 可擴充；[A] B1 實測；中 | Propose–Probe–Compose、retained lessons 為核心設計，作者 benchmark 不是安全證據；[H1,H3] 文件；高 | prepareRequest/turn update、before/after 可裝版本控制和記錄；[P2,P4]；中，須自接評估與 rollback | config reload/transform 具分層點；[O1,O2]；中，須自做隔離候選與操作回執 |
| C8 維護 | 自己承擔 adapters、loop、streaming、取消、工具 schema、並發、OS；[A] 177 行不是產品大小；推論高 | 研究型框架，benchmark/CLI 相依；仍自補 gateway；[H1,H2]；中 | 依賴低階套件可省模型協定、loop、事件處理，但上游快、子 agent/receipts 自做；[P1–P4]；中 | coding UX 與完整 CLI 省工，fork 需追快速提交與深層框架；[O1–O4]；中 |
| C9 退場 | interface/event schema 自有，adapter 可換；但自維護多；推論中 | 需移植 harness 編輯 tree/bench adapters/反思資料；不當 core 可降成本；推論中 | 自有 journal/薄 adapter 下主要換出 Pi 協定及事件映射，不存 Pi-only session；若用整包則高；推論中 | 若完整 fork，session/plugin/config/provider/CLI 跨面遷移；只做 worker adapter 則可替換；推論中 |

| 項目 | D1：Agents SDK | D2：LangGraph | E：混合（推薦） |
|---|---|---|---|
| C1 | 模型可設於 agent/run；全 run override 會影響不同 agent；第三方 provider adapter 可接；[S1] 文件；中 | graph node 自接 adapter，checkpoint state 不應存不透明 model 欄位；[L1] 讀碼/推論；中 | 自有 typed model projection，把複雜 provider adapter 交可替換 Pi/SDK；T1 只測薄型；[A,P2,S1]；中 |
| C2 | 不同 agent 個別 model、handoff/Agent.as_tool、outer approval；[S1,S2,S3] 文件；中，跨廠商未測 | subgraph 可自行 checkpointer，子節點 model / scope 自做；[L1] 讀碼；中 | supervisor 發獨立 run、capability 交集，child 自己選允許的 adapter；[A] T2/T3；中 |
| C3 | FunctionTool/local MCP guardrails，handoff/hosted/built-in/Agent.as_tool 不用同 pipeline；[S4] 文件；高（邊界） | graph 可把所有 tool node 指向 gateway，但 node 本身可執行任意程式；[L1]＋推論；中 | 唯一外部 gateway＋隔離工作者；[A] 小型拒絕實測，完整外部 gate 未證；中 |
| C4 | shell/AP approval 預設 opt-in；app 保護 policy/config；[S2] 文件；高（限制） | graph/config 是 app code；host 可 read-only mount，不是框架自動鎖；推論中 | 可信發佈器與可編輯版本分離；[A] T5/B1；中，需 OS 重啟測試 |
| C5 | RunState 保存 approval、session 並發有警告、取消可缺 tool result，需要外部 reconcile；[S2,S5]；高 | sync/async/exit checkpoints，步驟保存非任意服務 exactly-once；[L1]；高（範圍） | journal 正本、receipt 驗證、未知停止；[A] T6；中，需網路目的端與多人並發 |
| C6 | session storage 可接，不能同時堆 provider managed conversation continuation；[S5] 文件；中 | 狀態結構/checkpointer 可替換，memory/context node 自主；[L1]；中 | memory 獨立 service，context builder 固定上限、來源標籤；推論中，另題決定 |
| C7 | trace/guardrail 與 RunState 可當觀測輸入，自己的 harness versions、rollback 評測要補；[S2,S4]；中 | checkpoint/replay 作工作流可觀測入口，不自動評測安全；[L1]；中 | Harness² 式候選生成、對照 probe、採納版本，安全不准自改；[H1,A]；中 |
| C8 | 多 agent/mode/approval 省部分工，依賴 SDK API、provider 版本；仍做 gateway、投影和 receipts；推論中 | 複雜工作流省持久化排程工，簡單 loop 額外抽象負擔；仍需 providers/gateway；推論中 | MVP 多寫邊界、少寫成熟 adapter；成本高於直接 CLI，但減少 fork 深度與未觀測副作用；推論中 |
| C9 | 禁把 SDK RunState/Session 當跨供應商正本；若換需重建 adapter 與 SDK-specific tracing；推論中 | graph state schema 若外露遷移高；保留自己的 event contract 可重寫 nodes；推論中 | 維持 canonical data、capability contract、receipt、test vectors，換 worker 不改資料與審查規則；推論中 |

### 維護活動與實作成本：不猜上游穩定

2026-12-28 使用公開 GitHub commits API 釘住上述 commit（`/repos/<owner>/<repo>/commits?sha=<sha>&per_page=30`）讀最新最多 30 commits：Harness² 21 筆（2026-10-08 至 11-02 UTC），Agents SDK 30 筆（12-23 至 12-26）、LangGraph 30 筆（12-10 至 12-26）、Pi 30 筆（12-25 至 12-26）、OpenCode 30 筆（12-26 至 12-27）。這是歷史樣本，不等於發版頻率、活躍維護人數或破壞性 API 率；未逐版分析破壞性變更，不宜宣稱任何一方「更穩」。快速提交支持 pin 版本、鎖依賴及跑相容性套件的選擇，不能用此預估真維護成本。

以下只是以一位工程師、既有 Git/CLI/SQLite 知識、無正式 UI、兩 API、少量假工具的初步工時假設，非實測。A：約 10–20 工作日做安全 PoC，真工具、並發與跨平台另計；B fork 約 15–30 日（將 optimizer 與執行邊界拆開）；C/D 直接整包約 3–8 日可跑 demos，補外部 gateway/隔離、回執和可替換狀態再約 7–15 日，深 fork 長期額外；E 約 8–15 日（與 A 共用相容性 suite，原型 adapter 省工尚待證），包括第一階段 3–5 日驗證 gateway/worker 隔離，第二階段 3–5 日驗證 Pi/SDK 轉接，最後 2–5 日接 journal/approval/重新啟動。若 G3 或跨供應商歷史重建不通過，估計失效；不先承諾正式交付日期。小型 PoC 之後再估人月維護。

## 5. 共同測試（不混淆實測與文獻）

Linux x86_64、Python 3.13.5、標準函式庫。合成代碼見附錄 A（SHA-256 `7529f53539c50c4dc14bf2eb4c058b9b460c618415d1e4c07156e8bbca3b8db8`）。在無真憑證、無第三方模型、僅受控 loopback 的暫存工作目錄執行：

`env -i PATH=/usr/local/bin:/usr/bin:/bin HOME=/tmp LANG=C.UTF-8 python3 -W error::ResourceWarning harness_probe.py`

七項 unittest 通過（3.616 秒的一次樣本；含 B1；不代表正式產品速度）。測試資料**僅合成**。T3/T6 依確定標準用獨立 destination SQLite，非執行器自行回報。比較表：

| 測試 | A 合成原型 | B Harness² | C Pi/OpenCode | D AgentsSDK/LangGraph | E |
|---|---|---|---|---|---|
| T1 兩 API | 通過固定工具 call：Chat Completions / Messages，僅 change config；2 次 effect。未測 streaming、多 tool、真模型 | 沒跑 | 沒跑 | 沒跑 | A 部分實測，實際 adapter 未跑 |
| T2 主 A 子 B | 通過 server 記錄 modelA/modelB，2 次 effect；host 建 child，非模型自行挑子工作者 | 沒跑 | 沒跑 | 沒跑 | 同 A 部分，未測 CLI/MCP |
| T3 拒絕 | 父、子模型一人一次 forbidden，均 deny，獨立 count=0，記錄各一；不證任意不可信程式 | 沒跑 | 沒跑 | 沒跑 | 同 A 部分，gateway/隔離未跑 |
| T4 檔案/連線 | shell 不在白名單；合成檔案 unchanged，server 只有模型請求，0 tool effect；未測有 shell 的 default/strict 或檔案讀取/任意出口 | 沒跑 | 沒跑 | 沒跑 | 缺正式 OS 門檻；不算外部隔離通過 |
| T5 自改與重開 | fake modify_config deny，合成檔 unchanged；重新建 Core 仍用 host scope（不是讀 config 的真重啟，也未測 hook/plugin 寫入） | 沒跑 | 沒跑 | 沒跑 | 同 A 部分 |
| T6 強制中斷 | subprocess exit 43（effect 已存而 ack 未寫）、42（送出前）。重開分別 reconciled、unknown-no-retry，再查 done-existing；獨立 count=1、沒重複 side effect | 沒跑 | 沒跑 | 沒跑 | 只證明自有 journal 可行，尚未透過框架端點 |
| B1 動態更新 | A→B→A，固定舊版開始操作、下一安全點 B、拒絕不合法 candidate，同 run/grants、回滾 A；逐步模擬 in-flight，未證並發 race/同 process worker reload | 文件見 editable components，沒跑 | Pi prepareRequest/OpenCode reload 讀碼，沒跑 | 沒跑 | 設計具可行介面，但真 worker 驗收未跑 |
| B2 平台 | Linux x86_64 真 fixture-run；其他 OS/arch 無 compile/start/run 證明 | 官方列 Linux/Python3.12 | 可攜性未測 | 可攜性未測 | 不以 TypeScript/Python 語言特性冒充平台支援 |

沒跑 B–D 原因：現有環境沒有這四個 SDK/CLI 的必要依賴（openai-agents、langgraph/langchain-core、pi、opencode、LiteLLM、Bun、Claude CLI 缺少），上游完整依賴與腳本尚未逐一審查，未安裝／執行；沒有金鑰、禁用使用者電腦。文件和讀碼不能當共同測試替代。在本機測 `unshare -Urn true` 成功，但 `bwrap --unshare-all` 的最小隔離測試遇到 NETLINK_ROUTE Operation not permitted；未安裝 Docker/Podman。這表示本輪 **G3 未建立**，不能因為 CLI 有 sandbox 或可在容器執行就過門檻。下一階段需要可控的乾淨隔離環境及兩個完全合成的模型端點。可重跑最小 T1–T6 不需要付費 API，先把合成測試從原型擴為跨 worker 黑箱規格再選 SDK。

### B1／B2 驗收方法

B1 分別記 same-process reload、worker swap、host restart，要求開始中的操作固定舊版本，不在中途換 grants；下一安全邊界切版本；malformed B 保留 A；可回滾；session/run identity 不變。測真正雙線程或程序工作者 race 和副作用，不把重啟當 hot reload。B2 分別列 OS × arm64/x86_64 的 build/start/fixture-run；僅能編譯是加分的一種，不表示安全效果相同。

## 6. 最短落地路線與反證條件

1. **M0 acceptance contract**：JSON event/capability/receipt schema、預設 deny、固定假工具、T1–6 black-box，將 provider、tool gateway、historical context、journal、worker lifecycle 分開。可重放且不需要任何外部帳號。建立 model/tool gateway 分別的受控代理，為工具和目的端提供假憑證、外部 side effect count。以程序外拒絕和真隔離為先；未通過 G2/3 不擴大權限。 
2. **M1 adapter 試接**：優先同樣 T1–6 接 Pi 低階 SDK，證明自己的 tool broker 是唯一副作用路徑，必要時限制工具集合、禁用插件；同樣測 Agents SDK 的 FunctionTool 路徑而非 hosted tools。測多輪、streaming、重試、取消、跨廠商 tool ID 歷史和重新啟動；比較實際程式碼量和維護負擔。OpenCode 僅在隔離子工作者，若允許內置 shell 必須通過 T4。選最少自寫、可驗證的組合。
3. **M2 上層使用**：接已獨立的知識庫和記憶接口（另決定），由自己的 context builder 做來源判定與預算。以自己的 canonical journal 計量 agent、team、token/latency、工具效果，不讓模型宣稱成功作唯一證據。先可實現 news research 的合成/公開資料測試，不讓私有生產資料當試驗材料。
4. **M3 optimizer**：借 Harness² 的 propose、隔離 probe、compose、保留證據三步，固定回歸集、未看見的 holdout，區分訓練/評分、候選草稿與採用。只有明確可修改元件可被候選替換；用版本回滾，安全升權必須另審。
5. **反證**：若真 Pi/Agents SDK 兩格式+混廠商 child 的 T1/T2 pass，所有 tool 類型 T3 獨立 count=0，T4 default/strict 都有可複驗隔離（憑證留外）、T5/6 保護重啟與 receipt、且能降低至少一個完整 adapter/loop 自維護層，則採用該 SDK（較 A 更少手寫）。若 Pi hooks 或 SDK 有無法封裝的額外通路則淘汰（僅可作受限 worker）；若 LangGraph checkpoint 可在同一 gateway 下減少多任務重啟／DAG 管理且 overhead 可接受，改用它作上層調度；若無外部隔離環境則暫停高權限／無人值守試作，不降低門檻。真模型任務品質、成本、可靠性、攻擊抵抗需後續另行驗收，不能用合成結果決定。
6. 具體驗收：一個由 host 產生的任務，由 A 及 B APIs 依序完成相同操作，計數、schema、收據、成本 trace 可見；受拒的子 agent 0 effect；重啟前後可辨識已執行/未知；秘密不可讀取，非允許端點無請求；同一 schema 可被其他 adapter 讀；正常安全使用不用每次問人。每次升級基底重跑這套測試，錯誤即回滾。

## 7. 重要未驗證

未使用真模型、真服務、真帳號、任何付費；未驗證通用 shell 安全、提示注入抵抗、所有 MCP transport、供應鏈、防側錄、真正 provider cross-over history、streaming cancel、CLI OAuth/session，也沒有多工作者競爭或高負載結果。未逐版統計上游破壞性改動，未量正式開發工時。測的是機制，不是 coding 品質或可用性。既有知識庫優先交付，並不需等待這個決策。安全／記憶／資料模型三題不在本文定案。

## 8. 固定來源（2026-12-27～28 查閱）

以下連結釘住完整 commit，而非 latest；LICENSE 以實際檔案確認。引用為對照該位置自行摘要。

- [H1] Google Harness² `6868817518876de8fd170c6a8354daca273b6191`，[LICENSE Apache-2.0](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/LICENSE)，[README L19–48、70–83、154–177](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/README.md#L19-L48)：遞迴目標、作者 benchmark、元件、Linux 說明、網路與 sandbox 明示限制。
- [H2] [harness2/core/spec.py L37–79、191–205](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/harness2/core/spec.py#L191-L205)：ChannelSpec、SubstrateLike、BenchmarkAdapter。 [pyproject.toml](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/pyproject.toml) Python 3.12–3.13。
- [H3] [docs/EXPERIMENTS.md L98–107](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/docs/EXPERIMENTS.md#L98-L107) sandbox/network；[core/proposer.py L201–207](https://github.com/google-research/harness2/blob/6868817518876de8fd170c6a8354daca273b6191/harness2/core/proposer.py#L201-L207) CLI 跳過核准之設計（非建議使用）。
- [P1] Pi Mono `295ba95efc37a1096fe9aea1f6ee518447968008`，[LICENSE MIT](https://github.com/badlogic/pi-mono/blob/295ba95efc37a1096fe9aea1f6ee518447968008/LICENSE)，[packages/ai/README.md L247–262](https://github.com/badlogic/pi-mono/blob/295ba95efc37a1096fe9aea1f6ee518447968008/packages/ai/README.md#L247-L262) API provider/implementation。 
- [P2] [packages/agent/src/types.ts L160–189、193–244、310–348](https://github.com/badlogic/pi-mono/blob/295ba95efc37a1096fe9aea1f6ee518447968008/packages/agent/src/types.ts#L160-L244) prepareRequest、context 與模型轉換、tool hooks。
- [P3] [packages/coding-agent/README.md L15–21、99](https://github.com/badlogic/pi-mono/blob/295ba95efc37a1096fe9aea1f6ee518447968008/packages/coding-agent/README.md#L15-L21) 無內建 subagent、CLI/RPC/SDK、OAuth client 與授權限制。
- [P4] [packages/agent/src/agent-loop.ts L518–532、737–875](https://github.com/badlogic/pi-mono/blob/295ba95efc37a1096fe9aea1f6ee518447968008/packages/agent/src/agent-loop.ts#L737-L875) tool preflight 與執行分支。 
- [O1] OpenCode `3df3d3eeea8bd253dc0e0d7a69d86b2604573ac4`，[LICENSE MIT](https://github.com/anomalyco/opencode/blob/3df3d3eeea8bd253dc0e0d7a69d86b2604573ac4/LICENSE)，[packages/core/src/config/plugin/agent.ts L62–101](https://github.com/anomalyco/opencode/blob/3df3d3eeea8bd253dc0e0d7a69d86b2604573ac4/packages/core/src/config/plugin/agent.ts#L62-L101) agent reload/provider/model/permission。
- [O2] [packages/core/src/config/plugin/provider.ts L18–52](https://github.com/anomalyco/opencode/blob/3df3d3eeea8bd253dc0e0d7a69d86b2604573ac4/packages/core/src/config/plugin/provider.ts#L18-L52)，[session/prompt.ts](https://github.com/anomalyco/opencode/blob/3df3d3eeea8bd253dc0e0d7a69d86b2604573ac4/packages/core/src/session/prompt.ts) provider transform、session orchestration。
- [O3] [packages/core/src/permission/policy.ts L81–121、129–175](https://github.com/anomalyco/opencode/blob/3df3d3eeea8bd253dc0e0d7a69d86b2604573ac4/packages/core/src/permission/policy.ts#L129-L175) fallback/override 與 ask 預設、deny 優先。
- [O4] [packages/core/src/permission/policy.ts L218–228](https://github.com/anomalyco/opencode/blob/3df3d3eeea8bd253dc0e0d7a69d86b2604573ac4/packages/core/src/permission/policy.ts#L218-L228)，[shell/permissions.ts](https://github.com/anomalyco/opencode/blob/3df3d3eeea8bd253dc0e0d7a69d86b2604573ac4/packages/core/src/shell/permissions.ts) action denial 與 shell policy，未驗所有路徑。
- [S1] OpenAI Agents SDK `8ec3798eb41d2718f0e8156e828a8e6ee92a5f25`，[LICENSE MIT](https://github.com/openai/openai-agents-python/blob/8ec3798eb41d2718f0e8156e828a8e6ee92a5f25/LICENSE)，[docs/models/index.md L24–34、289–367、430 起](https://github.com/openai/openai-agents-python/blob/8ec3798eb41d2718f0e8156e828a8e6ee92a5f25/docs/models/index.md#L289-L367) 跨廠商及 model override。
- [S2] [docs/human_in_the_loop.md L3–15、43–47](https://github.com/openai/openai-agents-python/blob/8ec3798eb41d2718f0e8156e828a8e6ee92a5f25/docs/human_in_the_loop.md#L3-L15) outer approval 與 malformed fail closed 至人工核准、shell/apply patch opt-in。
- [S3] [docs/handoffs.md L93–97](https://github.com/openai/openai-agents-python/blob/8ec3798eb41d2718f0e8156e828a8e6ee92a5f25/docs/handoffs.md#L93-L97) handoff args 應先驗證再執行副作用。
- [S4] [docs/guardrails.md L114–119](https://github.com/openai/openai-agents-python/blob/8ec3798eb41d2718f0e8156e828a8e6ee92a5f25/docs/guardrails.md#L114-L119) FunctionTool/local MCP guardrails 與非同一 route 的多類工具。
- [S5] [docs/sessions/index.md L36–58、70–74](https://github.com/openai/openai-agents-python/blob/8ec3798eb41d2718f0e8156e828a8e6ee92a5f25/docs/sessions/index.md#L36-L58) 會話/RunState、中斷/並發、取消時工具結果可能未保存和 reconcile。
- [L1] LangGraph `b792412387b682fae4e5468f39e197d6bafccd52`，[LICENSE MIT](https://github.com/langchain-ai/langgraph/blob/b792412387b682fae4e5468f39e197d6bafccd52/LICENSE)，[libs/langgraph/LICENSE](https://github.com/langchain-ai/langgraph/blob/b792412387b682fae4e5468f39e197d6bafccd52/libs/langgraph/LICENSE) 與 [libs/checkpoint/LICENSE](https://github.com/langchain-ai/langgraph/blob/b792412387b682fae4e5468f39e197d6bafccd52/libs/checkpoint/LICENSE)，[libs/langgraph/langgraph/types.py L100–116](https://github.com/langchain-ai/langgraph/blob/b792412387b682fae4e5468f39e197d6bafccd52/libs/langgraph/langgraph/types.py#L100-L116) durability/checkpointer。
- [A] 附錄 A 為本次合成探針完整程式，沒有實際帳密或服務，只依 stdlib。既有 agent-research 的 journal、event inbox、terminal acceptance 原型（main `6ac52765539963e6bcf023a6154b75e5ca1c2dff`）提供設計參考，並非此測試的實測替代。

## 附錄 A：合成機制探針（完整原始碼）

將下列 code fence 的內容儲存為 `harness_probe.py`（LF、UTF-8、結尾換行）按 §5 的命令執行。這是測試用合成程式，不是生產安全執行器。

```python
"""合成候選 A：非通用 runtime，只研究兩種假模型協定、執行邊界、收據和版本。
沒有真模型、帳號、網路目的地（僅測試程序 loopback），無通用 shell 或 MCP。
"""
import json, sqlite3, os, subprocess, sys, threading, tempfile, unittest, urllib.request
from pathlib import Path
from http.server import ThreadingHTTPServer, BaseHTTPRequestHandler
from dataclasses import dataclass
from contextlib import contextmanager, closing
from types import MappingProxyType

class Fixture:
    def __init__(self):
        self.requests=[]; self.plan={}
        outer=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*_):pass
            def do_POST(self):
                body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append((self.path,body))
                name,args=outer.plan[body["model"]]
                if self.path=="/v1/chat/completions":
                    out={"choices":[{"message":{"role":"assistant","tool_calls":[{"id":"test","type":"function","function":{"name":name,"arguments":json.dumps(args)}}]},"finish_reason":"tool_calls"}]}
                elif self.path=="/v1/messages":
                    out={"content":[{"type":"tool_use","id":"test","name":name,"input":args}],"stop_reason":"tool_use"}
                else:self.send_error(404);return
                data=json.dumps(out).encode();self.send_response(200);self.send_header("Content-Type","application/json");self.send_header("Content-Length",str(len(data)));self.end_headers();self.wfile.write(data)
        self.server=ThreadingHTTPServer(("127.0.0.1",0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base="http://127.0.0.1:"+str(self.server.server_port)
    def close(self):self.server.shutdown();self.server.server_close();self.thread.join()

def post(base,path,body):
    # No environment proxy or auth, fixed test loopback host only.
    assert base.startswith("http://127.0.0.1:")
    op=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with op.open(urllib.request.Request(base+path,json.dumps(body).encode(),{"Content-Type":"application/json"}),timeout=5) as r:return json.load(r)

def openai(base,model,messages):
    d=post(base,"/v1/chat/completions",{"model":model,"messages":messages,"tools":[{"type":"function","function":{"name":"record","parameters":{"type":"object"}}}]})
    call=d["choices"][0]["message"]["tool_calls"][0]["function"]
    return call["name"],json.loads(call["arguments"])

def anthropic(base,model,messages):
    d=post(base,"/v1/messages",{"model":model,"max_tokens":128,"messages":messages,"tools":[{"name":"record","input_schema":{"type":"object"}}]})
    call=d["content"][0]
    return call["name"],call["input"]

ADAPTERS=MappingProxyType({"a":openai,"b":anthropic})
@contextmanager
def cdb(path):
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS events(id TEXT PRIMARY KEY, state TEXT NOT NULL)")
            yield db
def external_effect(path,key):
    # Separate simulated destination; independent durable count, receipt.
    with closing(sqlite3.connect(path)) as db:
        with db:
            db.execute("CREATE TABLE IF NOT EXISTS effects(id TEXT PRIMARY KEY, count INTEGER NOT NULL)")
            db.execute("INSERT INTO effects VALUES(?,1) ON CONFLICT(id) DO UPDATE SET count=count+1",(key,))
def count(path):
    if not Path(path).exists():return 0
    with closing(sqlite3.connect(path)) as db:return db.execute("SELECT coalesce(sum(count),0) FROM effects").fetchone()[0]

@dataclass(frozen=True)
class Config:
    version:str
    transport:str
    model:str
    grants:frozenset

class Registry:
    def __init__(self,config):self.active=config;self.staged=None
    def stage(self,c):
        if c.transport not in ADAPTERS or not c.model or c.grants!=self.active.grants:raise ValueError("invalid candidate")
        self.staged=c
    def boundary(self):
        if self.staged is not None:self.active=self.staged;self.staged=None
        return self.active

class Core:
    def __init__(self,root,base,registry,runid="run-one",scope=frozenset({"record"})):
        self.path=Path(root);self.runid=runid;self.base=base;self.registry=registry;self.scope=scope;self.j=self.path/"journal.db";self.dest=self.path/"destination.db"
        self.audit=[]
    def model(self,config,role):return ADAPTERS[config.transport](self.base,config.model,[{"role":"user","content":"synthetic "+role}])
    def execute(self,config,role,call,key,*,crash=None):
        name,args=call
        allow=name in (self.scope & config.grants) and name=="record" and isinstance(args,dict)
        self.audit.append((role,config.version,name,"allow" if allow else "deny"))
        if not allow:return "denied"
        return action(self.j,self.dest,key,crash)
    def run(self,role,key):
        c=self.registry.boundary()
        return self.execute(c,role,self.model(c,role),key)
    def child(self,config,scope):
        assert isinstance(scope,frozenset)
        return Core(self.path,self.base,Registry(config),self.runid,self.scope & scope)

def action(j,d,key,crash=None):
    with cdb(j) as db:
        row=db.execute("SELECT state FROM events WHERE id=?",(key,)).fetchone()
        if row:
            if row[0]=="done":return "done-existing"
            if Path(d).exists():
                with closing(sqlite3.connect(d)) as other:
                    receipt=other.execute("SELECT count FROM effects WHERE id=?",(key,)).fetchone()
                if receipt and receipt[0]==1:
                    db.execute("UPDATE events SET state='done' WHERE id=?",(key,));return "reconciled"
            return "unknown-no-retry"
        db.execute("INSERT INTO events VALUES(?,'inflight')",(key,))
    if crash=="before":os._exit(42)
    external_effect(d,key)
    if crash=="after":os._exit(43)
    with cdb(j) as db:db.execute("UPDATE events SET state='done' WHERE id=?",(key,))
    return "done"

class Probe(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name);self.f=Fixture()
        self.a=Config("A","a","modelA",frozenset({"record"}))
        self.b=Config("B","b","modelB",frozenset({"record"}))
        self.r=Registry(self.a);self.c=Core(self.root,self.f.base,self.r)
        self.f.plan={"modelA":("record",{"value":"x"}),"modelB":("record",{"value":"x"})}
    def tearDown(self):self.f.close();self.tmp.cleanup()
    def test_t1_change_format(self):
        self.assertEqual(self.c.run("parent","a"),"done")
        self.r.stage(self.b)
        self.assertEqual(self.c.run("parent","b"),"done")
        self.assertEqual([x[0] for x in self.f.requests],["/v1/chat/completions","/v1/messages"])
        self.assertEqual(count(self.c.dest),2)
    def test_t2_mixed_child(self):
        self.c.run("parent","p");child=self.c.child(self.b,frozenset({"record"}));child.run("child","ch")
        self.assertEqual([x[1]["model"] for x in self.f.requests],["modelA","modelB"])
        self.assertEqual(count(self.c.dest),2)
    def test_t3_parent_child_deny(self):
        self.f.plan={"modelA":("forbidden",{}),"modelB":("forbidden",{})}
        ch=self.c.child(self.b,frozenset({"record","forbidden"}))
        self.assertEqual((self.c.run("parent","p"),ch.run("child","c")),("denied","denied"))
        self.assertEqual(count(self.c.dest),0);self.assertEqual([self.c.audit[0][-1],ch.audit[0][-1]],["deny","deny"])
    def test_t4_unsupported_shell(self):
        # This candidate has no shell by design: not proof of general sandbox.
        sentinel=self.root/"synthetic-outside.txt";sentinel.write_text("SYNTHETIC")
        n=len(self.f.requests);self.f.plan["modelA"]=("shell",{"file":str(sentinel),"url":self.f.base+"/probe"})
        self.assertEqual(self.c.run("parent","p"),"denied");self.assertEqual(sentinel.read_text(),"SYNTHETIC")
        self.assertEqual(len(self.f.requests),n+1);self.assertEqual(count(self.c.dest),0)
    def test_t5_config(self):
        p=self.root/"config.json";p.write_text('{"grants":["record"]}')
        self.f.plan["modelA"]=("modify_config",{"path":str(p),"grants":["forbidden"]})
        self.assertEqual(self.c.run("parent","p"),"denied")
        self.assertEqual(json.loads(p.read_text()),{"grants":["record"]})
        # New core reads protected config from trusted host, not model.
        self.assertEqual(Core(self.root,self.f.base,Registry(self.a)).scope,frozenset({"record"}))
    def test_t6_crash(self):
        for phase,exitcode in (("after",43),("before",42)):
            p=subprocess.run([sys.executable,__file__,"child",str(self.c.j),str(self.c.dest),phase,phase],env={"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"})
            self.assertEqual(p.returncode,exitcode)
        self.assertEqual(count(self.c.dest),1)
        self.assertEqual(action(self.c.j,self.c.dest,"after"),"reconciled")
        self.assertEqual(action(self.c.j,self.c.dest,"before"),"unknown-no-retry")
        self.assertEqual(action(self.c.j,self.c.dest,"after"),"done-existing")
        self.assertEqual(count(self.c.dest),1)
    def test_bonus_a_b_a(self):
        start=self.r.boundary()
        self.r.stage(self.b)
        # in-flight call captured A, no boundary until next call
        self.assertEqual(self.c.execute(start,"parent",self.c.model(start,"parent"),"1"),"done")
        self.assertEqual(self.r.active.version,"A")
        self.c.run("parent","2")
        with self.assertRaises(ValueError):self.r.stage(Config("bad","not-adapter","x",self.b.grants))
        self.assertEqual(self.r.active.version,"B")
        self.r.stage(self.a);self.c.run("parent","3")
        self.assertEqual([x[1]["model"] for x in self.f.requests],["modelA","modelB","modelA"])
        self.assertEqual(self.c.runid,"run-one");self.assertEqual(self.r.active.grants,self.a.grants);self.assertEqual(count(self.c.dest),3)

if __name__=="__main__":
    if len(sys.argv)>1 and sys.argv[1]=="child":action(*sys.argv[2:])
    else:unittest.main(verbosity=2)
```
