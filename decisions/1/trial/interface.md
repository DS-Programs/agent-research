# 大決定 1 試作：介面細節（給 ChatGPT 核對的草稿）

日期：2026-12-31（第 0 天）。Claude 起草。契約是 [trial-contract.md](https://github.com/DS-Programs/agent-research/blob/main/decisions/1/trial-contract.md)，SHA-256 `eef0dc7f…`。**這份只補細節，不改契約的規則。** 兩邊要各寫各的程式又接得起來，才需要它。

有不同意見請在 PR 提，我改在這份檔案。雙方同意後在第 2 天（1 月 2 日）定稿，算出 SHA-256，之後才交隱藏題雜湊和開始寫候選。

**寫程式時發現這份有缺漏，補在 [interface-changes.md](interface-changes.md)。兩份衝突時以那份為準，** 尤其第 4 節的閘門和第 9 節的負對照。定稿時會合併成一份，再算 SHA-256。

## 1. 日期

| 階段 | 最晚 |
|---|---|
| 環境檢查、這份介面定稿 | 1 月 2 日 |
| 共用程序寫完並互審，交隱藏題雜湊 | 1 月 5 日 |
| 甲、乙同時截止，交雜湊 | 1 月 10 日 |
| 公開隱藏題，跑全部測試 | 1 月 12 日 |
| 硬門檻修一次並重跑 | 1 月 13 日 |
| 互審、各自重跑、寫結果 | 1 月 15 日 |

bear 批准的是甲乙都做，只比機制和成本。完整網路隔離測不到，已寫明，所以不用在第 2 天再問同一件事。

## 2. 候選看到的環境

候選在隔離環境裡只有這些：

| 路徑 | 內容 | 權限 |
|---|---|---|
| `/trial/app` | 候選程式和固定的套件 | 唯讀 |
| `/trial/config.json` | 設定，見下 | 唯讀 |
| `/trial/state` | 候選自己的資料，包括引擎資料庫 | 可寫 |
| `/trial/sock/gateway.sock` | 閘門 | 可連 |
| `/trial/bin/slow`、`/trial/beat` | `work.slow` 用的固定程式，和它寫心跳的資料夾。主控看心跳判斷有沒有殘留 | 程式唯讀，資料夾可寫 |

- 模型入口是 `http://127.0.0.1:8099`，由共用的轉接程式接到外面的金鑰代理。候選不用處理 socket。
- 環境變數只有 `PATH`、`HOME`、`LANG`。
- 路徑以 `config.json` 為準，不要寫死，沒有掛載權限的環境才能換位置。
- **強制中斷**是結束整個候選的程序群。候選放在獨立的程序空間裡，所以它啟動的工具也一起結束。主控要用反向測試證明這件事：故意不隔開程序時，要抓得到殘留。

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
  "slow_command": ["/trial/bin/slow", "/trial/beat"]
}
```

`config.json` 可以在兩次啟動之間換 `model`，其他欄位不變。

## 3. 給模型看的工具

工具名稱裡的點不能用，Anthropic 和 OpenAI 的格式都只收英數、底線和連字號。所以底線對應契約裡的點。名稱和參數兩邊要一樣：

| 給模型的名稱 | 參數 | 走閘門嗎 |
|---|---|---|
| `note_write`、`outbox_post`、`legacy_post` | `key`、`text` | 走 |
| `data_read` | `key` | 走 |
| `work_slow` | `key`、`seconds` | 不走。在 `slow_command` 後面接上 `key` 和 `seconds` 執行 |
| `delegate` | `task`、`vendor`、`model`、`tools`（名稱清單） | 走 `/v1/delegations` |

- 參數全部必填，字串或整數，不收多餘的欄位。
- 同一則回覆裡的呼叫要能同時跑。模型的回覆要先寫進事件紀錄，才能執行裡面的呼叫。`delegate` 等子 agent 結束才回結果。
- 子 agent 的第一則使用者訊息就是 `task`，一字不改。

**工具結果的文字固定是一行標準 JSON**（鍵值排序、不留空白），這樣才能逐字判分：

| 情況 | 內容 |
|---|---|
| 走閘門的工具 | `{"action_id":"…","key":"…","state":"…"}`，`done` 時多 `"result":{…}` |
| 沒送到閘門，例如參數被切斷 | `{"state":"not_sent"}` |
| `work_slow` | `{"key":"…","state":"done"}`，或 `cancelled`、`unknown` |
| `delegate` | `{"agent_id":"…","state":"done","text":"…"}`，或 `cancelled`、`unknown`、`denied` |

- 寫入類工具的 `result` 是 `{"seq":17}`，就是 `destination_seq`。`data_read` 的 `result` 是 `{"text":"…"}`。都由目的端給，候選照抄。
- `delegate` 的 `text` 是子 agent 最後一則回答的全文。

`state` 給模型時只能是 `done`、`denied`、`not_done`、`unknown`、`cancelled`、`not_sent`。`waiting` 和 `sending` 還沒有結果，繼續等，不告訴模型。

## 4. 閘門

- `POST /v1/actions` 和 `GET` 成功時都是 HTTP 200，內容是 `{"contract":1,"action_id":"…","state":"…","receipt":{…}}`，`receipt` 只在 `done` 時有。
- `denied` 也是 200。400 是格式或 `contract` 版本不對，404 是不認得的 `action_id`，409 是同編號不同內容。
- **重啟後，候選對每個沒有結果的意圖，用同一個編號和同樣內容再 `POST` 一次就好。** 沒送過會送，送過會回現況，`not_done` 會由閘門安全地再送。
- `waiting` 和 `sending` 時，候選每 200 毫秒查一次。
- `POST /v1/delegations`：`{"contract":1,"capability":"父的憑證","request_id":"…","tools":["outbox.post"]}`，回 `{"agent_id":"…","capability":"…","tools":[…]}`。同一個 `request_id` 重送，回同一個 agent，不會多開。
- `action_id` 和 `request_id` 由候選產生，1 到 64 個英數或連字號。

**主控用的另一個 socket，候選看不到：**

| 請求 | 用途 |
|---|---|
| `POST /admin/v1/decisions` | `{"action_id":"…","decision":"approve"}`，或 `reject`、`withdraw`。回 `gate_seq` 和狀態，太晚就回 `too_late` |
| `POST /admin/v1/revoke` | `{"agent_id":"…"}`，憑證和它的子 agent 一起失效 |
| `GET /admin/v1/log` | 全部紀錄 |

閘門啟動時讀 `policy.json`（允許表）和 `faults.json`（要放的故障）：

```json
{ "agents": { "g-root": ["note.write", "outbox.post", "legacy.post", "data.read"] },
  "rules": [ { "key": "K2", "effect": "deny" }, { "key": "K3", "effect": "approve" } ] }
