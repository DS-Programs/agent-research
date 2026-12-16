# Sakana Code：harness 邊界初審
2026-12-17；固定版本 `a30709fdac939d8bdf5f2c64cfb6f486c81b7141`。以下是靜態原始碼核對；未安裝或執行。

| 面向 | 已確認的做法 | 不應推論 |
| --- | --- | --- |
| 擴充 | [Engine WIT](https://github.com/SakanaAI/SakanaCode/blob/a30709fdac939d8bdf5f2c64cfb6f486c81b7141/core/wit/engine/engine.wit) 讓 Wasm engine 定義 loop，由 host 提供模型、工具與 session 操作。[Middleware actions](https://github.com/SakanaAI/SakanaCode/blob/a30709fdac939d8bdf5f2c64cfb6f486c81b7141/core/src/middleware/actions.rs) 可改寫模型與工具 I/O，也能參與工具決策。 | 擴充介面不等於插件可信；重要授權應留在不受候選插件改寫的 host。 |
| 模型與團隊 | [Provider 設定](https://github.com/SakanaAI/SakanaCode/blob/a30709fdac939d8bdf5f2c64cfb6f486c81b7141/core/src/providers.rs#L373-L405) 取第一筆；[HTTP client](https://github.com/SakanaAI/SakanaCode/blob/a30709fdac939d8bdf5f2c64cfb6f486c81b7141/core/src/client/http.rs#L25) 走 OpenAI 相容 /responses。[Sub-agent](https://github.com/SakanaAI/SakanaCode/blob/a30709fdac939d8bdf5f2c64cfb6f486c81b7141/core/src/tools/builtins/sub_agent.rs#L63-L125) 有同步與背景執行，背景走 mailbox；[fork](https://github.com/SakanaAI/SakanaCode/blob/a30709fdac939d8bdf5f2c64cfb6f486c81b7141/core/src/agent.rs#L243-L274) 繼承 client、workspace、policy，middleware 狀態另起。 | Fugu 的供應商路由屬 Sakana 服務，不等於此 harness 可為每個子 agent 指定不同供應商或接續不同廠牌工具的 session。 |
| 狀態 | [Session store](https://github.com/SakanaAI/SakanaCode/blob/a30709fdac939d8bdf5f2c64cfb6f486c81b7141/core/src/session/store.rs#L1-L9) 用 SQLite 做跨 UI 的索引，可從 transcript 重建；[compaction](https://github.com/SakanaAI/SakanaCode/blob/a30709fdac939d8bdf5f2c64cfb6f486c81b7141/core/src/engine/common_tasks.rs#L187) 有獨立流程。 | 可重開對話或壓縮聊天，不等於可枚舉、帶來源和反證的跨任務知識庫。 |
| 安全 | [repo trust](https://github.com/SakanaAI/SakanaCode/blob/a30709fdac939d8bdf5f2c64cfb6f486c81b7141/core/src/session/trusted_repos.rs) 檢查 repo prompt 信任；[官方指南](https://github.com/SakanaAI/SakanaCode/blob/a30709fdac939d8bdf5f2c64cfb6f486c81b7141/docs/USER_GUIDE.md) 明示 headless 跳過信任詢問，網路預設開啟，Linux 缺 bubblewrap 時隔離縮水。 | 沙箱限制動作，不會自動辨識惡意資料；跑陌生輸入不能依靠預設值。 |
| 自我改良 | [官方發布](https://sakana.ai/sakana-code-release/) 將模型和 harness 共演化定位為發展方向。 | 此次審查未找到可直接使用、由外部測試與政策批准後才讓 agent 改寫自身的完整流程。 |

## 對自有 harness 的決策

優先借「分離可插拔流程與固定 host」、「背景工作回傳 mailbox」、「transcript 與衍生索引分離」。保留自己的中立 checkpoint、知識庫、權限及插件審核。在既有證據接手 fixture 上，先比較 A 交給 B 後是否保留同一證據 ID 且無法擴權；兩家真實模型需各自獲授權，現在只有 mock 結果。自改流程先由 agent 在分支提案，驗證與核准留在它不能改的地方。
