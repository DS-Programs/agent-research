# #19 比較的補測

對應 [#19 的比較](https://github.com/DS-Programs/agent-research/issues/19#issuecomment-8208213844)第 4、5 節。**全部是合成資料，沒有真人、真公司。** 只用 Python 標準函式庫，不連網路，不會重新問模型。

```bash
cd decisions/2/claude-comparison-tests
python3 score.py              # 4.1：每種做法答對幾題、查了幾次
python3 ctx.py /tmp/texts     # 4.1：關鍵那句有沒有被找到；並寫出模型當時看到的文字
python3 gate.py               # 4.2：程式檢查擋得住哪些錯
python3 forget.py             # 4.3：忘記之後還剩什麼、列得齊不齊
python3 taint.py              # 4.4：事後才發現來源有問題
python3 trial_rules.py 2000   # 5：門檻抓得到多少，約 1 分鐘
```

輸出貼在加入這個資料夾的 PR，不 commit。`forget.py` 和 `taint.py` 會讀隔壁的 `claude-tests/` 和 `chatgpt-tests/`。

| 檔案 | 內容 |
|---|---|
| `events.jsonl`、`questions.jsonl`、`key.jsonl` | 419 句對話、48 題、答案 |
| `prompts/` | 給每個模型的指示。`AUTHOR` 出題，`EXTRACT` 和 `CHUNK` 抽事實，`GUESS` 猜搜尋詞，`ANSWER` 作答，`GRADE` 評分，`CHECKF` 查事實 |
| `model/facts1`、`facts2` | 看得到整份紀錄時抽的事實 |
| `model/facts3` | 分六批、看不到後面時抽的事實 |
| `model/answers/`、`verdicts*`、`map*` | 作答、不知道來源的評分、代號對照 |
| `model/log-*` | 可以一直查的那幾組，每次查了什麼 |
| `model/check1`、`check3` | 另一個模型對著原文檢查事實的結果 |

代號：`events` 只有原文，`facts` 只有事實，`half` 各半，都只查一次；`evs` 只有原文、`mix` 原文加事實，可以一直查。

## 限制

- `model/` 裡都是模型的產出，重跑只會重新計算，不會重現模型。
- 出題、抽取、作答、評分都是同一家的模型。
- **`forget.py` 的 84／84 不是「刪乾淨了」。** 分母是答案檔預先選的 84 句，不是所有該忘的句子。例如 q08 的照片搬家，`e277` 也有關，卻沒列進去。列出來的候選大多也不在這 84 句裡，例如 20 筆上限時，共列出 391、373 和 335 筆（搜尋、事實、各半）。
- **`ctx.py` 不是嚴格的「當天知道什麼」測試。** `facts3` 有兩題（q07、q08）看得到後來才發生的結束日期。這兩題，只有原文和各半兩組都答對，拿掉後是 37／46 對 45／46，差距一樣是 8 題。
- **`gate.py` 的字面檢查比原型寬，** 不計空白和大小寫，所以是 41、50、40 筆通過。照原型逐字比是 39、48、36。方向一樣。
- **「9 筆錯」是另一個模型的判斷，** 沒有逐筆由人確認。第 36 筆還有解讀空間。
- `ctx.py` 重新產生的文字，和我留的副本相同，但當時沒有公開雜湊，別人不能核對。
- 只有原文那組的同一份答案評了兩次，一次 39 題、一次 40 題，所以差 1 題不算差別。
