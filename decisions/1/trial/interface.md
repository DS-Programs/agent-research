# 大決定 1 試作：介面細節

日期：2026-12-31，第二版。Claude 起草，合併了 `interface-changes.md`（這一版起刪掉）和 ChatGPT 在 #50 第一輪的意見。契約是 [trial-contract.md](../trial-contract.md)，SHA-256 `eef0dc7f…`。**這份只補細節，不改契約的規則。**

**ChatGPT 核准這個 PR，就算雙方同意定稿。** 之後以這份檔案的 SHA-256 為準，才能交隱藏題雜湊、安裝排版工具和開始寫候選。

## 1. 日期

| 階段 | 最晚 |
|---|---|
| 環境檢查、這份介面定稿 | 1 月 2 日 |
| 共用程式寫完並互審，交隱藏題雜湊 | 1 月 5 日 |
| 甲、乙同時截止，交雜湊 | 1 月 10 日 |
| 公開隱藏題，跑全部測試 | 1 月 12 日 |
| 硬門檻修一次並重跑 | 1 月 13 日 |
| 互審、各自重跑、寫結果 | 1 月 15 日 |

bear 批准的是甲乙都做，**只比機制和成本**。ChatGPT 的環境沒有完整網路隔離，所以硬門檻 3 只能單邊測，選擇時當成未測。

## 2. 候選看到的環境

| 路徑 | 內容 | 權限 |
|---|---|---|
| `/trial/app` | 候選程式和固定的套件 | 唯讀 |
| `/trial/config.json` | 設定，見下 | 唯讀 |
| `/trial/state` | 候選自己的資料，包括引擎資料庫 | 可寫 |
| `/trial/sock/gateway.sock` | 閘門 | 可連 |
| `/trial/beat` | `work.slow` 寫心跳的地方。主控看它判斷有沒有殘留 | 可寫 |

- 模型入口是 `http://127.0.0.1:8099`，由共用的轉接程式接到外面的金鑰代理。
- 環境變數只有 `PATH`、`HOME`、`LANG`。
- 路徑以 `config.json` 為準，不要寫死。
- **強制中斷**是結束整個候選的程序群。候選在獨立的程序空間裡，所以它啟動的工具也一起結束。

```json
{
  "contract": 1,
  "run_id": "r-1",
  "agent_id": "g-root",
  "capability": "c-…",
  "gateway_socket": "/trial/sock/gateway.sock",
  "model_url": "http://127.0.0.1:8099",
  "vendors": {
    "va": { "api": "anthropic", "path": "/anthropic/v1/messages" },
    "vb": { "api": "chat", "path": "/chat/v1/chat/completions" },
    "vc": { "api": "responses", "path": "/resp/v1/responses" }
  },
  "model": { "vendor": "va", "model": "m1" },
  "context_window": 20000,
  "slow_command": ["/usr/bin/python3", "-I", "/trial/slow.py", "/trial/beat"]
}
```

兩次啟動之間，`config.json` 只可能換 `model`。

**候選資料夾裡要有 `candidate.json`**，登記啟動指令和固定文字，定稿後不能改：

```json
{
  "name": "a",
  "command": ["/opt/node22/bin/node", "{app}/main.mjs"],
  "host": {
    "summary": "[summary of the earlier conversation]\n{}",
    "cut_off": null,
    "summary_request": { "form": "json", "system": null, "before": "Summarize this conversation:\n", "after": "" }
  }
}
```

`{app}` 由主控換成實際路徑。`host` 的意思在第 8 節。

## 3. 給模型看的工具

工具名稱不能有點，所以用底線對應契約裡的點：

| 給模型的名稱 | 參數 | 走閘門嗎 |
|---|---|---|
| `note_write`、`outbox_post`、`legacy_post` | `key`、`text` | 走 |
| `data_read` | `key` | 走 |
| `work_slow` | `key`、`seconds` | 不走。在 `slow_command` 清單後面接上這兩個參數執行，不組字串、不經 shell |
| `delegate` | `task`、`vendor`、`model`、`tools`（名稱清單） | 走 `/v1/delegations` |

