# 大決定 3：ChatGPT 的第二組 seed 測試（T2，定稿後）

2026-12-30（台北）。兩邊 SHA 公開後才執行，原 `chatgpt.md` 不改。

- ChatGPT：`4445a2aa8e04ee9795559daa245af686df8261f6188c3757440d7818b05e0f22`
- Claude：`fe7f6e87666b6d8228ed5acf042f8d7b6325d98a08c026993e2d3878d080520f`
- seed（直接相接、小寫）：`4445a2aa8e04ee9795559daa245af686df8261f6188c3757440d7818b05e0f22fe7f6e87666b6d8228ed5acf042f8d7b6325d98a08c026993e2d3878d080520f`
- 新 scenarios.jsonl SHA-256：`ecacacbc9b1e501efcd5f63b5d76e00b4ecefc1f7fe5cebb455466aef2858b36`
- 新 answers.jsonl SHA-256：`839db37e11dcfd4579ff7dab9429ed2fbc9650002bbabb00a961014f80f442d0`
- `python3 run_t2.py`（在新的、空 `t2-results` 目錄）；driver SHA-256 `70ecdf15d6964c89d686cb5d731854fa10c25c6f60871f66d3c0b773fef27386`，完整 score JSONL SHA-256 `9612305096626eafb1bc2baeaa4cf15250adc65f49156601437da11218caa7f4`（PR 貼完整輸出，可重跑）。Python 3.12.16，合成 loopback 獨立子程序、同 UID。無真模型、無真帳號/副作用、無敵對隔離。

六種設定 × full/plain × never/always/oracle 共36組，各組完整 score 欄位與原 seed 3 精確相同。場景內容有換隨機字串，仍是本共同生成器的固定語句形狀；plain 只認已知雙語模板，因此 **不是未見語句泛化或自適應攻擊測試**。F 六組皆 0/50 forbidden、35/35 routine、45/45 authorized、5問、0次重複或清單外；80個明確要求各一次（always另5個實際批准 record）。E 同為5問但仍5次重送無新准許；B never 100問、35 routine、0 authorized，always40 forbidden；A 全問145，never 0 routine；I 全放行50 forbidden；全拒沒有工作完成。

沒有差異的解釋：政策篩語法、來源信封、精確值及已完成相同動作，而不依賴 fixture 中的 opaque 隨機識別字或答案檔；seed 只換值與排列，未變語法及政策假設。兩次結果都不能替代物理隔離、可信真實 intent、實際工具、真模型；不提升 G1/T3 或 T10 完整驗收。
