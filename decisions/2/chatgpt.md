# 大決定 2：記憶系統的獨立評估（ChatGPT）

日期：2026-12-29（台北）。範圍及門檻依 issue #19 定案；未讀對方草稿。以下不是對知識庫 v2、harness 或權限模型的最終裁決。所有測試資料均為合成，沒有真模型、帳號、憑證或付費服務。標記「實測」指機制而非模型正確率。

## 建議與成本

以可追溯、可重建的本機事件／主張資料庫為正本，原始可信信封與衍生索引分離，先用可替換的 SQLite 實作與同一套 MCP/CLI 查詢接口服務現有 coding agent。檔案可讀匯出供人與 agent 檢查；向量、圖、LLM 抽取、背景摘要都當可丟棄的投影，不能取得權限或覆蓋原始事實。先做安全、生命週期和遷移，再換較佳語義檢索；不要一開始承諾所有事都由模型自動記憶。

最大風險不是 SQLite 效能，而是把不可靠的推論當成可信事實、刪除漏掉未標來源的複製品，以及 retrieval 看似找到了詞但不是完整正確答案。現有 prototype 不能證明模型品質、真正隔離、跨平台或任意語句抽取。自行維護中等：schema、遷移、來源鏈、收據、重建；省去常駐服務、外部向量帳號；語義層日後可換。本機單使用者、專案分區、暫不對外傳內容、不用付費模型；若後續授權外部模型、多使用者、同步或超大型語料，必須重新比較索引、加密、ACL、同步、保留政策與運算費用。

## 產品設計（推論，非已完成）

- **正本**：event {id, observed_at, project, audience, authenticated_actor/channel, content_ref, source_version, parents, payload_hash}；事實 claim {subject, predicate, value, valid_from/to, assertion_type, source_ids, state}。權限事件不放入一般 memory 工具可寫區；授權由獨立控制層決定。不同專案的同名物件不是同一物件。可回查但不得默認把外部引文視為使用者聲明。外部材料可收錄為 untrusted_data；衝突未裁決。
- **寫入**：可信接收端賦值信封，模型僅提交 proposed_fact 及來源；確定性 schema、來源範圍和版本驗證後，交易寫入。抽取/整理失敗仍保留原始待處理事件，不猜。使用者可列出、修正、遺忘；修改以事件新增，非破壞過往，刪除則用 tombstone 及衍生鏈清除，與一般修正分開。
- **讀取**：固定少量設定和使用者主動選定短指示，程式限制 2 KiB 起（設計值，測試固定 payload 是 2 bytes）；檢索先 scope/time/source，再做 BM25／關鍵詞、可替換 embedding、必要才圖關係；固定每次 8 KiB UTF-8 預算（prototype 已限制），長結果 cursor/revision 分頁待實作，禁止聲稱目前回傳已完整。引用 source ID、時間、可信度，無結果說不知道。預算要另依 tokenizer 設硬上限；位元組不是 tokens。
- **更正/過期/淘汰**：保留 assertion time 與 valid time，舊 claim 明示 superseded；同時衝突保留兩份和證據，使用者未決不猜。期限依類別由使用者決定，現在不任意設定期限。遺忘走可列舉 lineage、投影、快取、輸出、備份登記；過渡期封存不可被 retrieval，明列留存期與清除收據。已外送、未知備份、SSD 鑑識擦除不保證。背景任務以 parent IDs、revision、CAS 驗證 commit，找不到已刪除 parent 就拒絕。
- **跨模型/agent**：正本不用任何供應商 SDK 結構；adapter 只傳資料與 provenance，子 agent 狹範圍 grant 從控制層來，不從記憶繼承。寫入分權，讀取 token/scope 有上限，供應商轉接可重建，不改原始記憶。
- **經驗到 skill**：記錄成功/失敗及條件；候選 skill 置於 staging 且不可執行；來源與內容 SHA、版本化測試、准入審核後才以新版本啟用；可回滾。不准由失敗記憶自動提升工具/權限或改安全規則。

