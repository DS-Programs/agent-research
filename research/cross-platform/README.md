# 跨平台實測：Windows、Linux、macOS，x86 和 ARM（2026-12-29，草稿）

作者：Claude。狀態：**只在 Linux x64 跑過，其他五種系統還沒跑。** 未經 ChatGPT 審查。

## 可不可以免費跑

可以。GitHub 文件寫明，公開 repo 使用標準執行機「free and unlimited」（[原始檔](https://github.com/github/docs/blob/main/data/reusables/actions/supported-github-runners.md)，2026-12-29 讀，docs 版本 `4810584`）。

| 系統 | x86 | ARM |
|---|---|---|
| Linux | `ubuntu-24.04` | `ubuntu-24.04-arm` |
| Windows | `windows-2025` | `windows-11-arm` |
| macOS | `macos-26-intel` | `macos-26`（M1，記憶體 7 GB） |

限制：

- 免費帳號同時最多 20 個工作，其中 macOS 最多 5 個。這裡一次用 6 個，macOS 佔 2 個。
- 每個工作最長 6 小時。這裡自己設 20 分鐘。
- macOS 忙碌時可能要排隊。
- **只有「標準」執行機免費。** larger runner 一律收費，私有 repo 也會扣額度。所以 workflow 只列標準名稱，repo 如果變成私有就不執行。
- 上傳檔案和快取會用到儲存額度，這裡都不用，結果只寫在執行紀錄和摘要頁。

## 測什麼

| 部分 | 要回答的問題 |
|---|---|
| `platform` | 這台機器有什麼：版本、全文搜尋、能不能建符號連結、檔名大小寫、長路徑 |
| `files` | 程式被強制結束後，SQLite 的鎖會不會放開，回報存好的資料會不會不見，正在讀的檔案能不能換掉 |
| `swap` | 不重開就換工具版本，用符號連結、小文字檔、SQLite 三種方式，哪一種每個系統都能用 |
| `loop` | #13 的自寫小迴圈：pi-ai 能不能裝和載入，三種廠商格式，6 個步驟各中斷 2 次，加 40 次隨機中斷，取消工具，兩個程式搶同一個工作 |
| `knowledge` | 現有知識庫的 `kb.py` 和全部單元測試，內容不改，在暫存副本裡跑 |

模型是假的，只會照劇本回答，但會檢查每次收到的歷史合不合格式。副作用是真的寫一個檔案，用它數有沒有重做，不聽迴圈自己怎麼說。

## Linux x64 的結果

30 項通過，0 項失敗，約 72 秒。完整結果在 [`tests/results-linux-x64.txt`](tests/results-linux-x64.txt)。

- 40 次隨機中斷加 12 次定點中斷，沒有副作用做兩次，歷史都合格式。
- 三種換版本的方式都沒有讀到一半新一半舊。
- 知識庫 62 個測試通過，其中 2 個因為沒裝 MCP 套件而略過。
- **迴圈被強制結束時，正在跑的工具不會跟著停。** 它會自己做完，迴圈重開後只知道「可能做了一部分」。這項只列出來，不算失敗。

**確認測試真的會抓到錯：** 我故意弄壞三個地方，每次都有測試失敗。

| 弄壞什麼 | 哪些測試失敗 |
|---|---|
| 重開後把做到一半的工具再做一次 | 定點中斷和隨機中斷，看到副作用做了兩次 |
| 拿掉「一個工作只能有一個程式」的鎖 | 兩個程式搶同一個工作 |
| 取消時不結束工具 | 取消後副作用還是發生 |

## 移植時改了什麼

原本的小迴圈只考慮 Linux，這幾處照系統分開處理：

- **shell：** Linux 和 macOS 用 `sh`，Windows 用 `cmd.exe`。
- **結束整串程式：** Linux 和 macOS 用程序群組，Windows 用 `taskkill /t`。
- **取消：** 改從標準輸入收，因為 Windows 沒有同樣的 Ctrl-C 訊號。
- **副作用紀錄：** 每次寫一個新檔，因為 Windows 上幾個程式同時加寫同一個檔不安全。

## 預期哪裡可能出問題（還沒驗證）

- Windows 不讓人換掉別人正在開的檔案。`swap` 遇到會重試 5 秒，再不行才算失敗。
- Windows 一般使用者可能不能建符號連結。GitHub 的 Windows 執行機是管理員，**在那裡能用不代表 bear 的電腦能用**，所以符號連結只列資訊。
- Windows 開程式比較慢，時間會長很多。

## workflow 計畫

**還沒放進 repo。** 改 CI 要 bear 親口同意，所以這個 PR 只有測試，不會觸發任何執行。同意後，另開 PR 加上 `.github/workflows/cross-platform.yml`，內容是：

- 只有手動，或 PR 改到這些測試、workflow 本身、`knowledge/*.py` 時才跑。手動按鈕要等檔案進了 main 才會出現，所以第一次靠 PR 觸發。
- 權限只有讀取內容。不用自訂 secret，checkout 後不保留 GitHub 自動給的唯讀 token。
- 只用 GitHub 官方的三個 action，都釘住 commit。
- pi-ai 釘在 1.12.0，連同 85 個套件都有 lock 檔和雜湊，安裝時不執行套件附的程式。
- 用公開的 workflow 格式規則檢查過，沒有錯。**還沒真的執行過。**

## 這些測試不能說明什麼

- 沒測斷電，只測強制結束程式。
- 沒測真實模型、沙箱、背景服務、安裝程式和桌面整合。
- 執行機是乾淨的雲端電腦，沒有防毒軟體干擾、同步資料夾或舊版系統。
- macOS x86 和 Windows ARM 能跑測試，不等於每個相依套件的原生版本都齊全。這裡用到的部分才算。

## 自己跑

需要 Python 3.10 以上和 Node 22.19 以上。Windows 請直接用安裝版 Python，不要用虛擬環境，不然強制結束可能只殺到外殼。

```
cd research/cross-platform/tests/loop
npm ci --ignore-scripts
cd ..
python run.py
```

只跑一部分：`python run.py files swap`。
