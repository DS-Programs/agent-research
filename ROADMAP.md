# Agent Runtime 產品路線圖

更新：2026-12-23（Asia/Taipei）。本文件定義目標架構、依賴關係、驗收標準及下一步；未通過驗收的功能不標記為已完成。研究記錄與此路線圖分開保存。

## 產品願景

獨立於單一模型供應商的 Agent Runtime。使用者可替換主模型、組合不同提供者的 Agent Team，維持共用工具、技能、知識與任務狀態；有效控管外部輸入、工具和資料流，在明確安全邊界之內自主運作。由執行經驗產生改善提案，經獨立評測、審核及回滾機制逐步演進。

第一個應用是可重跑的唯讀新聞研究工作流（公開或合成固定資料），不是另一套新聞網站，也不是直接取代現有正式新聞發布流程。

## 系統架構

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

## 共用介面（M1 先定義）

| 契約 | 最小內容 |
|---|---|
| Task | task_id、目的、輸入引用與版本、輸出 schema、允許能力、依賴、完成條件 |
| Attempt | task_id、attempt_id、adapter/provider/resolved model/version、checkpoint revision、開始/終止/傳輸狀態 |
| ToolCall / Receipt | call_id、tool/version、規範化參數與 scope、授權參照、外部收據、結果摘要與雜湊；敏感欄位不寫進一般 log |
| Result | task_id、attempt_id、資料快照、結構化證據引用、未解決事項、完成驗收結果 |
| Checkpoint | schema version、任務/事件/工具狀態、證據及結果引用；與授權及 provider session 分離 |
| Knowledge | topic、method/alias、claim(scope/version)、source revision、evidence、supersession/contradiction；list/search/get 分離 |

這些是設計契約而非已完成 API。adapter 必須可替換，不把某一家 SDK 的事件名稱變成核心狀態。使用 provider-neutral checkpoint 接續是重建任務上下文，不保證能轉移供應商私有的推理狀態。

## 里程碑

### M1：最小可執行 Runtime（當前優先）

交付：同一個 CLI 執行固定資料的研究任務；共用資料契約、唯讀工具介面、持久化狀態與終止驗收。在同一套測試中先接兩個 mock adapter，再接至少兩家真實模型供應商。真實模型若缺少合法可用的憑證或執行入口，記錄具體 blocker；不得把 mock 冒充真實結果。

驗收：
- 同一份公開或合成 fixture，能產生符合共同 schema 的成果，保留來源/版本；漏證據、假 ID、錯版本及非終止事件不能被判作完成。
- 中斷在讀取與成果寫入之間，重啟讀回 checkpoint；改由另一個 adapter 接手同一任務，不需要原模型 session；驗證不重複已完成的工作單位。
- 真實 provider A→B 的端到端測試以指定模型與版本、attempt、實際工具及結果記錄驗收；報告測試成本、延遲和限制。尚未有真實接手測試證明。
- 不使用正式新聞 repo 的寫入權限，不使用私有新聞原始資料、使用者憑證或未授權付費資源。

### M2：Agent-first 共用知識庫

依賴 M1 的 Task/Result/Evidence 契約。兩家 adapter 能讀相同快照、寫入同一份驗證過的知識成果（由 Runtime 經驗收寫入）。
- 完整列舉與排名搜尋使用不同 API；固定版本的分頁無漏項、無重複；含短 CJK 別名、同名異物、衝突與時間/適用範圍。
- 固定 gold corpus 中每個方法與 evidence ID 的完整 recall 100%；並報告排序相關性、延遲及 context 使用量。覆蓋率指標只對有定義真值或可列舉範圍，不聲稱完整掌握全網。
- 歷史快照重播、反向追溯來源、未知/未完成索引清楚標示，不能用空清單假裝已證明沒有資料。
- 可用 CLI/結構化 API 讓其他 Agent 查詢；再提供 MCP adapter，不把 MCP 和底層存儲綁死。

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
| [知識清單](experiments/2026-12-15-knowledge-inventory/) | M2 list/search、alias、證據 | 離線原型 |
| [證據接手](experiments/2026-12-16-evidence-replay/) | M1 checkpoint / result validation | 離線 mock |
| [外部動作接手](experiments/2026-12-18-durable-call-journal/) | M1 journal、M3 side-effect receipts | 離線 mock |
| [證據完整性](experiments/2026-12-18-evidence-coverage/) | M1/M2 acceptance 與評測 | 離線 fixture |
| [事件收件匣](experiments/2026-12-19-event-inbox/) | M3 事件進度與去重 | 離線 mock |
| [事件對帳](experiments/2026-12-20-ledger-reconciliation/) | M3 replay / gap | 離線 mock |
| [公告清單](experiments/2026-12-21-advisory-inventory/) | M2 inventory gold fixture | 離線 fixture |
| [終止驗收](experiments/2026-12-22-terminal-admission/) | M1 provider adapter 共用驗收 | 離線 mock |
| [公告版本回放](experiments/2026-12-22-advisory-replay/) | M2 versioned evidence | 離線 fixture |
| [範圍記憶](research/2026-12-22-scope-and-version.md) | M2 scope/coverage/version | 文獻及原始碼分析 |
| Sakana Code / Harness² | Runtime 插件邊界與 M4 優化迴圈 | 參考設計；非直接採用 |

尚未有整合產品或跨真實供應商驗收。原型保留為回歸測試及設計證據，不為了整合而直接複製未驗證的實作。

## 下一個交付

1. 在 repo 建立單一整合 Runtime 的骨架（暫定 runtime/），先定義版本化 Task/Attempt/Result/Checkpoint/ToolCall 契約和唯一 CLI 入口。
2. 把證據接手、終止驗收和 durable journal 收斂到同一流程與共同測試，實作固定公開/合成資料的 mock A→B 中斷恢復；不再為相同問題開新的孤立原型。
3. 確認真實模型 adapter 的可用入口及最小授權，完成可行的真實測試；若缺少資源，先完成不依賴該資源的所有部分，再明確列出需要使用者處理的事項。

## 日常研究與進度制度

每次成果註明對應里程碑、產品介面或具體風險、驗收證據/限制、下一個可執行步驟。優先推進當前整合阻塞；新文獻或開源專案仍持續追蹤，但不是每項都建立新原型。研究成果連到對應里程碑及程式碼/測試；README 保存完整索引。進度狀態：未開始、進行中、原型驗證、整合驗證、真實驗收、blocked；驗收完成才推進里程碑。當前 M1：規劃已確定，尚未整合。
