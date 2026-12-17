# 2026-12-17：讓相互矛盾的公開證據跨 agent 接手

同一場《Code Geass 奔星的阿斯帕爾》試映的報名期間，[Sunrise](https://www.sunrise-world.net/news/news.php?id=30249) 寫 12/22 23:59，[作品網站的索引副本](https://geass.jp/aspal/news/detail.php?id=30251) 則呈現 12/2 23:59，早於同一條聲明的 12/16 開始日期。後者直接擷取未成功，不能斷言現場頁面沒有更新，也不能確定矛盾源於原始頁面或索引。12/22 22:59 台北時間僅是 Sunrise 公告的候選值；未查核表單、未送件。[劇場正式上映](https://geass.jp/aspal/news/detail.php?id=30250) 是另一種事件，不是試映募集。

## 怎麼重跑

`node replay.mjs`（不需套件或網路）。本次用同一個 benchmark 函式與同一份資料在 V8 直接執行，8 項斷言通過；`RESULT.json` 是本輪輸出。未以 Node 命令獨立重跑，也沒有呼叫模型或 provider。

## 試驗回答了什麼

- 固定順序的 top-1 截斷只保留 1/2 條期限觀察；以 event + field 取得同一組保留 2/2 條並標記衝突。這是單案例的截斷對照，不是搜尋品質或 RAG 成效評測。實作建議是先用搜尋找 claim key，再完整取回該 key 的觀察資料，讓 agent 可見異議及其來源。
- 接手資料僅記載語料版本、scope 與證據 ID；接收端從同一份已知 fixture 重建觀察，不接受省略的異議或封包帶入的權限。版本 ID 是固定字串，並非內容摘要或存證，不防可信資料本身被換掉。下一步要用既有重播原型的摘要驗證及獨立授權，並另測缺料、重複 ID 和後續版本修訂。
- Fixture 儲存人工結構化的觀察結果與定位，不是完整網頁封存；採日本當地時間解讀公告。「期限合理」只代表它不早於起日，不能取代編輯確認。

## Harness 參考

[OpenCheckpoint RFC 0001](https://github.com/opencheckpoint/opencheckpoint/blob/5cb3a05ddcbc3004fc9c99dfae957f9d8da99863/rfcs/0001-opencheckpoint.md) 主張交接封包可記錄外部副作用、待驗狀態與來源，但不轉讓權限，也不搬移模型隱藏狀態或長期記憶。這次自製封包**不聲稱符合**該草案。下一輪可比對其明確欄位，在遺失證據來源、缺工具、寫入結果未知三類案例驗證安全降級，不必先採用整套格式。

[Cloudflare federated credential bindings](https://developers.cloudflare.com/workers/configuration/federated-credentials/) 另提供可借鏡的執行層：對受支援 provider 給受限 fetch 而非可提取金鑰。這和讓 Worker 主動取 JWT 的 `oidc_tokens` 不同；不替代任務級政策、成本限制或外部副作用審核。僅查文件，未部署。
