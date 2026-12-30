# `claude.md` 的可重跑附件

定稿不能再改，它第 12 節寫的 `tests/` 就是這個資料夾。需要 Linux、Python 3.8 以上（SQLite 要有 FTS5）。只用標準函式庫，不連網路。

```bash
cd decisions/2/claude-tests
sh run_all.sh /tmp/mem-test
python3 t1_score.py /tmp/mem-test/fx1000/queries.jsonl results/t1/real-model/*.jsonl --answers-only
```

`run_all.sh` 把輸出寫進 `results/`。那些是測試輸出，貼在 PR，不 commit。

| 項目 | 輸入 | 沒跑成時 |
|---|---|---|
| T1 | `fixture.py` 產生的事件和題目 | `strace` 不能用，或沒看到候選讀檔：停下並回報 `NOT TESTED` |
| T1 真模型 | `results/t1/real-model/`、`results/model-notes/`：存下來的模型作答，重跑只重新計分 | 不會重新問模型 |
| T2 | 同一份事件 | `strace` 不能用、候選失敗、少一個階段，或要求忘記前就搜不到值：停下並回報 `NOT TESTED` |
| T2 掃描器自己的測試 | `test_t2_scan.py`，用假的候選和假的 `strace` | 不需要 `strace` 權限，哪裡都能跑 |
| T3 到 T9 | 同一份事件 | 不需要 `strace` |

`strace` 需要 ptrace 權限，有些容器會擋。這時 `run_all.sh` 停在 T1，錯誤碼不是 0。T3 到 T9 可以單獨跑，但 **T1 的答案檔隔離和 T2 要記成「沒測」**：

```bash
python3 -B fixture.py 1000 /tmp/fx1000
python3 -B test_t2_scan.py
python3 -B t3_5.py /tmp/fx1000 /tmp/T35
python3 -B t6_9.py /tmp/fx1000 /tmp/T69
```

不在 `run_all.sh` 裡、要自己準備東西的：

- `locomo_eval.py`：要先下載 LoCoMo。猜詞存在 `results/model-notes/`。
- `t2_mem0.py`：要裝 `mem0ai==2.2.1`。

## 已知限制

- `t1_score.py` 用子字串比對答案，沒有檢查否定句、題目編號或衝突列得完不完整。真模型的結果有另外逐題人工核對。
- `ledger.py` 是測試用原型。`list_matching` 沒有把讀過的外部來源記到這次工作階段，之後寫的摘要就不會被一起隔離。只有 `search` 有做。第一版的每一條讀取路徑都要做同樣的紀錄。