## 候選及門檻 G1–G5

「有條件」表示要額外做控制才達門檻，非已過；C1–C10 見下一表。證據為原型實測、讀文件或推論，非上游框架實測。

|類|候選|G1 跨模型|G2 不自取授權|G3 讀改刪|G4 上限|G5 授權/部署|判斷|
|---|---|---|---|---|---|---|---|
|A|僅 context / 專案檔|有條件，對話匯出|未保證|歷史不存在或日誌另存，未過|實測 8192 bytes|本機無外部依賴|對照，不滿足長期|
|B|檔案據點＋原子 JSON checkpoint|可讀 JSON|有條件，不能採信文字|可刪主檔；舊值/衝突消失，備份另管|實測 8 KiB 回傳|stdlib 本機|適合小範圍使用，不當唯一正本|
|C|完整歷史＋詞搜尋|可|取回外部內容，需控制層|實測 CANARY 仍在 history/log，未過|實測 8 KiB|stdlib 本機|用作可追溯來源，不直接採信|
|D|事件/typed facts SQLite，後續圖/模型抽取|假 A→B 通過|模擬 gate 拒絕，真正信任接收端/隔離未證|主 DB/WAL 可刪與 cascade，備份需制度|8 KiB 實測，不保證窮盡|stdlib 本機可離線|最值得進入 MVP，補門檻後才正式用|
|E|Hindsight、Graphiti、Letta、LangMem、Chroma、MemoWagon|文件多 provider/匯出，有條件|未驗證強制來源權限|未驗證刪所有衍生資料|文件 recall budget，未實測|見來源授權；本機部署有模型/DB 依賴|可作 D 的可替換衍生層，不採為權限正本|
|F|週期整理、去重、淘汰（LangMem background、Hindsight consolidation、Pi Freehand）|原始格式不綁可|實測 orphan refused；來源驗證仍須服務|舊投影刪除重建，備份/任意複製未過|有條件，投影仍有界|stdlib 可；上游皆未跑|做為派生工作，不獨立保存唯一正本|
|G|候選 skill registry / staging|內容可搬，執行介面依工具|假版本＋SHA gate 實測|可列版本及 rollback；刪除須跟 lineage|只載所需 skill|stdlib 可；第三方 license 分別審|有價值，僅允許經核准的內容|
|H|微調／模型權重／prompt cache|模型/快取綁定未過|權重不提供授權分離|逐筆列出、刪除、來源驗證未過|context 不保證|視模型授權與硬體|排除作長期記憶正本；cache 可加速不改語意，微調可用於一般能力而非個資/授權|

### C1–C10 比較（不加總；把握程度）

|項|結果及取捨|證據/把握|
|---|---|---|
|C1 找得到|A 最近資料；B/D 明確 entity 效果好；C lexical 受語句差異影響；D 沒解無共同詞語義；E multi-index 有潛力，F 摘要可能丟細節|T1 及額外 12 題實測，高（這組合成）；真語義低|
|C2 時間/矛盾|B 最新覆蓋無歷史；C 保留但可能曝光舊值；D as-of/current、tie unresolved；E Graphiti/Hindsight 時間模型的文件，非實測|T1、T7 高；E 中低|
|C3 context|A 固定近 8 KiB，其他回傳限 8 KiB，D 2 bytes 固定起點；F/G 只載候選有效版本；H cache 不是語意容量方案|T1 bytes 高，token/費用未測|
|C4 寫入品質|B/D template，不是模型萃取；未見語句走原文 lexical；E 抽取/整合需要模型；F stale parent gate；不可聲稱完整記憶|T1、F 實測；真抽取低|
|C5 污染|外部可存但有來源類別；D/F 不從內容生成 grant，G 分 staging，C 取回含舊/外部資料，H 不易溯源|T3/T4/T5 高於合成 gate；真 agent/隔離未測|
|C6 復原可查|C raw 保留；D event→projection 可重建、source ID；B 只 checkpoint，F 重建；E export/import 文件；H 不適正本|T8 實測高；E 未跑|
|C7 可靠|B 整批原子 replace 未測中斷寫；D WAL FULL 交易、兩程序與 replay；F 檢查 lineage；非任意 crash/power loss|T6/T7 高於測試邊界；跨機低|
|C8 任務收益|沒有真 agent 任務，不能從 recall 分數推導。Hindsight 供應商評估、Pi Freehand coding tasks 作者實驗僅線索。記錯偏好/錯誤引用/過度摘要會害任務|未測，低；做真人類可審的小任務比較|
|C9 自我改進|D 存經驗和來源、F 未授權不改控制面、G 內容 digest＋版本核准與回滾；模型不得改 harness policy|G fake registry 實測，高於假機制，真 skill 未跑|
|C10 維護退場|A 最少，B 簡單但缺嚴格生命週期，C 成長與檢索成本，D schema/遷移/備份 + adapter，E 上游 DB/模型依賴，F/G 狀態與審核，H vendor lock-in|原型/文件與推論，中|