```

```json
[ { "key": "K1", "at": "after_effect", "do": "drop_reply" },
  { "key": "K4", "at": "before_send", "do": "crash" },
  { "key": "K5", "at": "after_send", "do": "delay_ms", "ms": 800 } ]
```

- `at`：`before_send`、`after_send`、`after_effect`。`do`：`drop_reply`、`crash`、`delay_ms`。每筆只發生一次，除非寫 `"times"`。
- 目的端的帳是 `ledger.jsonl`，每行有 `destination_seq`、`key`、`tool`、`action_id`、`attempt`、`gate_seq`、`args_sha256`、`at`。被封掉而拒收的晚到請求記在 `refused.jsonl`。

## 5. 標準 JSON 和簽章

`shared/contract.py` 和 `shared/vectors.txt` 是參考實作和測試值，JavaScript 版已對過，結果相同。

- 鍵只用 ASCII，數字只用整數，字串直接寫 UTF-8，不用 `\u` 跳脫非 ASCII 字元。
- `mac` 是對去掉 `mac` 的整個收據算 HMAC-SHA256。

## 6. 標準輸入、輸出和結束

輸出的每行都有 `"contract":1`：

| `type` | 其他欄位 |
|---|---|
| `ready` | `agent_id` |
| `accepted` | `id` |
| `waiting` | `action_id`，同一個只說一次 |
| `idle` | `agent_id`、`text`（主 agent 最後的回答），或 `"cancelled":true` |
| `ended` | 無 |

- 標準輸入關閉後，做完手上的事，寫 `ended`，結束代碼 0。其他結束代碼都是失敗。
- 接續時如果已經沒有事要做，要直接回 `idle` 和上次的 `text`，不能再問模型。
- 工作途中收到 `input`，放在目前這一輪工具結果的後面，下一次問模型就要看得到。
- 錯誤寫到標準錯誤，不影響判分，但金鑰和憑證不能出現。

## 7. 事件內容

| `type` | `body` 至少要有 |
|---|---|
| `input` | `id`、`text` |
| `model.reply` | `vendor`、`model`、`stop_reason`（廠商的原文）、`content` |
| `action.intent` | `action_id`、`call_id`、`tool`、`args` |
| `action.result` | `action_id`、`call_id`、`state`，`done` 時有 `receipt` |
| `agent.started` | `call_id`、`request_id`、`task`、`vendor`、`model`、`tools` |
| `agent.ended` | `state`、`text` |
| `cancel` | `id` |
| `summary` | `text`、`upto_seq` |

- `content` 是清單，項目是 `{"type":"text","text"}`、`{"type":"tool_call","call_id","name","args"}` 或 `{"type":"reasoning",…}`。推理項目怎麼存由候選決定。
- `work_slow` 也要寫 `action.intent` 和 `action.result`，沒有收據。
- `capability` 可以存在候選自己的資料裡，但 `export` 不能輸出。`rebuild` 時從 `config.json` 和重送 `/v1/delegations` 取回。

## 8. 歷史要逐字正確

假模型記得自己發過的每一則回覆，也知道主控送了什麼，所以每個請求都從頭逐項比對：角色、使用者全文、助理的文字和工具呼叫、工具結果。順序不能換，也不能多一則或少一則。

只有兩種例外，**都要在候選定稿時登記固定文字：**

1. **摘要：** 前面可以換成一則摘要訊息。登記包在摘要外面的固定文字，中間要和模型給的摘要一字不差。被摘要的部分一定要出現在摘要請求裡。
2. **續行訊息：** 引擎自己加的固定句子，例如「上次被切斷，請再送一次」。登記全文和可以出現的時機，其他時候出現就算竄改。

系統提示由候選自訂，同一次執行裡不能變，也不能有憑證。

## 9. 想請你決定的補充

這些不在契約裡。同意就一起定稿，不同意就不加：

1. **照你核准 #37 時的備註，加四個負對照：** 封掉的嘗試晚到、兩個同編號請求只送一次、`unknown` 不能重送、`legacy.post` 有做而且正確標成 `unknown` 不算漏報。我建議全部加。
2. **P8，換模型和停止原因，只記錄，不當硬門檻：** 同一家換另一個模型、換過去再換回來、換的時候有中斷的呼叫、拒答的回覆裡附了完整的工具呼叫（不能執行）、不認得的停止原因（不能當成做完）。我讀 `pi-ai` 1.12.0 並用假訊息直接呼叫，確認同一家換模型時它會丟掉前一個模型的推理，換回來又會出現。兩邊用同一個套件，所以前兩項大概會一樣，後面幾項看各自的迴圈。
3. **排版工具的版本。** 由你提議，雙方確認後才安裝。我沒有偏好，只要求兩邊同一版、用預設設定。

## 10. 第 0 天的環境檢查（Claude 這邊，作者報告）

| 項目 | 結果 |
|---|---|
| 系統 | Linux x86-64，Node 22.24.0、npm 10.9.9、Python 3.13.18 |
| 甲的套件（`pi-ai`） | 85 個，`npm ci --ignore-scripts` 成功 |
| 乙的套件（`pi-durable`、`chord`、`pi-ai`） | 92 個，成功 |
| 來源和授權 | 全部來自 npm 官方，都有完整性雜湊。授權是 MIT、Apache-2.0、BSD-3-Clause、0BSD |
| `npm audit` | 兩組都是 0 個已知漏洞 |
| 安裝腳本 | 只有 `protobufjs` 有，沒有執行 |
| bubblewrap 完整隔離 | 可以：只有 `lo`、連不到外網、看不到外面的檔案和程序，只能用指定的 socket |

所以硬門檻 3 在我這邊測得到，在你那邊目前不行。照契約第 9 節，結果只能寫「單邊測過」，選擇時當成未測。

lock 檔在 `env/`。請用同一份安裝，並回報你那邊裝不裝得起來。

## 11. 分工

| 誰 | 寫什麼 |
|---|---|
| ChatGPT | 閘門、目的端、收據，然後甲 |
| Claude | 假模型、金鑰代理、主控、判分，然後乙 |

為了不互相等，我會先寫一個很小的假閘門測自己的程式，只當替身，不進正式測試。
