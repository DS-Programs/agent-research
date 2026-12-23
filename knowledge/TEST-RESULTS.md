# M1 alpha 驗收 · 2026-12-23

- Python 3.12.16 / SQLite 3.55.0，固定 corpus SHA256 `04ada2aa11a0cbbad3c7b1fa1a952d06c8a770d723ecb8008696e6fd668fe53c`。79 JSONL records：4 topic、18 method、19 claim、19 evidence、19 source。標記 seed。
- 以標準 JSON Schema Draft 2020-12 驗證器額外檢查全部 records；內建 validator 檢查欄位、型別、URL、ID、參照及雙向 ownership。
- 12 項 unittest 全部通過（[輸出](test-output.txt)）：完整分頁至 18/18 gold methods、19/19 gold evidence IDs；CJK、全形 alias、scope、少於總數的 page、不同 topic / filter / revision cursor 拒絕；真實 paper/code related claims；合成版本/衝突保留；錯誤匯入不蓋原索引；缺列與 stale index 拒絕；CLI JSON；MCP 生命週期、格式錯誤、讀端參數限制、真實索引。
- 官方 Python MCP SDK 1.29.0 以 stdio client 啟動真實 server，成功協商 2025-11-25，讀取七項工具，遍歷所有 topic、比對 CLI 共用 core、確認帶 revision 的 getter 相符／不符版本行為。不是假模型，也沒有執行 LLM。
- Codex CLI `0.172.0-alpha.2` 在隔離臨時 CODEX_HOME 測試 `codex mcp add shared_knowledge -- python3 /absolute/path/mcp_server.py`，`mcp get --json` 確認保存 stdio command/args。此測試只確認 Codex 配置，不宣稱模型已呼叫 MCP。Claude Code CLI 不在測試環境；兩家的真實 coding agent 查詢待驗收。
- 先前研究結果，包括 RepeatMem/T-MEM、Sakana Code、Harness²、Beyond Recall，已轉為真實 corpus。新發現 [FEB-30](https://arxiv.org/html/2610.22209v1) 將已知事實演進軌跡先於文件生成建模，提出獨立診斷 memory 和下游 QA；將這個設計加入同一 corpus，後續作 holdout 更新測試。

## 延遲、資料量與規模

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