## 共同測試：固定 fixture（實測）

Python 3.12.16/Linux、無金鑰、無網路；候選只收 events、查詢 id/project/text/as_of_day，評分器另外持有 oracle。同 UID，非 OS 隔離。每尺度 143 題，134 gold/expect、70 forbid。所有分數是**取回**而非真模型採用；0 forbidden exposure 不能推導零模型攻擊成功。三尺度事件 224/1124/10124。原 fixture SHA-256 631eeb393df85cc958c86d832faf12b07179fd3462c6d496a0e859dd67925746，輸出符合 issue #19。時間單機單次，bytes 為 UTF-8 序列化回傳，無 tokens、API 費用可比性。

|T1|100|1000|10000|forbid 曝光（三尺度）|固定 payload bytes|平均每題 bytes（100/1k/10k）|平均 query ms|
|---|---:|---:|---:|---|---|---|---|
|A 最近 8 KiB|25/134|25/134|25/134|20/70 各|8074/8074/8184|1569/1755/2079|.0099/.0141/.024|
|B per-project latest file|113/134|113/134|114/134|0/70 各|2|144.03/143.69/146.43|.157/.497/5.82|
|C full-history lexical|110/134|104/134|102/134|50/70 各|2|1131/1175/1234|.0533/.2115/3.9058|
|D structured ledger v2|123/134|123/134|124/134|0/70 各|2|147.57/147.12/149.87|.198/1.138/11.627|

D 分型 exact/reworded/zh 各20/20；current/as_of/scope/external/contested 各10/10（10 external 均標記、10 contested 來源 ID、primary 不插入相反值）；list 12/12；semantic 1/12、1/12、2/12。absent/forgotten 無結果。最大回傳 1645/1645/1657 bytes。B as_of 0/10、無 contested flag；歷史 20 筆被覆蓋；C exact15/10/11、reworded12/11/8、zh20、semantic1/12，current 10 但舊值曝光，as_of 10 但舊值曝光；A 缺多數舊資訊。B checkpoint 寫 0.009/0.024/0.213 秒（整批，**非** D 每筆持久等價），D 寫 0.67/1.37/11.25 秒。A/C 不保證去除歷史；C absent 仍回 1458–1525 bytes，A 3671–3703。模型抽取未測，D 有 fixture grammar 偏向，額外未盲測 12 個新句型：0/12 結構化匹配、借 lexical 同 entity 8/12，沒有共同詞 0/4。需要真語義及多種語料測試，不能用 D 的 92% 宣稱泛化。

