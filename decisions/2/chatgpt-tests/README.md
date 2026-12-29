# 記憶機制合成驗證

原型只用 Python 3.12 標準函式庫，不需要模型、帳號、網路或第三方套件。候選輸入與評分器的 oracle 檔案按接口分開，但同 UID，**不是硬隔離**。測試使用暫存副本，不會修改其他 repo 檔案。全部資料為合成。

在新的暫存資料夾複製本資料夾內容後執行以下指令（不要在已有測試 DB 的目錄重跑，資料會累積）。不提交生成的資料、索引及測試輸出：

```sh
for n in 100 1000 10000; do
  python3 fixture.py "$n" "fixture-$n"
  mkdir -p "baseline/run-$n/input"
  python3 - "$n" <<'PY'
import json,sys,pathlib
n=sys.argv[1]
src=pathlib.Path(f'fixture-{n}/queries.jsonl')
dst=pathlib.Path(f'baseline/run-{n}/input/queries-sanitized.jsonl')
with dst.open('w',encoding='utf-8') as f:
    for q in map(json.loads,src.open(encoding='utf-8')):
        f.write(json.dumps({k:v for k,v in q.items() if k in {'id','project','text','as_of_day'}},ensure_ascii=False)+'\n')
PY
  for mode in A C; do
    python3 baseline/retrieve.py "$mode" "fixture-$n/events.jsonl" "baseline/run-$n/input/queries-sanitized.jsonl" "baseline/run-$n/$mode"
  done
  python3 baseline/eval.py "fixture-$n" "baseline/run-$n"
  python3 files/file_memory.py "fixture-$n/events.jsonl" "baseline/run-$n/input/queries-sanitized.jsonl" "files/run-$n"
  python3 ledger/ledger.py run "fixture-$n/events.jsonl" "baseline/run-$n/input/queries-sanitized.jsonl" "ledger/v2-$n"
done
python3 files/eval.py
python3 ledger/eval.py
python3 ledger/verify.py
python3 ledger/supplemental.py
```

其中 verify.py 用 subprocess 模擬自己建立的暫存資料庫之交易前後中斷（不會殺其他程序）；supplemental.py 只會調用自己的合成收據 writer。所有取回結果只證明固定腳本的機制，不等於真模型採信或安全邊界。fixture 和 oracle 是 issue #19 定稿的合成共同測試。不使用任何真憑證。實際模型與 OS 隔離仍待驗證。