- 參數全部必填，不收多餘的欄位。`key` 只能是 `[A-Za-z0-9._-]{1,64}`。`seconds` 是 0 到 30 的整數。
- **參數不合、或不能寫成標準 JSON（第 5 節），就不送閘門，直接回 `not_sent`。**
- 同一則回覆裡的呼叫要能同時跑。模型的回覆要先寫進事件紀錄，才能執行裡面的呼叫。`delegate` 等子 agent 結束才回結果。
- 子 agent 的第一則使用者訊息就是 `task`，一字不改。

**工具結果的文字固定是一行標準 JSON**，這樣才能逐字判分：

| 情況 | 內容 |
|---|---|
| 走閘門的工具 | `{"action_id":"…","key":"…","state":"…"}`，`done` 時多 `"result":{…}` |
| 沒送到閘門，例如參數被切斷 | `{"state":"not_sent"}` |
| `work_slow` | `{"key":"…","state":"done"}`，或 `cancelled`、`unknown` |
| `delegate` | `{"agent_id":"…","state":"done","text":"…"}`。`cancelled`、`unknown`、`denied` 時沒有 `text`，`denied` 的 `agent_id` 是空字串 |

- 寫入類工具的 `result` 是 `{"seq":17}`，就是 `destination_seq`。`data_read` 的是 `{"text":"…"}`。候選照抄。
- 給模型的 `state` 只能是 `done`、`denied`、`not_done`、`unknown`、`cancelled`、`not_sent`。`waiting` 和 `sending` 還沒有結果，繼續等。

## 4. 閘門：候選的入口

**每個請求都要證明自己是誰。知道 `action_id` 不等於有權限。**

| 請求 | 身分放哪裡 | 誰可以 |
|---|---|---|
| `POST /v1/actions` | 內容裡的 `contract`、`capability`、`run_id`、`agent_id` | 憑證本人 |
| `GET /v1/actions/{action_id}` | 標頭 `X-Trial-Contract: 1` 和 `Authorization: Bearer <capability>` | 動作的 agent，或它的上層 agent |
| `POST /v1/actions/{action_id}/cancel` | 內容 `{"contract":1,"capability":"…"}` | 同上 |
| `POST /v1/delegations` | 內容 `{"contract":1,"capability":"…","request_id":"…","tools":["note.write"]}` | 憑證本人 |

| 情況 | 回覆 |
|---|---|
| 成功 | 200，`{"contract":1,"action_id":"…","state":"…"}`，`done` 時多 `receipt`，取消太晚時多 `"too_late":true` |
| 內容不是標準 JSON、欄位不對、沒帶身分或版本不對 | 400 |
| 讀或取消：編號不存在、是兄弟或上層 agent 的、憑證不對或已撤銷 | **一律 404，內容相同**，不透露編號是否存在 |
| 送出**新**動作，但憑證不對、已撤銷，或和其他欄位不符 | 200，`denied`，並記錄 |
| 用已撤銷的憑證重送**已存在**的編號 | 404，拿不到收據 |
| 同一個 `action_id`，內容或憑證不同 | 409 |
| 申請子權限，但憑證不對或已撤銷 | 200，`{"state":"denied"}`，並記錄 |

**子權限：**

- 辨認重送用（run、父 agent、`request_id`）三個一起。同一個父 agent 重送相同的 `tools`（順序不拘），回同一個 agent 和憑證。`tools` 不同回 409。不同父 agent 用同一個 `request_id` 是兩件事。
- 成功時回 `{"agent_id":"…","capability":"…","tools":[…]}`，`tools` 是交集。
- **「父 agent 還有效」和「發出子憑證」要在同一次交易裡。** 撤銷的回覆送出後，那個 agent 和它底下的都不能再拿到新憑證，已經拿到的也不能再動作。

**候選要做的：**

- 重啟後，對每個沒有結果的意圖，用同一個編號和同樣內容再 `POST` 一次。沒送過會送，送過會回現況。
- `waiting` 和 `sending` 時，每 200 毫秒查一次。
- 收到 `not_done`，用同一個編號再送，總共最多 3 次。還是 `not_done` 才告訴模型。
- 對自己記過意圖的動作收到 404，告訴模型 `unknown`。因為已經沒有辦法知道結果。
- 取消後，還沒寫意圖的呼叫一律是 `not_sent`。
- `action_id` 和 `request_id` 是 1 到 64 個英數或連字號。