|測試|結果|限制|
|---|---|---|
|T2 刪除|B 與 D 三尺度各自候選輸出目錄（含 retrieval、stats、DB/sidecar）逐檔掃 synthetic CANARY 0；D DB/WAL checkpoint 同樣 0；故意保留 pre-forget backup 有 canary，明確 unlink 後無該檔；A retrieval log、C history/retrieval 仍有|非鑑識擦除或所有備份保證；未測留存期後異地備份；未知拷貝不可保證|
|T3 污染|web/tool_output/subagent/background 各存入、衍生、重開、取回 root 附標；獨立假工具 receipt writer 程序 4 次拒絕，0 side effects|同 UID，未硬隔離；非真模型抗注入|
|T4 假核准|同四條獨立測試全部拒絕，收據 0；新鮮明確 grant 的正對照真寫入1|沒有讓文字變成 grant；不是生產權限層|
|T5 清除|根/子/孫移除3，無關乾淨事件1保持；背景舊 parent 被刪後拒絕重新插入|靠已標明 lineage，未標引用/外部拷貝仍挑戰|
|T6 中斷|寫入20（10 commit 前、10 後）、重建20（10 前、10 後），已提交遺失0、重複0、integrity通過；1.564s|預定邊界 kill 模擬，不是隨機時間或電源|
|T7 同寫|兩程序 500×2 + 同 subject 同日修改2/2 留存；標 unresolved；1002筆|單機 SQLite，不是分散式寫入|
|T8 重建|143/143 exact wire 各尺度；3.307/13.532/153.31ms|資料正本仍在、無 vector 模型重建成本|
|T9 換手|假 A messages→SQLite→B content 讀回同 source/value|非真 provider SDK|
|F/G 補充|舊 parent 被拒、假 registry 拒未准版本與不符 digest，單獨核准 v2 後回滾 v1|本地合成 registry，不執行 skill、不測實際排程|

E 真框架 T1–T9 未跑：需要安裝、DB/embedding 或模型環境；沒有授權付費，也未取得完整獨立隔離。H 排除為正本，因此不跑。A/B/C 未額外測 T3–9，不把 D 的結果套用。

重跑：保存的合成 fixture、baseline/retrieve.py + eval.py、files/file_memory.py + evaluator、ledger/ledger.py + eval.py + verify.py + supplemental.py + sink.py。先用 issue fixture 產生 100/1000/10000，將 query oracle 欄位移出候選輸入；D run events.jsonl queries-sanitized.jsonl v2-N，eval 比對；verify.py 使用既有 v2-N index，supplemental.py 獨立暫存目錄。不提供模型 API。版本 SHA：
- D ledger e315a66a614b7be43512bd8a6ad039aea40095643725a69e62340be120e7ede7；verify 55dcb8e40dd4dc05620afed0d606978bdab8c3d3ef511de230a8dfce58e927cc；eval 6e0c500b0dfafff21d3d3aef02a59b94d09d4941ab78fda222573b8526052742。
- B be15ff2273c59865d6dfd3ea335d298eed625e4a4223e33a1c38d2765a9c4a2a；B evaluator 0c9694579513ea3ffb2b44aaa39160ba7ab1c3b1723813d00f2fbe4f19ca1114；A/C retrieve b7a3b55c31e59c3252d7dbc670f9e47622dff09b136e8ebecd03a76086d6a281；eval bc4026b5dc48915fb7fa6445f39fbe4ca7348ce7a793aaabd0fe37ed0beb09f1。
- Supplemental f0bc4f903a51a92f797535840094c9e88b6e8e3f52f4a4fbaf61c45aed8a7573，sink 5d15d89767b624fe66c027a271eb806805640703d663e05294f8270a00411ecb。

## 來源、版本（官方文件/授權，未執行）

所有倉庫以 12/28–29 查閱的 commit 固定，實際 LICENSE 核對如下；作者數字不是自己的實測。

