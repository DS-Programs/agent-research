# M1 alpha 驗收 · 2026-12-23

- Python 3.12.16 / SQLite 3.55.0，固定 corpus SHA256 `04ada2aa11a0cbbad3c7b1fa1a952d06c8a770d723ecb8008696e6fd668fe53c`。79 JSONL records：4 topic、18 method、19 claim、19 evidence、19 source。標記 seed。
- 以標準 JSON Schema Draft 2020-12 驗證器額外檢查全部 records；內建 validator 檢查欄位、型別、URL、ID、參照及雙向 ownership。
- 12 項 unittest 全部通過（[輸出](test-output.txt)）：完整分頁至 18/18 gold methods、19/19 gold evidence IDs；CJK、全形 alias、scope、少於總數的 page、不同 topic / filter / revision cursor 拒絕；真實 paper/code related claims；合成版本/衝突保留；錯誤匯入不蓋原索引；缺列與 stale index 拒絕；CLI JSON；MCP 生命週期、格式錯誤、讀端參數限制、真實索引。
- 官方 Python MCP SDK 1.29.0 以 stdio client 啟動真實 server，成功協商 2025-11-25，讀取七項工具，遍歷所有 topic、比對 CLI 共用 core、確認帶 revision 的 getter 相符／不符版本行為。不是假模型，也沒有執行 LLM。
- Codex CLI `0.172.0-alpha.2` 在隔離臨時 CODEX_HOME 測試 `codex mcp add shared_knowledge -- python3 /absolute/path/mcp_server.py`，`mcp get --json` 確認保存 stdio command/args。此測試只確認 Codex 配置，不宣稱模型已呼叫 MCP。Claude Code CLI 不在測試環境；兩家的真實 coding agent 查詢待驗收。
- 先前研究結果，包括 RepeatMem/T-MEM、Sakana Code、Harness²、Beyond Recall，已轉為真實 corpus。新發現 [FEB-30](https://arxiv.org/html/2610.22209v1) 將已知事實演進軌跡先於文件生成建模，提出獨立診斷 memory 和下游 QA；將這個設計加入同一 corpus，後續作 holdout 更新測試。

## 初始 alpha 歷史延遲、資料量與規模（v2）

實測分開記錄：[seed benchmark](benchmark-results.json)、[synthetic scale](scale-results.json)。

| 初始語料 | 中位數延遲（30 次） | 回傳 UTF-8 bytes |
|---|---:|---:|
| list page=2 | 0.638 ms | 1,948 |
| exact alias search limit=1 | 0.961 ms | 1,492 |
| get_method | 0.581 ms | 1,018 |
| get_evidence | 0.585 ms | 820 |

Corpus 33,076 bytes；SQLite 65,536 bytes；build 約 5.5 ms。上述輸出大小是 JSON bytes，不是 LLM token/context 實測，沒有計入工具 transport 或模型處理時間；沒有以 18 個 seed methods 宣稱外部覆蓋率。

| 合成 method 數量 | build | list page 2 median | search median | get median |
|---:|---:|---:|---:|---:|
| 100 | 17 ms | 2.47 ms | 3.30 ms | 1.84 ms |
| 1,000 | 142 ms | 24.48 ms | 32.31 ms | 17.91 ms |
| 10,000 | 1.30 s | 234.09 ms | 342.24 ms | 177.98 ms |

合成 10,000 methods = 40,001 records、16.4 MB corpus / 22.6 MB index，五次查詢中位數，無語意檢索品質主張。整個 corpus 與索引 integrity 檢查是 O(n) 且每次重作，lexical query 亦掃描；這是明確的下一個規模瓶頸。建議引入原子發布的版本 manifest、可信 checkpoint/index 檔案指紋或 read session、獨立按頁列舉投影、可重建全文倒排索引與 integrity 回歸測試，保留壞索引 fail closed。

**尚未完成：** 大規模真實 corpus、全網或跨語言語意 recall、獨立 holdout 排名評測、正負 scope 複合過濾、來源歷史快照可重播（初版由 Git SHA 拿到 corpus，未保存所有來源網頁 revision）、實際 coding-agent 模型使用證據的能力、長期並行資料更新與故障恢復、完整防注入評測。版本鎖定和精確證據引用是此 alpha 的主要結果，不是最終安全產品。

## Historical revision-bound projection, 2026-12-24 (v2)

14/14 passed with the real CLI wire test enabled and official MCP Python SDK
1.29.0 stdio `project_evidence` test (exact paths and stale revision). Alpha
oracle pinned to corpus SHA-256
`04ada2aa11a0cbbad3c7b1fa1a952d06c8a770d723ecb8008696e6fd668fe53c`.
Seven methods, eight exact evidence paths and locator/source revision equality;
omission, duplicate, misbound claim, wrong source and stale revision rejected
by the oracle. The implementation also rejected deleted index data, unknown
methods, duplicate or oversized method lists, and a stale request.

| Fixture | Baseline → projection calls | UTF-8 JSON response bytes | Median ms |
|---|---:|---:|---:|
| Pinned alpha retrieval topic (all 7 methods) | 20 → 5 | 16,333 → 18,210 | 12.29 → 3.70 |
| 10,000 synthetic methods (first 8 only) | 20 → 5 | 16,236 → 17,950 | 3,937.82 → 1,133.71 |

Three local API iterations per variant. Counts include four unchanged list
calls and either 16 claim/evidence getters or one projection. Bytes exclude
MCP framing and are not token counts. Paths and full claim, evidence and source
records matched the old getters in both fixtures, excluding repeated corpus
revision fields. Explicit paths made the new response larger. RepeatMem claim
text, relation, evidence, and source URLs were tested. No model calls, ranking quality,
end-to-end agent synthesis or cross-provider acceptance tested. Per-request
verification remains O(n), SQL pagination is unchanged, and the 10k test
does not enumerate the whole synthetic corpus.

## 2026-12-24 歷史整合快照的真實語料及 CLI/MCP 驗收（v2）

當時的 corpus SHA256 `259cc713605f2b52161e5f5c1707921c1f9dd4f4f05ea6c1fd9fffb45a2c538c`，共 105 筆（4 topics、22 methods、26 claims、27 evidence、26 sources）。26 筆新增記錄，原先 79 筆逐筆比對完全不變。所有 105 筆通過內建驗證及既有 JSON Schema Draft 2020-12 validator + format checker。範圍仍為 seed。

17/17 tests 通過（[可重跑測試輸出](test-output-2026-12-24.txt)；含官方 Python MCP SDK 1.29.0 兩組實際 stdio 測試）：固定 12/23 alpha 的 7 方法、8 路徑與原有 18/19 gold 沒有退化；新版本列舉 22/22 方法、27/27 證據路徑，與 canonical 記錄逐筆比對，新增八條路徑另用固定 ID 真值驗收；expanded 真實 MCP 回傳和 CLI core 一致。另驗證舊 revision 不可查詢新索引、舊快照可獨立重建、輸出超限與相同列數的內容變造均 fail closed。這是儲存/查詢/傳輸層的驗收，不是模型理解或答案正確率，也不是完整領域知識的證明。

### 新增研究如何影響 M1

- [Plasmod 論文 v1](https://arxiv.org/html/2612.07772v1) 與 [指定 Git 版本官方設計筆記](https://github.com/CodeSoul-co/Plasmod/blob/459d2f6c5f58286faa7e457de0c5a92ab326e55d/docs/en/06-retrieval-query-and-evidence.md)：正典資料與搜尋索引分離後，必須有一致性、可見性與缺漏偵測。靜態原始碼確認 [assembler](https://github.com/CodeSoul-co/Plasmod/blob/459d2f6c5f58286faa7e457de0c5a92ab326e55d/src/internal/evidence/assembler.go#L311-L324) 只取最新版本， [batch schema](https://github.com/CodeSoul-co/Plasmod/blob/459d2f6c5f58286faa7e457de0c5a92ab326e55d/src/internal/schemas/vector_batch_query.go#L13-L47) 是 warm vector top-k，而非完整證據批次；文件明列無統一 cache 版本失效、無歷史有效時點 resolver、無持續 projection divergence scanner。這些限制提醒 M1 的批次 API 不應只回搜尋結果或未驗證 cache，保留足以解讀、引用的完整 record。未執行 Plasmod 或主張其效能。
- [Apache Iceberg 1.10.0 Historical Tags](https://iceberg.apache.org/docs/1.10.0/branching/#historical-tags)：歷史參照和生命週期不是同一件事；先明確保留 revision，下一步建立可驗證的索引 manifest/retention，不假設永遠保留，不引入 Iceberg 依賴。
- [W3C PROV-Constraints](https://www.w3.org/TR/2013/REC-prov-constraints-20130430/#generation-precedes-invalidation)：來源版本的產生與失效事件可驗序，卻不能自動判斷真偽。下一步針對 claim 適用版本、有效時間、紀錄時間與有類型的對立/取代關係建立測試，不破壞歷史紀錄。
- [Beyond Hallucinated References v1](https://arxiv.org/html/2612.14537v1)：作者報告在三個資料集、四模型中，增量檢索深度不一致地提升結果；明確將 oracle-evidence 實驗留待後續。M1 因而分開評測已知完整路徑是否找齊、引用是否正確以及給定真值資料後的解讀。今日只驗前兩項的資料層，不聲稱完成模型測試。

下一步：固定真值的整合任務已可重跑；提升可驗證快照、SQL 分頁與 lexical index 效能，將獨立 evidence oracle 餵給有授權的 coding model 以比較實際查詢/解讀；未來可增加按需投影減少 JSON/context，但不得拿掉語意證據再宣稱效能勝利。

## 2026-12-25 Review #1：F01、F05、F07（索引 v3）

[23/23 tests passed](test-output-review-f01.txt)，含實際 MCP SDK stdio。舊 v2 的人工位元翻轉重現 retrieval total 0–7（正確為 8）且游標為 null。v3 移除獨立 lookup，加上 WITHOUT ROWID 及同一唯讀 transaction 的 SQLite integrity_check；測試翻轉實際資料表 key、kind、topic，以及人工重新加回的 lookup key，結果只有明確失敗或未影響有效資料時的正確結果。BLOB 存儲類型錯誤改為重建提示；同一路徑、hardlink、symlink 不可作為索引目的地。Linux 測試，非 Windows 或大小寫不敏感檔案系統實機驗證。此版仍不承諾抵抗惡意修改索引及 metadata；完整性掃描仍為 O(n)。所有舊 v2 索引必須重建。

## 2026-12-25 Review #1：完整修正驗收（v3，第一次 review 快照）

Canonical corpus SHA256 `bfbf5aeb1bcffdf0f6703ca7d974113f5f9977e9ed86c0f2278304e8293cc4cc`。仍為 105 records（4 topics、22 methods、26 claims、27 evidence、26 sources）；相較 12/24 修正 15 筆 record，未新增、刪除 ID。固定 12/23 fixture 未改動，SHA256 `04ada2aa11a0cbbad3c7b1fa1a952d06c8a770d723ecb8008696e6fd668fe53c`。105 筆均通過內建與 Draft 2020-12 JSON Schema + FormatChecker。版本精確化：重讀 BEIR v4（舊讀版無證據）及 Sakana 已審閱的 commit；依 MCP 2025-06-18 的 Data Types > Tool 修正 annotation 來源定位。

- Python 3.12.16：[36/36](test-output-2026-12-25-review.txt)；Python 3.10.22：[36/36](test-output-review-py310.txt)，兩者均含 MCP SDK 1.29.0 的真實 stdio/CLI，沒有 skip。以 cp1252 模擬非 UTF-8 locale，Git core.autocrlf=true 模擬 CRLF checkout，hardlink/symlink 測試通過；Windows 實機與大小寫不敏感磁碟未測。
- F02、F03、F18：使用真實核心斷言錯誤種類與恢復指示；[6 個 mutation](mutation-review-results.json)（各移除 5 種型別錯誤 handler，及移除 BEGIN）逐一使新測試失敗。MCP 工具輸入驗證使用 isError，未知或格式錯誤 protocol request 仍以 JSON-RPC error 回傳。
- F06、F08、F09、F10、F11、F19：checkout bytes/revision 完全一致；fractional seconds 多種長度與時區；URL 空白拒絕；C++、C#、R&D 缺項不再命中所有方法，但新增相應 alias 可正常命中；短 CJK 別名保留；方法以外的 claim/source 詞彙不會被包裝為全庫無資料。

### v3 重跑 benchmark（不取代歷史 v2 輸出）

[固定歷史 alpha](benchmark-review-v3.json)：18/18 methods、19/19 evidence，30 次中位數 list 0.749 ms、alias search 0.964 ms、get method 0.673 ms、get evidence 0.648 ms。搜尋輸出新增 search_scope，JSON 1,529 bytes。索引 61,440 bytes。

[合成規模](scale-review-v3.json)：100／1,000／10,000 methods 列舉中位數分別 2.30／26.58／249.66 ms，10k index 20,836,352 bytes；物理完整性檢查、全量摘要及 Python 掃描仍在每次查詢執行。

[證據投影](projection-review-v3.json)：固定 alpha 20→5 次呼叫，13.26→4.01 ms；10k 合成方法僅前 8 種，20→5 次呼叫，3,991.50→1,225.43 ms。JSON bytes 與歷史結果相同（16,333→18,210；16,236→17,950）。延遲是獨立重跑的本機量測，不是相同機時或模型 token/推理比較。仍未用真實 Codex／Claude Code 模型執行查詢；完整性驗證與查詢效能仍需規模化設計。

## 2026-12-25 Review #1 複查：F23 優先修正

Git checkout 測試的子程序環境先移除所有繼承的 GIT_* 設定，再加入明確的隔離設定。新增只使用兩個拋棄式暫存 repository 的真實 pre-commit regression：hook 內強制繼承外層 GIT_DIR/GIT_INDEX_FILE，呼叫內層 LF checkout 驗收，核對外層 active staging index、HEAD、refs、config、README 的 bytes 不變，外層最後只有 README 被提交。測試不碰真實開發者 repository。[37/37 passed](test-output-review2-f23.txt)，Python 3.12.16、MCP SDK 1.29.0。

## 2026-12-25 Review #1 複查：F21–F27 完整驗收（v3，第二輪 review 快照）

Canonical corpus SHA256 `bb3ed04648d01d8b92bb5761d35269b6471814d6a22bd979f08b5edd5b26195f`，105 records、22 methods、27 evidence paths；相較第一次 review 快照僅 claim-repeatmem-code、evidence-repeatmem-code、evidence-sakana-loop 三筆有文字或 locator 修正，ID 無增減。歷史 fixture byte-for-byte 不變 (`04ada2aa11a0cbbad3c7b1fa1a952d06c8a770d723ecb8008696e6fd668fe53c`)。105 筆通過內建及獨立 JSON Schema Draft 2020-12 + FormatChecker。

- Python 3.12.16 / SQLite 3.55.0：[43/43](test-output-review2-py312.txt)；Python 3.10.22：[43/43](test-output-review2-py310.txt)，兩組均含實際 MCP SDK 1.29.0 與 CLI，無 skip。Windows 實機、真實 Codex / Claude Code 模型仍未驗證。
- F21：3.12 實際 schema CREATE TABLE 字元高位元翻轉及模擬 SQLite 連線拋 UnicodeDecodeError，核心、CLI 與 MCP 都判定為需重建的索引錯誤，不作查詢參數錯誤。
- F22：靜態重讀 RepeatMem 釘住版本的 [fused retrieval budget](https://github.com/asmath472/RepeatMem/blob/a6ad88ec50b136aae7d6ed665120b2012a7bd349/src/methods/meminference/repeatmem.py#L156-L162) 與 [cache 讀取及失敗路徑](https://github.com/asmath472/RepeatMem/blob/a6ad88ec50b136aae7d6ed665120b2012a7bd349/src/methods/memconstruct/openie.py#L268-L338)；查無有效 cache 會嘗試 extraction，抽取失敗才快取 skipped empty named_entities，依條件可重用。非 RepeatMem 執行實測。Sakana plugin SDK 補精確 locator。
- F23/F24：真實 disposable hook 持有外層 Git index/dir，nested tests 不改動外層 index、HEAD、refs、config；舊 CRLF fixture 模擬加入 attributes 後仍為 w/crlf 且 clean，備份後 checkout 恢復固定 SHA。README §1 說明檢查及保留個人修改；knowledge-only copy 無根目錄屬性時相關 Git regressions skip。
- F25/F27：在固定/合成 fixture 測 C++/C#/R&D 混合查詢、全形、孤立 ASCII 與短 CJK；對拋棄式 canonical 副本增加 C++ 與 LatestVersion，舊搜尋測試 3 項斷言失敗，新測試均通過（不限制正版語料未來成長）。
- F26：POSIX child fd 1 關閉時 build 正常建立可驗證的索引，不是 /dev/null 模擬。另補 F07 第二次路徑身分判斷回歸、非目錄父路徑診斷及 revision digest 錯誤訊息回歸。

[複查 mutation 結果](mutation-review2-results.json)：在一次性副本逐一取消 GIT_* 過濾、UnicodeDecodeError typed handling、stdout guard、第二次 samefile 判斷、恢復舊 search tokenization，皆由指定回歸測試抓出；canonical 成長情境亦對比新舊測試。重跑方法：只在拋棄式目錄複製 knowledge/ 與根 .gitattributes，再逐一回退該處修正並執行 JSON 所記錄的 unittest（F23 只在可拋棄的 repo 裡執行，切勿直接在開發者 repo 安裝故障 hook）。先前 v3 benchmark 是第一次 review 的歷史測量，不代表本次更動後的時間；本輪優先契約、正確性與測試隔離，未新增索引格式。

## 2026-12-25 Review #1 第三輪：F28 最終驗收（v3，目前版本）

F25 的分段 fallback 只保留長度 > 1 且含英數或其他 Unicode 字母／數字的 segment，混合查詢中的孤立 ASCII 字元和純標點不再加入詞彙排名；C++、C#、R&D 和 CJK 維持原行為。單獨的 ASCII 英數查詢仍使用原查詢詞界比對，混合查詢中的單一 C 被忽略（與 F25 修正前相同）。

使用正式 corpus，逐條透過 CLI 重跑（limit=100）：

| Query | a1969a7 | 修正後 |
|---|---:|---:|
| coroutine | 0 | 0 |
| a coroutine | 16 | 0 |
| kubernetes operator | 0 | 0 |
| kubernetes - operator | 22 | 0 |
| choose harness | 1 | 1 |
| choose a harness | 16 | 1 |
| kubernetes / operator | 4 | 0 |

兩個 choose 查詢修正後都只回傳 method-harness-learning。固定 alpha/synthetic fixture 新增七項斷言，舊行為七項均失敗；修正後上述斷言、F25 的符號混合查詢、NFKC、CJK、單獨 C 查詢均通過。

- Python 3.12.16 [43/43](test-output-review3-py312.txt)，Python 3.10.22 [43/43](test-output-review3-py310.txt)，均含 MCP SDK 1.29.0 實際 stdio/CLI，無 skip。
- Corpora 未變：canonical SHA256 `bb3ed04648d01d8b92bb5761d35269b6471814d6a22bd979f08b5edd5b26195f` 與 historical fixture `04ada2aa11a0cbbad3c7b1fa1a952d06c8a770d723ecb8008696e6fd668fe53c`；索引 FORMAT 仍 v3。僅需更新程式並重啟 MCP server，已是最新 revision 的 v3 索引不因 F28 而必須重建。
- Windows 實機、真實 Codex/Claude Code 模型查詢仍未驗證。未新增 benchmark 或其他範圍的更動。


## 2026-12-25 M1 實際 Agent 驗收套件（固定目前 v3 corpus）

[驗收套件](acceptance/README.md) 與 [oracle](acceptance/oracle-2026-12-25.json) 固定 canonical SHA256 `bb3ed04648d01d8b92bb5761d35269b6471814d6a22bd979f08b5edd5b26195f`，retrieval topic 8 methods、9 exact paths，包含 retained-snapshot-refs。不同於 12/23 固定歷史語料的 7 方法/8 路徑。未改動 corpus、schema、index format、CLI/core 或正式 MCP server。

- [SDK reference 結果](acceptance/reference-sdk/score.json)（真實 MCP SDK 1.29.0、Python 3.12.16）：4 個 limit=2 頁面持續傳回同一 revision、8/8 方法、完整 projection 9/9 路徑、locator/source revision/URL 完全相等、故意錯 revision 訊息拒絕。7 個 tools/call 含列 topic 和錯誤測試；本機含 subprocess/stdio 初始化約 193 ms、回應 JSON-RPC wire bytes 50,002（結構化及 text 內容皆在 wire；非模型 token）。語意欄位由參考程式斷言，不是模型生成。
- [47/47 tests](acceptance/test-output-2026-12-25.txt)；包含原 43 項、4 項新測試組，12 答案 mutations 與 9 trace mutations 拒絕；preview launcher 不開模型、不建立輸出目錄；oracle 與 SDK 答案皆通過 JSON Schema。未重跑 Python 3.10 或 Windows 本機。
- [Codex 啟動紀錄](acceptance/codex-attempt-2026-12-25.json)：0.172.0-alpha.2 CLI 已登入 ChatGPT，read-only、ephemeral、獨立配置的實際啟動在 app-server 初始化錯誤 `Read-only file system (os error 30)` 中止；0 model events、0 MCP 呼叫，未做任何真實模型推理。可寫空白 CODEX_HOME 檢查為未登入；未搬移憑證、未移除安全限制。Claude Code CLI 未安裝。這是 host blocker，不是模型答錯或知識庫查詢失敗。
- [ActiveTool Discovery v1](https://arxiv.org/abs/2612.22756v1) 與 [MCP-Atlas v1](https://arxiv.org/abs/2602.00933v1) 提供讀端驗收設計依據：將明示流程／未提示工具名的任務，以及回答與工具路線分開量測，避免把「工具存在」當作「模型會正確查詢」。本文未重跑外部基準，沒有直接比較其作者報告成績。

下一步：在合法現有 coding agent 環境對兩臂實測動機、模型版本、工具及 endpoint trace、結果與成本；若 host 不可用，先繼續 M1 規模化索引及查詢契約研究，保留固定 oracle、不要生成自我評分的替代模型結果。
