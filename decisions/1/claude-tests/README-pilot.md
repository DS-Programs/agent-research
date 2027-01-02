# 三種接法的補測

比較 `own.mjs`（自寫迴圈）、`core.mjs`（`pi-agent-core`）和 `pd.mjs`（`pi-durable`）。模型是假的，只測機制，不測任務品質。這些不是試作的候選。

判分看兩份獨立紀錄，不看接法自己怎麼說：副作用的帳（`effect2.py`），和假模型發出、收到的內容（`mock2.py`）。

| 檔案 | 做什麼 |
|---|---|
| `judge.py` | 所有過或沒過的判斷，都是純函式 |
| `test_judge.py` | 判分的正反對照，**不用安裝、不用隔離、不用 root** |
| `pilot.py` | 只負責執行、中斷和收集事實 |
| `key_verdict.py` | 讀金鑰測試留下的檔案 |

## 怎樣才算過

- **結束：** 正常執行的結束代碼是 0，輸出剛好是模型最後說的那句。逾時就是沒過。
- **真的存好了：** 結束後再接續一次，不能再問模型，也不能再做事。接著多問一題，歷史要完整。
- **呼叫和帳一對一：** 模型每次回覆有自己的編號，編號寫在每個副作用的鍵裡，所以一筆收據只屬於一個呼叫。說「做了」，帳上要剛好一筆。說「沒做」，帳上要是零。說「不確定」，只有真的被中斷的呼叫可以。
- **歷史逐字比對：** 假模型記得自己發過的每一則回覆，也知道送出的每一則使用者訊息和每個指令該印出什麼。每個請求都從頭逐項比對角色、使用者全文、助理的文字和工具呼叫、工具結果，多一則、少一則、改一個字或換順序都算錯。同一回合的多個工具結果可以換順序。
- **接法自己能加的字是固定的：** 列在 `judge.py` 的 `HOSTS`，只有包在摘要外面的字、被切斷後的續行訊息，和工具沒有正常結束時的通知。其他字一律算竄改。
- **壓縮：** 只能從最前面拿掉，前面要換成模型給的摘要，一字不差。
- **摘要請求也逐字比對：** 請求裡的對話要從頭對到原本的歷史，或對到前一份摘要和它後面的內容，角色、使用者全文、助理的文字和呼叫、工具結果都要對，中間不能少。對話外面的字只能是接法自己固定的指示（`HOSTS` 的 `ask`，是雜湊）。對上的那一段才算被摘要蓋到，後來拿掉的不能超過它。對不上就拒絕，整個情境沒過。
- **摘要請求裡只有工具結果可以截短：** `own.mjs` 和 `core.mjs` 每則只留 2,000 字元，`pi-durable` 的工具結果留 2,000 字元並註明少了多少。判分照同樣的方法截短再比，所以被截掉的部分摘要看不到，也不會被判錯。使用者訊息或助理回覆被截短就算沒蓋到。
- 拿掉幾則另外列在 `compacted_replies`。
- **隨機中斷：** 每次強制結束後記下當時的帳。受影響的回合必須是當時正在跑的那一回合，每一段多出來的帳也要屬於那一段。

先跑判分的對照，任何有 Python 3.11 以上的電腦都可以：

```
python3 -I test_judge.py
```

## 需要什麼

- Linux 和 **root**，用來建立隔離環境。測試本身用沒有權限的使用者跑，沒有網路。
- Node 22.19 以上，放在 `/opt/node22`（執行檔是 `/opt/node22/bin/node`）。
- Python 3.11 以上、`curl`、`bash`。情境在 3.13 跑過；`test_judge.py` 在 3.11、3.12、3.13 都跑過。
- 金鑰測試另外需要 bubblewrap（`bwrap`）。

**`pilot.py` 會強制結束它看得到的所有程序。** 不在 `sandbox.sh` 裡就會拒絕執行，不要繞過。

## 安裝

套件要裝在 `$INST/pi`，`INST` 可以自己選：

```
cd decisions/1/claude-tests
export INST=/tmp/inst
mkdir -p "$INST/pi"
cp pilot-deps/package.json pilot-deps/package-lock.json "$INST/pi/"
(cd "$INST/pi" && npm ci --ignore-scripts)
```

## 執行

`args` 只有一行：先寫接法，再寫情境。情境後面可以加 `:va`、`:vb` 或 `:vc`，選一種模型格式。

```
mkdir -p /tmp/run/own
echo "own retry:va retry:vb retry:vc cut truncate parallel double parcrash lostreply cancel overflow switch long fuzz1" > /tmp/run/own/args
bash sandbox.sh /tmp/run/own t_pilot.sh
```

把 `own` 換成 `core` 或 `pd`，就是另外兩種接法。`fuzz` 後面的數字是亂數種子。

每個情境印一行 JSON，結果看 `"pass"`，原因在 `"problems"`。只要有一個沒過，結束代碼就是 1。沒有寫情境會拒絕執行，結束代碼是 2。

原始事實存在執行資料夾的 `facts.jsonl`。不用重跑，也能再判一次：

```
python3 -I judge.py /tmp/run/own/facts.jsonl
```

金鑰放在外面的測試，第二個是故意把金鑰放進去的對照組：

```
mkdir -p /tmp/run/key /tmp/run/key-control
echo "own" > /tmp/run/key/args
echo "own control" > /tmp/run/key-control/args
bash sandbox.sh /tmp/run/key t_pilot_g3.sh
bash sandbox.sh /tmp/run/key-control t_pilot_g3.sh
```

每種格式印一行。對照組要寫「the planted key was found」才算檢查有效。逾時、結束代碼不是 0、檔案不見或讀不到，都算沒過，不會當成「沒找到金鑰」。

這個測試只看工作階段檔案、輸出和兩條網路路徑，不能證明完整的網路授權、費用控制或防外洩。

## 沒有 bubblewrap 時

沒有 `bwrap`，或它開不了獨立網路，`t_pilot_g3.sh` 會印出 `NOT TESTED`，結束代碼是 2，代表**沒測**金鑰會不會進到隔離環境，也沒測代理有沒有擋住其他路徑。不能當成通過。`t_pilot.sh` 的情境不受影響。

## 沒測到的

斷電、真實模型、子 agent、等待核准、跨 agent 冒用身分、Linux x86-64 以外的平台。