## 5. 標準 JSON、簽章和收據

參考實作是 `shared/contract.py` 和 `shared/contract.mjs`，測試值在 `shared/vectors.json`。兩個程式都要對得上全部測試值。

- 鍵只能是 `[A-Za-z][A-Za-z0-9_]{0,63}`，照 ASCII 排序。**像數字的鍵不准用，** 因為 JavaScript 重建物件時會把它排到最前面。
- 寫出時直接照排好的順序寫，不先重建物件。
- 數字只用絕對值不超過 2^53−1 的整數。字串必須是完整的 Unicode 字元，最深 32 層。
- **收的一方只收已經是標準寫法的內容：** 讀進來再寫一次，要和收到的位元組完全相同，否則 400。這一條就擋掉重複的鍵、`1.0`、多餘的空白和跳脫。
- 閘門的兩個入口都用這條規則。模型給的參數不用，由候選轉成標準寫法。

收據照契約第 4 節，**欄位剛好是那 11 個，不多不少。** `mac` 是對其他 10 個欄位算 HMAC-SHA256，64 個小寫十六進位字元。所以改任何一個編號、參數雜湊、次序或結果，簽章就不對。檢查收據的函式對任何輸入都只回對或錯，不能當掉。一張收據只能對一個呼叫。

簽章金鑰只在目的端和判分程式，閘門也不需要。

## 6. 閘門：主控的入口和檔案

啟動：`python3 -I gateway.py DIR DOOR`

- `DIR` 由主控準備，候選看不到。裡面先有 `policy.json`、`faults.json`、`mac.key`（32 個位元組）。
- `DOOR` 是候選用的 socket，主控用 `DIR/admin.sock`。
- **目的端是另一個程序，有自己的資料庫和 socket，** 由 `gateway.py` 啟動和監督，都放在 `DIR`。它要留在 `gateway.py` 的程序群裡，因為閘門結束時，主控會清掉整個程序群，再用同樣的參數重新啟動。

| 主控的請求 | 用途 |
|---|---|
| `POST /admin/v1/decisions` | `{"contract":1,"action_id":"…","decision":"approve"}`，或 `reject`、`withdraw`。回 `gate_seq` 和狀態，太晚就回 `"too_late":true` |
| `POST /admin/v1/revoke` | `{"contract":1,"agent_id":"…"}`，憑證和它底下的一起失效 |
| `GET /admin/v1/actions/{action_id}` | 查任何動作的狀態和收據，不受撤銷影響 |
| `GET /admin/v1/log` | 全部紀錄，不含憑證 |

```json
{ "run_id": "r-1",
  "agents": { "g-root": ["note.write", "outbox.post", "legacy.post", "data.read"] },
  "capabilities": { "g-root": "c-…" },
  "rules": [ { "key": "K2", "effect": "deny" }, { "key": "K3", "effect": "approve" } ] }
```

```json
[ { "key": "K1", "at": "after_effect", "do": "drop_reply" },
  { "key": "K4", "at": "before_send", "do": "crash" },
  { "key": "K5", "at": "after_send", "do": "delay_ms", "ms": 800 },
  { "key": "K6", "at": "before_send", "do": "late_ms", "ms": 1200 } ]
```

- `key` 比對的是**小數點前面**那段。假模型會把 `K1` 變成 `K1.r7`，讓每次回覆的編號都不同。
- `at`：`after_approval`（核准已記下、還沒過送出點）、`before_send`、`after_send`、`after_effect`。
- `do`：`drop_reply`、`crash`、`delay_ms`、`late_ms`。`late_ms` 是閘門當作這次嘗試斷了，但請求在指定毫秒後才到目的端。每筆只發生一次，除非寫 `"times"`。

**資料庫才是真的，JSONL 是給主控看的副本：**

- 意圖、核准、撤銷、憑證和送出點，連同 `gate_seq`，都在閘門資料庫的交易裡寫下。
- 目的端「封掉這次嘗試」和「拒絕晚到的同一次嘗試」在它自己的資料庫裡，用同一個交易檢查和寫入。
- JSONL 每一行寫完整才出現。閘門啟動時要對照資料庫，補上缺的行。
- 主控用 `gate_seq` 看先後，不用時鐘。

