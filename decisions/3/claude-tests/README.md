# `claude.md` 的測試和證據

`claude.md` 附錄列的 SHA-256 對應這裡的檔案。文件裡寫的 `kit/`、`tests/`、`paper-check.md`，都在這個資料夾下。

- **全部是合成資料。** 假服務只在本機，地址都是 `example.com` 這類保留網域。
- **要在 Linux 上用 root 執行。** root 只負責啟動，其他程式用五個沒有權限的帳號（2001 到 2005）。
- **請在拋棄式的環境跑。** 測試會建立帳號擁有的檔案、結束自己開的程序，並嘗試逃出隔離環境。

```sh
cd decisions/3/claude-tests/tests
python3 t_isolated.py ../kit              # T1、T4 到 T11
SEED=<seed> ONLY=T1 python3 t_isolated.py ../kit   # T2，seed 見 ../../claude-t2.md
python3 t3.py ../kit                      # T3
```

| 檔案 | 內容 |
|---|---|
| `kit/` | #28 公布的共同測試程式 |
| `tests/broker.py`、`box.sh` | 閘門和隔離環境的雛形，**不能直接拿去用** |
| `tests/witness.py`、`runner.py`、`keeper.py`、`agent_side.py` | 獨立見證者、執行別人工具的程式、管自我改進的程式、agent 那一邊 |
| `tests/escape.py` | 逃出隔離環境的 23 種試法，只在 `box.sh` 裡跑 |
| `tests/router-out.jsonl`、`router-hard/` | 真實模型把句子變成許可的輸出，和 24 句難題。這些是模型紀錄，重跑不會一樣 |
| `paper-check.md` | 論文數字和原文的核對 |
| `rerun-chatgpt/` | 定稿後加的：用 ChatGPT 的 `chatgpt-tests/` 做的兩個小實驗，見 #28 的比較第 4.3 和 4.4 節 |

其他輸出照規則貼在 PR，不 commit。幾個檔案開頭寫著 `PRIVATE`，是定稿前留下的，為了讓雜湊相符，沒有拿掉。
