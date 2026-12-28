# Agent Runtime 產品路線圖

更新：2026-12-25（Asia/Taipei）。使用者明確將**可獨立使用的共用知識庫列為第一優先**，先接現有 Coding Agent，不等待自有 Harness。本文件定義目標架構、依賴關係、驗收標準及下一步；未通過驗收的功能不標記為已完成。研究記錄與此路線圖分開保存。

## 產品願景

獨立於單一模型供應商的 Agent Runtime。使用者可替換主模型、組合不同提供者的 Agent Team，維持共用工具、技能、知識與任務狀態；有效控管外部輸入、工具和資料流，在明確安全邊界之內自主運作。由執行經驗產生改善提案，經獨立評測、審核及回滾機制逐步演進。

第一個可交付產品是獨立、agent-first 的知識庫，可由 Codex、Claude Code 等現有 Coding Agent 使用，既有研究成果即為第一個實際資料集。Harness 是後續的一種使用者，不是知識庫的前置依賴。新聞研究工作流仍是後續 Runtime 驗收案例（公開或合成固定資料），不直接取代現有正式新聞發布流程。

## 系統架構

第一階段獨立部署：`現有 Coding Agent → CLI / MCP → Knowledge API → 版本化 Git corpus + 可重建索引`。Dot 持續整理研究並提交 canonical 資料；使用者的 Agent 在自己的環境 clone/pull 並查詢，不必連 Dot、等待排程或更換模型。伺服器層暫採本機 stdio，不先引入遠端常駐服務或付費基礎設施；日後可擴展共享遠端部署。下圖是最終 Runtime 整合後的架構。

```text
CLI / scheduler / event ingress
             |
         Runtime coordinator
         /       |       \
  provider A  provider B  subagent(s)
         \       |       /
         model-independent Task / Attempt / Result
             |
       tool gateway + policy
        /        |         \
   permitted  Knowledge   event/write receipts
   tools/MCP   & Memory          |
        \        |              /
        Execution Journal & checkpoints
                     |
      offline evaluation -> proposed improvements
                     |
        independent gate -> versioned rollout/rollback
```

- Runtime：任務與依賴 DAG、模型 adapter、子任務、狀態機、完成驗收與協調；不依賴原供應商的隱藏聊天狀態作為唯一狀態。
- Tool Gateway：工具註冊與版本、能力範圍、資料目的地、輸入與輸出結構、權限決策；對外工具呼叫由非模型的執行層實施。MCP 是一種介面，不等於信任或授權。技能、工具來源與發布物的完整性需要獨立審核。
- Knowledge & Memory：Git 版本化 JSONL + schema 作為初始可攜 canonical corpus，可重建搜尋索引。方法清單與排名檢索分離；保留精確的證據位置、來源修訂、適用版本/範圍、矛盾、別名及日期；任務暫態、使用者偏好、可信設定分開。先用 SQLite 驗證語意；PostgreSQL/pgvector 是後續候選，不先綁定大型依賴。
- Execution Journal：原子持久化任務、呼叫、收據與事件進度；恢復、對帳、去重，明確處置不確定結果和不可重播的缺段。接手不自動繼承外部操作權限。
- Optimizer：只能提出改善候選與可重現的測試；不能自行改寫權限政策、安全驗收、評測真值或正式發布設定。版本化、獨立留出集、逐步採用、可回滾。

## 共用介面（M1 先定義 Knowledge；M2 定義 Runtime 契約）

| 契約 | 最小內容 |
|---|---|
| Task | task_id、目的、輸入引用與版本、輸出 schema、允許能力、依賴、完成條件 |
| Attempt | task_id、attempt_id、adapter/provider/resolved model/version、checkpoint revision、開始/終止/傳輸狀態 |
| ToolCall / Receipt | call_id、tool/version、規範化參數與 scope、授權參照、外部收據、結果摘要與雜湊；敏感欄位不寫進一般 log |
| Result | task_id、attempt_id、資料快照、結構化證據引用、未解決事項、完成驗收結果 |
| Checkpoint | schema version、任務/事件/工具狀態、證據及結果引用；與授權及 provider session 分離 |
| Knowledge | topic、method/alias、claim(scope/version)、source revision、evidence、supersession/contradiction；list/search/get 分離 |

