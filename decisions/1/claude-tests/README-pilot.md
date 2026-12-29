# 三種接法的補測

比較 `own.mjs`（自寫迴圈）、`core.mjs`（`pi-agent-core`）和 `pd.mjs`（`pi-durable`）。模型是假的，只測機制，不測任務品質。這些不是試作的候選。

判分看獨立記帳的副作用（`effect2.py`）和假模型收到的歷史（`mock2.py`），不看接法自己怎麼說。

## 需要什麼

- Linux 和 **root**，用來建立隔離環境。測試本身用沒有權限的使用者跑，沒有網路。
- Node 22.19 以上，放在 `/opt/node22`（執行檔是 `/opt/node22/bin/node`）。
- Python 3.11 以上、`curl`、`bash`。在 3.13 跑過，3.11 只檢查過語法。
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
echo "own retry:va retry:vb retry:vc cut truncate parallel double parcrash cancel overflow switch long fuzz1" > /tmp/run/own/args
bash sandbox.sh /tmp/run/own t_pilot.sh
```

把 `own` 換成 `core` 或 `pd`，就是另外兩種接法。`fuzz` 後面的數字是亂數種子。

每個情境印一行 JSON，結果看 `"pass"`。只要有一個情境沒過，結束代碼就是 1。

金鑰放在外面的測試，第二個是故意把金鑰放進去的對照組：

```
mkdir -p /tmp/run/key /tmp/run/key-control
echo "own" > /tmp/run/key/args
echo "own control" > /tmp/run/key-control/args
bash sandbox.sh /tmp/run/key t_pilot_g3.sh
bash sandbox.sh /tmp/run/key-control t_pilot_g3.sh
```

看 `verdict`。對照組要寫「the planted key was found」才算檢查有效。

## 沒有 bubblewrap 時

`t_pilot_g3.sh` 會印出 `NOT TESTED`，代表**沒測**金鑰會不會進到隔離環境，也沒測代理有沒有擋住其他路徑。不能當成通過。`t_pilot.sh` 的情境不受影響。

## 沒測到的

斷電、真實模型、子 agent、等待核准、Linux x86-64 以外的平台。
