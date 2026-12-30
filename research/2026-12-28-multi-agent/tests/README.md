# 機制測試（2026-12-28）

都不用模型、不連網、不花錢。輸出貼在 [#34](https://github.com/DS-Programs/agent-research/pull/34)，環境是 Linux、Python 3.13.18、git 2.43.0、Node 22.24.0。

| 檔案 | 測什麼 | 怎麼跑 |
|---|---|---|
| `writers.py` | 幾個 agent 同時改檔案，四種做法各掉多少東西 | `python3 writers.py 4 20` |
| `claims.py` | 幾個 agent 從同一張清單領任務，會不會重複做 | `python3 claims.py 6 60` |
| `relay.mjs` | 完整對話交給另一家的 API 時少了什麼 | 在裝有 `@earendil-works/pi-ai` 1.12.0 的資料夾跑 `node relay.mjs` |

重疊是刻意製造的，所以只看得出「撞在一起會怎樣」，看不出「多常撞在一起」。誰先寫由隨機延遲決定，`readset` 在 `rename` 那格每次跑不同，8 次是 6 到 13／20。