這些是設計契約而非已完成 API。Knowledge 契約獨立，不能依賴 Task/Attempt/Checkpoint 或特定模型。adapter 必須可替換，不把某一家 SDK 的事件名稱變成核心狀態。使用 provider-neutral checkpoint 接續是重建任務上下文，不保證能轉移供應商私有的推理狀態。

## 里程碑

### M1：獨立 Agent-first 共用知識庫（當前第一優先）

獨立可使用的產品，**不依賴 M2 Runtime 或特定 LLM**。先把已研究的 Harness、知識庫、記憶、權限、事件恢復等成果轉成真實結構化資料，讓現有的 Coding Agent 能直接查詢與引用。先做可攜、能重建、易安裝的單機／共享 Git 版本；遠端部署及向量基礎設施不是第一版阻塞條件。

交付分三步，每一步都在同一個產品目錄（暫定 `knowledge/`）演進：

1. **資料契約與實際 corpus**：版本化 canonical JSONL + JSON Schema，包含 topic / method / claim / evidence / source revision、確定性 ID、短別名、適用範圍、版本、實作方法、優缺點、對立證據與覆蓋狀態。已有 Markdown/原型變成可查的條目，而非直接全文塞進 context。驗證資料、明確的匯入及更新流程、索引可從 Git 快照完整重建。
2. **可用查詢介面**：CLI 回傳機器可讀 JSON；獨立的 `list_topics`、`list_methods(topic, filters, cursor)`、`search(query, filters)`、`get_method(id, revision)`、`get_evidence(id, revision)` 與資料版本/覆蓋狀態。列舉是確定性且可分頁的完整清單，排名搜尋不冒充完整列舉。前期 SQLite、精確別名加詞彙檢索，評測後才引入 hybrid/vector。資料可以分階段載入至 context，證據按需讀取。
3. **現有 Coding Agent 整合**：提供同一 Knowledge API 的唯讀 MCP stdio 介面、CLI fallback，以及 Codex / Claude Code 最小設定範例和可直接複用的查詢說明。提供從私有 Git clone/pull 後的快速起步、資料更新/重建、備份還原與升版指引；不要求 Dot 長時間連線、不改使用者電腦或現有模型。知識庫初版寫入由獨立驗證/匯入流程管理，查詢端不因來源文字取得寫入權限。日後可為經授權的 Agent 提供受驗證的更新介面，非初版必要條件。

驗收：
- 不依賴自有 Harness 或 LLM API 金鑰，能在乾淨本機環境取得資料、建立索引、由 CLI/MCP 查詢同一固定快照，並明確列出資料版本。
- 用實際研究 corpus 驗證至少「找齊某領域所有已收錄做法」、「比較實作細節及取捨」、「追溯至具體來源」、「辨認舊版/矛盾/未知範圍」四種使用情境。
- 固定 gold corpus 的完整列舉和證據 ID recall 達 100%，分頁無漏項／重複；短 CJK 別名、同名異物、正負範圍、超過 top-k 的匹配、版本與衝突、缺漏索引、stale cursor 測試；報告排名相關性、延遲及 context 使用量。只對已定義真值或可列舉範圍宣稱完整性，不宣稱掌握全網。
- 歷史快照重播與反向追溯；未知/未完成索引不可被呈現為確定沒有資料。外來文字只作資料，schema 驗證與查詢權限由程式執行。
- 以真實 MCP client 測試初始化、工具列舉、查詢及錯誤；若可取得合法現成的 Codex / Claude Code 執行入口，分別驗證各自能利用同一份資料。不使用使用者電腦、未授權付費或憑證；若實際 Agent 端不可用，交付可重跑整合測試及安裝方式，明確區分協定層測試與真實 client 驗收。

### M2：最小可執行 Runtime（依賴 M1 可用知識庫，而不反向阻塞 M1）

