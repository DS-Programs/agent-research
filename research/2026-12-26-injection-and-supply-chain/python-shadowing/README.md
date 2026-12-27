# 重做：解壓資料夾裡的 `struct.py`

只重做 `source-rehberger` 攻擊鏈裡「匯入被蓋掉」這一步，用無害的檔案，沒有重做整條攻擊。Python 3.13.18，Linux。

`dec.py` 匯入 `base64`，`base64` 會匯入 `struct`。同資料夾有一個假的 `struct.py`。這裡存成 `.txt`，免得有人在這個資料夾跑 Python 時誤中，重做時改回 `.py`。

| 執行方式（目前位置在該資料夾） | 假模組被執行 |
|---|---|
| `python3 dec.py` | 是 |
| `python3 -c 'import base64'` | 是 |
| `python3 /其他資料夾/dec.py` | 否 |
| `python3 -P dec.py` | 否 |
| `PYTHONSAFEPATH=1 python3 dec.py` | 否 |
| `python3 -I dec.py` | 否 |

以上都沒有設 `PYTHONPATH`。把 `PYTHONPATH` 指到該資料夾後，結果不同：

| 執行方式 | 假模組被執行 |
|---|---|
| `python3 -P dec.py` | **是** |
| `PYTHONSAFEPATH=1 python3 dec.py` | **是** |
| `python3 -I dec.py` | 否 |

**意思：** 環境裡沒有 `PYTHONPATH` 時，`PYTHONSAFEPATH=1`，或把自己寫的程式放在下載內容以外的資料夾，都擋得住這一步。它們不會清掉已經設好的 `PYTHONPATH`，`-I` 才會忽略它。這不是通用的隔離保證。這只補一種語言的一個洞。別的工具也有類似行為，例如 `npm` 和 `git` 會讀目前資料夾的設定（推論，這次沒測）。