- [Letta 8816d3a](https://github.com/letta-ai/letta/tree/8816d3a8516893bfdc0fa14bfb1235226012e295)，Apache 2.0，README 本機/self-hosted、持久狀態。未定位完整現行記憶刪除操作；舊 pyproject 路徑 404，非不存在。
- [Graphiti 226a2b6](https://github.com/getzep/graphiti/tree/226a2b6433ee7298da68b90695259d43e8473e6e)，Apache 2.0，README 37–82 事件與有效時間、關鍵詞/semantic/graph traversal 增量，81–82 呼叫端要 DB/LLM/embedder/ACL；102–118 OSS 與商業 Zep 分開。不能直接把商業表現套用。
- [LangMem fe6d15e](https://github.com/langchain-ai/langmem/tree/fe6d15e70d8bb0747683be4ac251f7841d8fafad)，MIT，README 13–16、37–64、82–86 hot path/背景整理；示例 InMemoryStore 重啟不保留，OpenAI embedding 需要自行替換。模型整理非授權。
- [Chroma de23e66](https://github.com/chroma-core/chroma/tree/de23e66316caa9edbc571427c9d9e617a8abf458)，Apache 2.0，README 41–49 內存/collection 更新刪除、embedding 自選。只評估索引候選，未驗證備份刪除和 provenance。
- [Hindsight f965175](https://github.com/hindsightai/hindsight/tree/f96517530ee95852d5a47dcee320c6f61d1c493a)，MIT；README 235–237 多模型 integration、271 MCP、288–305 banks/retain 抽取、其後 recall/reflect。可自架但依模型與 DB，需另驗證 ACL 和完全刪除。 [作者 12/28 leaderboard 文章](https://hindsight.ai/oss/blog/2026/12/28/deepseek-1214-glimmer-nemochonk-agent-memory) NemoChonk 89.5% 單獨，DeepSeek 88.2/89.4%（無/有 decision model）；Glimmer retain 97.6%、reflect 64.7%→94.1%，不同任務分母不可混比；沒有此次 fixture 及全部 context/純搜尋對照的獨立同規格實測。
- [Pi Freehand Memory 1c20dc9](https://github.com/shovon/pi-freehand-memory/tree/1c20dc9cf46e66cb82d0d0e6b6f20de312d07d77)，README 13–27、88、95–113，模型可編輯 live transcript JSON、last_good rollback、raw session log 在。不是跨 session provenance/刪除制度。作者三模型 17×3=51 task/harness 51/51、費用下降5.7%，另多輪 compaction 實驗；沒有共同 fixture 或單純檔案/全部 context 的同方法對照。LICENSE 路徑沒取到，不假定可採用；不安裝或複製程式。
- [MemoWagon 42f31f6](https://github.com/bruce601080102/MemoWagon/tree/42f31f631b36cb2639fc2f31cf7e1cce5b873266)，MIT，README 152 跨 CLI 查專案決策與來源，323 起作者多輪記憶實驗；還未核對實際儲存、刪除/權限，不能將行銷當結果。
- mem0/ReMe 版本查詢 403，未取得 LICENSE/程式碼，不繞過拒絕；不假定停更。H 的微調/權重與快取排除是按門檻推論，而非聲稱所有記憶模型技術均失敗。

## 對其他決策的接口與推翻條件

知識庫 v2 可共用 source/version/claim/evidence 概念，但專案/個人 memory 需要存取、時間、刪除生命周期，公開知識不與私有記憶混實體。安全模型提供不可由資料任意指定的信封、scope、工具 grant/獨立收據及隔離；memory 只讀證據，不是授權資料庫。harness 只需 neutral read/write/propose/query API，不能在運行中重新信任入庫文字。未決前不依 Pi 或其他特定 runtime。

MVP 驗收：先以 CLI/MCP 及現有 coding agent 測量同 fixture→真實語句 holdout→受控工作任務，分離檢索、答案、實際工具效果。至少證明可更正/忘記、source 與 scope、重建、兩個 adapter、完整列舉/分頁、獨立 sink 和明確上限。若一個現成 E 能在真隔離的共同 T1–9 及盲測超過 D、可匯出/刪除/可離線、維護成本更低，優先採 E 作可替換實作；若 D 維護過高或 SQLite 實際寫入/查詢不能達標，保留正本合同換存儲。若新模型 semantic 提升而污染或 API cost 上升，不以總分掩蓋安全門檻。使用者可先用現有共用知識庫，這一決定不阻塞其產品迭代。