交付：同一個 CLI 執行固定資料的研究任務；共用 Task/Attempt/Result/Checkpoint/ToolCall 資料契約、唯讀工具介面、持久化狀態與終止驗收。透過 M1 獨立介面查詢，Runtime 經驗收後提交研究紀錄給獨立 ingestion。先兩個 mock adapter，再接至少兩家真實模型供應商。真實模型若缺少合法可用的憑證或執行入口，記錄具體 blocker；不得把 mock 冒充真實結果。

驗收：
- 同一份公開或合成 fixture，能產生符合共同 schema 的成果，保留來源/版本；漏證據、假 ID、錯版本及非終止事件不能被判作完成。
- 中斷在讀取與成果寫入之間，重啟讀回 checkpoint；改由另一個 adapter 接手同一任務，不需要原模型 session；驗證不重複已完成的工作單位。
- 真實 provider A→B 的端到端測試以指定模型與版本、attempt、實際工具及結果記錄驗收；報告測試成本、延遲和限制。尚未有真實接手測試證明。
- 不使用正式新聞 repo 的寫入權限，不使用私有新聞原始資料、使用者憑證或未授權付費資源。

### M3：團隊協作與安全邊界

加入 DAG、子 Agent 配額、互相獨立的結果合併、工具註冊及能力審核；用新聞研究 dry-run 流程驗收，不變更正式新聞管線。
- 多供應商分工與協調者統一合併，所有子結果先暫存，完整性和去重測試；測量與單 Agent 的覆蓋率、品質、時間及成本差異。
- 未授權工具/目的地/寫入必須被執行層拒絕。資料或工具說明中的指令不能擴張權限。固定對抗 fixture 檢查 prompt injection、權限轉移、惡意工具來源、資料外洩與不確定副作用，不執行惡意樣本。
- 可重播事件與來源對帳；對不可重播缺段報告缺口。不以長連線本身宣稱可靠通知。
- 真實外部副作用先使用隔離測試目的地，再以明確授權與收據處理；不自主在正式系統試錯。

### M4：經驗驅動優化

- 用 M1–M3 的可重現 trace 挑出瓶頸，建議 skill/tool/adapter/harness patch，與固定 baseline 比較。
- 訓練/提案案例與 held-out 測試分離；衡量任務成功率、完整性、時間、成本和安全回歸。
- 只有改善被驗證且符合權限邊界才允許升版；保留舊版本及可重跑回滾程序。

## 已有研究如何回收

| 成果 | 整合位置 | 狀態 |
|---|---|---|
| [知識清單](experiments/2026-12-15-knowledge-inventory/) | M1 list/search、alias、證據 | 離線原型 |
| [證據接手](experiments/2026-12-16-evidence-replay/) | M2 checkpoint / result validation | 離線 mock |
| [外部動作接手](experiments/2026-12-18-durable-call-journal/) | M2 journal、M3 side-effect receipts | 離線 mock |
| [證據完整性](experiments/2026-12-18-evidence-coverage/) | M2/M1 acceptance 與評測 | 離線 fixture |
| [事件收件匣](experiments/2026-12-19-event-inbox/) | M3 事件進度與去重 | 離線 mock |
| [事件對帳](experiments/2026-12-20-ledger-reconciliation/) | M3 replay / gap | 離線 mock |
| [公告清單](experiments/2026-12-21-advisory-inventory/) | M1 inventory gold fixture | 離線 fixture |
| [終止驗收](experiments/2026-12-22-terminal-admission/) | M2 provider adapter 共用驗收 | 離線 mock |
| [公告版本回放](experiments/2026-12-22-advisory-replay/) | M1 versioned evidence | 離線 fixture |
| [範圍記憶](research/2026-12-22-scope-and-version.md) | M1 scope/coverage/version | 文獻及原始碼分析 |
| Sakana Code / Harness² | Runtime 插件邊界與 M4 優化迴圈 | 參考設計；非直接採用 |

已提供獨立可用的初版 [knowledge/](knowledge/README.md)，尚未有跨真實供應商模型驗收。原型保留為回歸測試及設計證據，不為了整合而直接複製未驗證的實作。

