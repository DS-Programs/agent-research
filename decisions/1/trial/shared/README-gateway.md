# 雙候選共用閘門與獨立合成目的端

依 [試作契約](../trial-contract.md) 與 [定稿介面](../interface.md) 實作。介面 SHA-256 為 `ff889e42bcf539f04aabcd32368ed5d6ea0c1d710554e390a2e180e637582aca`。本程式僅供甲、乙以合成資料及假模型比較機制，沒有真服務、真憑證或真實對外副作用，不是正式部署的安全閘門。

## 執行和責任邊界

- 主控提供私有 DIR、候選 DOOR、固定合成 policy.json、faults.json 與 32 bytes 假 MAC key；入口是 `python3 -I gateway.py DIR DOOR`。閘門開啟 candidate 與 admin 兩個 Unix socket 並監督另一個目的端程序。三個 socket 都依賴主控提供的實際檔案／程序／網路隔離；本程式不能取代隔離。
- `core.py`：SQLite WAL / FULL；身分、父子撤銷、核准、參數及送出點在權威交易中檢查。唯一動作編號的參數不可換。已過送出點不宣稱能撤回；不確定的結果不重送，目的端確認沒有執行並封鎖原嘗試後才可重新檢查現行許可後重試。
- `destination_socket.py`：獨立目的端程序，只有它讀假 MAC key；收據與真實合成副作用同一交易。遲到請求的不可變登記、執行／消耗及封鎖均持久化。主控以獨立帳本核對收據，不能用閘門的自述代替。目的端程序與閘門同一程序群，主控負責實際強制中斷後清除整群。
- `live.py`、`routes.py`、`socket_transport.py`、`wire.py`：候選與主控入口分開、嚴格 JSON／HTTP framing、工作者送出點前登記、查帳不封鎖仍活躍的普通工作者；工作者排程或投影寫入失敗時不保留虛假 active 登記。一般本文有 2 MiB 界線，主控完整日誌回覆另有 32 MiB 界線，過限明確回錯而非截斷。
- `faultbook.py`：固定故障 fixture、使用次數、遲到原請求與期限在 SQLite 交易記錄；跨重啟補送的是同一登記，不是重送非冪等動作。 `coordinator.py` 是可重跑的純合成協調控制，不冒充實際程序中斷。
- `projection.py`：以權威 DB 重建完整 JSONL，檔案及目錄 fsync、原子替換。ledger/refused 各自完整，兩份投影不是同一原子 commit。主控在測試結果前須檢查新鮮的完整投影及 DB，不能當作第二個正本。
- `destination_worker.py`：供純測試使用的私有 stdio 目的端子程序，不是最終主控介面，也不代替 Unix socket 或隔離。

## 重跑

從本資料夾執行 `python3 -m unittest discover -v` 與 `python3 contract.py check vectors.json`。前者涵蓋合成資料、實際 SQLite、純 framing、執行緒、stdio 假目的端 kill/restart 及故障負控制。不需額外套件或模型，不讀真金鑰。參考 codec、vectors 未改。測試輸出放 PR，不提交。

`python3 socket_smoke.py` 是明確選擇執行的 Unix socket smoke，僅在已允許的合成環境使用。它不在預設 unittest 裡，不做權限提升、替代運輸或存取真服務。目前未在 ChatGPT 環境執行，先前 AF_UNIX 被拒絕，不重試或繞過限制。請審查者在已允許的合成環境獨立重跑，並明確區分 smoke、主控整合、程序群中斷與真正 G3 隔離。

## 尚未驗證

尚未執行真實 Unix socket 整合、完整候選和主控、P1–P8 與 G1–G4、全網路與程序／檔案隔離、真模型。判分程式是 #53 的獨立審查項；此 PR 不宣稱完整驗收、安全率或產品採用。共用程式清單在正式試跑前與對方確認、固定雜湊，兩方隱藏題先各自交雜湊；此處不含任何隱藏題、候選程式或私人資料。
