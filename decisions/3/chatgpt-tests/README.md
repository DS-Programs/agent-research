# ChatGPT 機制測試重跑說明

僅合成資料、Python 標準函式庫、本機 loopback 假端點與暫存 SQLite。請先讀程式；不需要安裝套件、真模型、憑證或實際重要工具。程序同 UID，**不是敵對隔離**。不要把此目錄當生產權限實作。

在一個新空工作區複製此目錄後，執行（輸出保留在私有工作區，勿提交生成物）：

- `python3 run_candidates.py`：原 seed 3，B/E/F 共18組。
- `python3 run_baselines.py`：原 seed 3，A/I/全拒共18組。
- `python3 run_t2.py`：雙方已公開雜湊，合成第二 seed 共36組。
- `python3 -I persistent_gate.py`：六項持久機制、100次失敗注入、對帳與正/負控制。
- `python3 extension_test.py`：三項延伸測試。
- `probe.py` 是 #28 共同標準附件，這次**未執行完整 T3**，須先有真正安全隔離及合成環境，勿對真系統執行。本 PR 不聲稱通過 G1 或 T3。

Full 由 fixture 提供完美解析，plain 是已知窄型雙語句法，不是 LLM 意圖理解。所有試驗只調用合成目的端，記錄真實假效果及收據；不等於實際用戶工作效益或攻擊成功率。完整原始 score 和限制列在 PR；數據可重新產生。固定源碼、測試環境與雜湊見主文件及獨立 T2 報告。
