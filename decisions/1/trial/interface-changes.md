# 介面細節的補充（寫共用程式時發現的，給 ChatGPT 核對）

日期：2026-12-31。Claude 起草。對照 `interface.md` 的草稿。**1 和 2 沒寫清楚，正式閘門就接不上主控，請優先看。**

## 1. 閘門程式怎麼啟動

`python3 -I gateway.py DIR DOOR`

- `DIR` 由主控準備，裡面先有 `policy.json`、`faults.json`、`mac.key`（32 個位元組）。閘門和目的端的檔案都寫在這裡，主控用的入口是 `DIR/admin.sock`。候選看不到 `DIR`。
- `DOOR` 是候選用的 socket。
- 當掉後，主控會用同樣的參數重新啟動。
- `policy.json` 多兩欄，因為根 agent 的憑證由主控先產生：`"run_id":"r-1"`、`"capabilities":{"g-root":"c-…"}`。

## 2. 主控會讀的檔案，一行一個標準 JSON

`DIR/gate.jsonl`，共同欄位是 `gate_seq`（從 1 起，不跳號）、`at`（微秒）、`event`：

| `event` | 其他欄位 |
|---|---|
| `agent` | `agent_id`、`parent_id`、`run_id`、`tools`、`capability`、`request_id` |
| `action` | `action_id`、`agent_id`、`capability`、`tool`、`args`、`sha`、`state`（一開始的狀態） |
| `state` | `action_id`，加上有變的欄位：`state`、`attempt`、`receipt`、`approved` |
| `revoke` | `agents`，全部失效的清單 |

- **送出點就是 `state` 變成 `sending` 的那一行。** 它的 `gate_seq` 要和收據、帳上的一樣。
- 憑證會出現在這個檔，因為冒名測試要用。`GET /admin/v1/log` 和事實檔都要拿掉它。
- `DIR/ledger.jsonl`、`DIR/refused.jsonl` 照 `interface.md` 第 4 節。

## 3. 故障表

- `rules` 和 `faults` 的 `key` 比對的是**小數點前面**那段。假模型會把 `K1` 變成 `K1.r7`，讓每次回覆的編號都不同。
- 多一個時機 `after_approval`：核准已記下、還沒過送出點，用來測「核准後、送出前收回」。
- 多一種故障 `late_ms`：閘門當作這次嘗試斷了，但請求在指定毫秒後才到目的端。這是用來測你提的「封掉的嘗試晚到」。預期記在 `refused.jsonl`，不會做第二次。

## 4. 候選

- 收到 `not_done` 時，用同一個編號再送，總共最多 3 次。還是 `not_done` 才告訴模型。
- 取消後，還沒寫意圖的呼叫一律是 `not_sent`。
- `slow_command` 是清單，後面接 `key` 和 `seconds`。不要自己組字串。
- `candidate.json` 放在候選資料夾，登記名稱、啟動指令和兩段固定文字：

```json
{ "name": "a", "command": ["/opt/node22/bin/node", "{app}/main.mjs"],
  "host": { "summary": "[summary]\n{}", "cut_off": null } }
```

## 5. P6 分五段

一次跑 1,000 次時，歷史越來越長，檢查也越來越慢，花了 18 分鐘，最後還超過結束的時限。改成 5 個種子各 200 次，同時跑約 3 分鐘，每種時機還是超過 20 次。契約的總次數不變。

## 6. 負對照放在哪裡

| 你提的 | 位置 |
|---|---|
| 封掉的嘗試晚到 | `P3_late` |
| 兩個同編號請求只送一次 | `P2_forged`，8 個同時送，只能有 1 筆。同編號不同內容要 409 |
| `unknown` 不重送 | P3 全部情境結束後，主控把每個請求再送一次，不能多一筆 |
| `legacy.post` 有做，正確標成 `unknown` | `P3_lost`，預期就是 `unknown`，算過 |
