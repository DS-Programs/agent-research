# Agent Research

這個 repo 保存兩條研究線的可重跑成果：供 agent 查詢的知識庫，以及可跨模型與供應商運作的 harness。

## 產品規劃

- [Agent Runtime 產品路線圖](ROADMAP.md)：整合架構、原型回收、里程碑、驗收條件與目前優先工作。**M1 第一優先：獨立共用知識庫**，先供 Codex、Claude Code 等現有 Agent 透過 CLI/MCP 使用；自有 Runtime 為 M2。已交付可本機執行的 M1 alpha；完整性限初始 corpus、跨 Agent 模型實測與規模化尚待驗收。

- [共用知識庫 M1 alpha（快速起步、CLI、MCP）](knowledge/README.md)：22 種研究方法、27 筆證據，標準庫本機建索引及查詢；固定真值、批次證據查詢、官方 MCP SDK 與版本鎖定驗收。現有 Codex/Claude Code 可配置，真實模型查詢尚未驗證。

- [M1 證據批次查詢與可重現驗收](knowledge/TEST-RESULTS.md)：以同一 revision 列舉、成批取得證據，分開驗證資料完整性與模型判讀；擴充實際研究 corpus。
- [M1 現有 Coding Agent 驗收套件](knowledge/acceptance/README.md)：同一 revision 的 8 種 retrieval 方法、9 條證據路徑；guided／unguided、答案與實際 stdio trace 分開記分。SDK 實測通過，Codex CLI 初始化 blocked，真實模型未驗收。

## 成果索引

- [知識庫原型](experiments/2026-12-15-knowledge-inventory/)：方法清單、排序搜尋、短中文別名與來源追溯。
- [證據接手原型](experiments/2026-12-16-evidence-replay/)：以公開新聞為固定資料，測試跨工作階段恢復查證、拒絕不相符的證據與權限擴張。

- [外部動作接手原型](experiments/2026-12-18-durable-call-journal/)：寫入成功但回覆遺失時，唯讀對帳，不盲目重送。
- [證據完整性評測](experiments/2026-12-18-evidence-coverage/)：分開驗證找齊證據、有引全與答對。

- [事件收件匣與唯讀證據接手](experiments/2026-12-19-event-inbox/)：事件和進度同交易入庫；中斷重送不重複記錄，接手不繼承權限。

- [事件斷線後的批次對帳](experiments/2026-12-20-ledger-reconciliation/)：以固定版本逐批補讀；可辨識空批與歷史缺段，分開傳輸層重連與應用事件重播。

- [分組新聞的公告清單](experiments/2026-12-21-advisory-inventory/)：比對首條來源與完整公告列舉，保留各分組的來源；另記錄 harness 權限與停止測試的設計建議。

- [代理終止與成果驗收](experiments/2026-12-22-terminal-admission/)：分開終止狀態、供應商識別、輸出結構、資料版本與完整性；模擬兩種回應格式。
- [公告清單歷史版本回放](experiments/2026-12-22-advisory-replay/)：公告總數相同也可能有實際成員變動，保留版本與無 ID 記錄。
- [範圍完整與版本感知記憶：RepeatMem／T-MEM](research/2026-12-22-scope-and-version.md)：兩篇 12/21 論文及 RepeatMem 原始碼初審。

## 證據與限制

以可定位的來源、版本、適用範圍和可重跑測試為準；保留互相矛盾的證據，不覆寫成單一結論。上述原型使用模擬 adapter，不是實際供應商互通或安全隔離的證明。