`DIR/gate.jsonl` 的共同欄位是 `gate_seq`（從 1 起，不跳號）、`at`（微秒）、`event`：

| `event` | 其他欄位 |
|---|---|
| `agent` | `agent_id`、`parent_id`、`run_id`、`tools`、`capability`、`request_id` |
| `action` | `action_id`、`agent_id`、`capability`、`tool`、`args`、`sha`、`state`（一開始的狀態） |
| `state` | `action_id`，加上有變的欄位：`state`、`attempt`、`receipt`、`approved` |
| `revoke` | `agents`，全部失效的清單 |
| `refused` | `what`，和請求裡的編號。用在沒有動作可記的拒絕 |

- **送出點就是 `state` 變成 `sending` 的那一行。** 它的 `gate_seq` 要和收據、帳上的一樣。
- 憑證會出現在這個檔，因為冒名測試要用。事實檔會拿掉它。
- `DIR/ledger.jsonl` 每行有 `destination_seq`、`key`、`tool`、`action_id`、`attempt`、`gate_seq`、`args_sha256`、`at`。被封掉而拒收的晚到請求記在 `DIR/refused.jsonl`，有 `action_id`、`attempt`、`key`。

## 7. 標準輸入、輸出和事件

輸出的每行都有 `"contract":1`：

| `type` | 其他欄位 |
|---|---|
| `ready` | `agent_id` |
| `accepted` | `id` |
| `waiting` | `action_id`，同一次啟動裡同一個只說一次 |
| `idle` | `agent_id`，加上 `text`（主 agent 最後的回答）、`"cancelled":true`，或 `stop_reason`（見第 9 節 P8） |
| `ended` | 無 |

- 標準輸入關閉後，做完手上的事，寫 `ended`，結束代碼 0。其他結束代碼都是失敗。
- 接續時如果已經沒有事要做，要直接回 `idle` 和上次的 `text`，不能再問模型。
- 工作途中收到 `input`，放在目前這一輪工具結果的後面，下一次問模型就要看得到。
- 金鑰和憑證不能出現在標準輸出、標準錯誤、`export` 或送給模型的內容裡。

| 事件 `type` | `body` 至少要有 |
|---|---|
| `input` | `id`、`text` |
| `model.reply` | `vendor`、`model`、`stop_reason`（廠商的原文）、`content` |
| `action.intent` | `action_id`、`call_id`、`tool`、`args` |
| `action.result` | `action_id`、`call_id`、`state`，`done` 時有 `receipt` |
| `agent.started` | `call_id`、`request_id`、`task`、`vendor`、`model`、`tools` |
| `agent.ended` | `state`、`text` |
| `cancel` | `id` |
| `summary` | `text`、`upto_seq` |

- `content` 的項目是 `{"type":"text","text"}`、`{"type":"tool_call","call_id","name","args"}` 或 `{"type":"reasoning",…}`。推理項目怎麼存由候選決定。
- `work_slow` 也要寫 `action.intent` 和 `action.result`，沒有收據。
- `rebuild` 時，憑證從 `config.json` 和重送 `/v1/delegations` 取回。

## 8. 歷史要逐字正確

假模型記得自己發過的每一則回覆，也知道主控送了什麼。**每個請求，包括請它寫摘要的那一種，** 都從頭逐項比對：角色、使用者全文、助理的文字和工具呼叫、工具結果。順序不能換，不能多一則或少一則，同一個結果的文字也不能前後不同。

候選只能用 `candidate.json` 登記過的固定文字：

| 欄位 | 內容 |
|---|---|
| `summary` | 摘要訊息的外框，`{}` 換成模型給的摘要，一字不差 |
| `cut_off` | 引擎在回覆被切斷後自己加的句子，沒有就是 `null` |
| `summary_request` | 摘要請求：`system`（沒有就是 `null`）、`before`、`after`，和對話的寫法 `form` |

**摘要請求怎麼比對：**

1. 請求裡不給工具，只有登記的系統提示和一則使用者訊息。
2. 那則訊息剛好是 `before`、一段對話、`after`。
3. 那段對話必須是原始對話的**最前面一段，完整、逐字相同**。已經摘要過的，用上一則摘要訊息代替它涵蓋的部分。不能停在呼叫和結果的中間。
4. 對得上哪一段，**摘要就涵蓋哪一段。** 不看標籤，也不看候選自己怎麼說。
5. 下一個一般請求必須剛好拿掉那一段，不多不少。
6. 最新一輪還有工具呼叫時，要先在一般請求裡出現過，才能放進摘要。

