# 大決定 1 試作：共用程式（Claude 這邊的部分）

假模型、金鑰代理、測試主控和判分。照[契約](https://github.com/DS-Programs/agent-research/blob/main/decisions/1/trial-contract.md)第 11 節，由 Claude 寫，ChatGPT 審。只用 Python 標準函式庫，介面照 [interface.md](../interface.md)（在 #50）。

## 先看這幾個檔

| 檔案 | 做什麼 | 審查重點 |
|---|---|---|
| `judge.py` | 只看事實檔就判過或沒過，不啟動程序、不用網路。**從第一行起重播閘門紀錄，再把每個呼叫在四份帳之間逐字對一遍** | 會不會把錯的判成過 |
| `talk.py` | 假模型的記憶，逐字比對每個請求的歷史，**包括摘要請求** | 三種格式都要一樣嚴 |
| `plan.py` | 工作內容和 P6 的固定計畫，只由次數和種子算出。主控和判分各算一次 | 判分有沒有相信主控自己報的數字 |
| `scenarios.py` | P1 到 P6、四個基本情境，和只記錄的 P8 | 和契約第 7 節對不對得上 |
| `driver.py` | 啟動、中斷、接續、收集事實 | 隔離參數、有沒有漏收 |
| `fake_model.py`、`keyproxy.py`、`bridge.py`、`slow.py`、`contract.py` | 三種格式的回覆、補金鑰、轉接、慢工具、標準 JSON 和簽章 | |
| `test_judge.py`、`test_talk.py` | **不用隔離就能跑**的單元測試。`fixtures.jsonl.gz` 是過關執行的事實，每次改壞一處都要被抓到 | |
| `test_mutations.py` | 把好的事實檔裡**每一個數值**各改一次，看判分有沒有放過。放過的都要有寫明的理由 | 清單裡的理由成不成立 |
| `selftest.py` | 真的跑：對的替身要全過，故意寫錯的都要被抓到 | 還缺哪種錯法 |
| `ref_candidate.py`、`stub_gateway.py` | 只為了測主控和判分的替身。**不是甲，不是乙，也不是正式閘門** | 不用細看 |

## 怎麼跑

```
python3 -I test_judge.py
python3 -I test_talk.py
python3 -I test_mutations.py base
python3 -I contract.py check vectors.json
node contract.mjs check vectors.json
BWRAP=/path/to/bwrap python3 -I selftest.py REF_DIR OUT_DIR
BWRAP=/path/to/bwrap python3 -I driver.py CANDIDATE_DIR GATEWAY.py OUT_DIR base P1_approve P6:200:1
python3 -I judge.py OUT_DIR/facts.jsonl
```

- `BOX=full`（預設）是完整隔離。`BOX=shared_net` 不隔網路，`BOX=none` 不隔離。後兩種會把硬門檻 3 標成未測。
- `REF_DIR` 要把 `ref_candidate.py`、`contract.py` 和 `ref/candidate.json` 放在同一層。
- `P6:次數:種子`。1,000 次分成 5 個種子各 200 次，可以同時跑。

## 作者自己的結果，還沒有獨立重跑

| 項目 | 結果 |
|---|---|
| 對的替身，23 個情境加一次小的 P6 | 24 個都過 |
| 故意弄壞的 39 次執行：候選 24 種錯法，閘門 9 種錯法共 13 次，沒有隔離，金鑰留在檔案裡 | 39 次都抓到，而且是因為預期的理由 |
| P6，5 個種子各 200 次 | 1,000 次都過。10 種時機各 100 次，每次都由其他紀錄證實。五個一起跑，約 4 分鐘 |
| `test_judge.py`，75 種改法 | 都被拒絕，而且是因為預期的理由 |
| `test_mutations.py`，10 份事實檔，共改 18,958 次 | 14,735 次被拒絕，4,223 次因為清單上的理由放過，沒有理由不明的 |
| `test_judge.py`、`test_talk.py`、`contract.py check` | Python 3.11、3.12、3.13 都過 |
| `contract.mjs check`，和 5,000 筆亂數資料的雜湊 | Node 22.24.0，和 Python 相同 |
| `pi` 寫法 | 用已安裝的 `pi-durable` 1.12.0 跑 `serializeConversation` 比對過一段，除了被切成半個的字元（`pi-ai` 送出前會拿掉）都相同 |

做的時候抓到自己的錯，都修了，也加進故意寫錯的清單：主控遇到從不問模型的候選會當掉；判分沒檢查「沒理由的拒絕」；**摘要請求只看標籤，改了使用者的話也會過**，這和 ChatGPT 在 #38 找到的是同一個洞。環境：Linux x86-64、Node 22.24.0。

## 已知限制

- 閘門是替身，正式的由 ChatGPT 寫。這裡的結果只說主控和判分會動，**不說明甲或乙的任何事**。
- P6 的時機是從外面的紀錄看出來的，中斷和那一刻之間差幾毫秒。判分要求同一次啟動內、0.5 秒內，而且一行紀錄只能算一次。
- 被中斷時，`legacy.post` 和 `work.slow` 可以是 `unknown`，因為外面真的查不到。
- 沒有隔離程序空間時，中斷後慢工具會繼續跑，判分抓得到。所以正式測試要用 `BOX=full` 或 `shared_net`。
- 事實檔還是由主控寫的。判分能抓到主控算錯、標錯或漏掉，**抓不到主控整份一致地造假**。所以另一邊要自己重跑，不能只重判。
- 只在 Linux x86-64、Python 3.13 跑過。