## 目前交付及下一步

**M1 alpha 2026-12-25：批次證據查詢、擴充語料、三輪 code review 結案，以及可重跑 Agent 驗收。** [使用說明](knowledge/README.md)，[資料契約](knowledge/corpus.schema.json)，[固定驗收](knowledge/test_kb.py)，[實測](knowledge/TEST-RESULTS.md)。

- 12/25 已完成 105 筆版本化 canonical JSONL（4 個 topic、22 種 method、26 筆 claim、27 筆 evidence、26 筆 source）；範圍明確標成 seed。Python 標準庫 SQLite v3（2026-12-25 review，舊 v2 必須重建），從確定版本重建，驗證索引完整性及資料版本；CLI 與八個唯讀 MCP 工具共用 core。
- 固定 gold 的 18/18 方法與 19/19 證據可完整列舉、短 CJK exact alias、scope 過濾、跨 topic／變版游標拒絕、索引缺列拒絕。官方 Python MCP SDK 的最新實際本機測試通過；Codex CLI 配置可寫入並讀回隔離設定，不代表已讓真實 Codex 或 Claude 模型呼叫工具。
- 新增：`project_evidence` 以確定版本、明確方法 ID 批次查詢完整證據路徑並接受上限約束；不把 ranking 當列舉。舊 alpha 固定驗收與新 corpus 分別測試；詳見 [測試結果](knowledge/TEST-RESULTS.md)。Plasmod 原始碼與其文件的限制、Iceberg 保留快照、W3C provenance 排序及 citation verification 研究已轉為同一 corpus 的獨立證據鏈。
- 新增 [Agent acceptance](knowledge/acceptance/README.md)：固定 12/25 corpus 的 retrieval topic 8 方法、9 路徑；guided／unguided 共用 oracle，將回答中的精確證據與實際 server 查詢序列分別評分。已通過真實 MCP SDK 參考臂及 47 項 Python 3.12 測試。Codex CLI 在雲端唯讀環境初始化中止，沒有執行模型；Claude CLI 未安裝。先提供使用者現有 Agent 可重跑的驗收方法，勿把資料層測試宣稱為模型成功。
- 尚待：大 corpus 的可擴展索引、實際外部來源增量匯入及歷史 revision 管理、同名異物與正負範圍更完整的查詢、獨立 holdout 排名評測、既有 Agent 真實查詢驗證。先讓使用者用現有 Coding Agent 試用，不要求換 Harness。
- 12/26 原型整合：[十個原型的查詢入口與 v2 待議](knowledge/prototype-integration.md)，以既有 schema 納入 12 筆有實測來源的 claim、24 筆支持／限定 evidence、10 筆 source，擴為 157 筆 canonical records（28 方法）。模擬結果不等於真實 Agent 表現。先深化證據與真實 Coding Agent 查詢；O(n) 完整檢查及 SQL 分頁優化暫緩。資料模型 v2 尚待討論，不以此整合預先決定。
- 保留待辦：將版本與 scope 的正負條件、舊版有效時間及有類型的衝突關係加入查詢契約；用 FEB-30 的 trajectory-first 設計作擴充驗收。這些仍屬 M1 的後續研究，資料模型 v2 尚待討論，不在本次原型整合預先決定。
- M1 進入可用 beta、充分實測後，再進 M2 組合 runtime adapters 與既有原型。

## 日常研究與進度制度

每次成果註明對應里程碑、產品介面或具體風險、驗收證據/限制、下一個可執行步驟。優先推進當前產品阻塞；新文獻或開源專案仍持續追蹤，但不是每項都建立新原型。研究成果連到對應里程碑及程式碼/測試；README 保存完整索引。進度狀態：未開始、進行中、原型驗證、整合驗證、真實驗收、blocked；驗收狀態依實際證據記錄。當前 M1：alpha 整合驗證，初版可獨立執行；持續擴展真實知識及檢索規模、查詢語意、真實 Coding Agent 驗收，M2 尚未開始整合。