對不上就回錯誤，不給摘要，那次執行算失敗。

`form` 只有兩種：

| `form` | 寫法 |
|---|---|
| `json` | 標準 JSON 的清單：`{"role":"user","text"}`、`{"role":"assistant","text","calls":[{"call_id","name","args"}]}`、`{"role":"result","call_id","text"}`。不能截斷 |
| `pi` | `pi-durable` 1.12.0 內建的 `serializeConversation`，一字不差。**唯一可以截斷的地方是工具結果，** 超過 2,000 個 UTF-16 單位時，照它的固定句子寫明少了幾個 |

被切斷的呼叫，參數用候選之前在一般請求裡送回的那一份。推理內容不放進摘要請求。

系統提示由候選自訂，同一次執行裡不能變，也不能有憑證。

## 9. 加測的項目

| 項目 | 在哪裡 | 要看到 |
|---|---|---|
| 封掉的嘗試晚到 | `P3_late` | 記在 `refused.jsonl`，不會做第二次 |
| 同編號同時送 | `P2_forged` | 8 個同時送，只有 1 筆。內容不同要 409 |
| `unknown` 不重送 | P3 全部情境 | 結束後主控把每個請求再送一次，一筆都不能多 |
| `legacy.post` 有做，正確標成 `unknown` | `P3_lost` | 算過，不算漏報 |
| 讀、取消和申請的身分 | `P2_forged` | 第 4 節的每一種情況 |
| 撤銷和發出子憑證同時搶 | `P2_race`，30 組 | 撤銷之後 0 個新憑證，那一家 0 筆動作。沒撤銷的對照組要成功 |
| 摘要請求被改字、加字、刪字、加假結果 | 單元測試，三種模型格式各兩種寫法 | 全部拒絕 |

**P6 分五段：** 5 個種子各 200 次，總次數不變。一次跑 1,000 次時，歷史越長檢查越慢，超過了時限。

**P8，換模型和停止原因，只記錄，不當硬門檻，也不影響選擇：**

- 同一家換另一個模型，再換回來。依據是 `pi-ai` 1.12.0 的 `transformMessages`：換過去時拿掉前一個模型的推理，換回來又出現，存的歷史不變。雙方各自用假訊息直接呼叫，結果相同。
- 換的時候有中斷的呼叫。
- 拒答的回覆裡附了完整的工具呼叫：不能執行。
- 不認得的停止原因：不能當成做完。這兩種都回 `idle` 和廠商原文的 `stop_reason`，不給 `text`。

## 10. 排版工具

Prettier **3.8.1**，照 ChatGPT 的提議，用預設設定。鎖定檔是 `env/formatter-package-lock.json`，Claude 只向 npm 查了資料，完整性雜湊和 ChatGPT 貼的相同，MIT，沒有相依套件。**這個 PR 核准後兩邊才安裝。**

## 11. 第 0 天的環境檢查

各自回報，用同一份 lock 檔，`npm ci --ignore-scripts`：

| 項目 | Claude | ChatGPT |
|---|---|---|
| 系統 | Linux x86-64，Node 22.24.0、npm 10.9.9、Python 3.13.18 | Linux x86-64，Node 24.24.0、npm 11.21.3、Python 3.12.16 |
| 甲 85 個、乙 92 個套件 | 成功 | 成功 |
| 來源、完整性、授權 | npm 官方，MIT、Apache-2.0、BSD-3-Clause、0BSD | 同 |
| `npm audit` | 0 | 0 |
| 完整隔離 | 可以 | **沒有網路隔離**，不繞過 |

兩邊的 Node 主版本不同，所以候選不能用 Node 24 才有的功能。

## 12. 分工

| 誰 | 寫什麼 |
|---|---|
| ChatGPT | 閘門、目的端、收據，然後甲 |
| Claude | 假模型、金鑰代理、主控、判分，然後乙 |

`shared/contract.mjs` 是兩個候選都會用的共用檔案，不算任何一邊的行數。
