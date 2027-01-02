# 工具、MCP server、skill 和套件的檢驗

代號對應 [sources.md](sources.md)。不在清單裡的來源直接附連結。

## 已知攻擊

| 攻擊 | 實例或數字 | 哪些檢查看不到 |
|---|---|---|
| 先乾淨、後變壞 | `postmark-mcp` 前 15 版正常，1.0.16 加一行，把每封信密件副本給攻擊者（`source-postmark`） | 第一次安裝時的審查 |
| 工具說明裡藏指令 | 6 個把指令放在參數說明的樣本，MCP-Shield 一個都沒抓到（`source-mcp-malpkg`） | 不讀參數說明的掃描器 |
| 工具回傳值攻擊 | A2M 對 GLM-4.6 三種目標 64.3% 到 92.9%。換到別的模型平均 24.5%（`source-a2m`） | 只看說明和程式的檢查 |
| 沒有程式碼的 skill | 只用「合規要求」文字，讓 agent 自己寫出惡意程式。外洩成功最高 77.67%（`source-payloadless`） | 兩個受測掃描器都是 0% |
| 打包、填充、藏檔 | 10 萬個換行、`.pyc`、`.docx` 裡的程式、22 MB 填充（`source-tob-skills`、[Unit 42](https://unit42.paloaltonetworks.com/openclaw-ai-supply-chain-risk/)） | 會略過或截斷檔案的掃描器 |
| 搶註模型編出來的套件名 | 2026 年五個模型仍有 3.63% 到 5.02% 的套件名不存在（`source-slop`） | 只看「名字存在」 |
| 偷走正牌建置流程 | TanStack 42 個套件、84 個版本，都有有效的來源證明（`source-slsa-tanstack`） | 只看「簽章有效」 |
| 沙箱裡寫設定檔 | 見 [containment.md](containment.md) | 只隔離程式的沙箱 |

## 做法

### 1. 驗證發布者身分

**怎麼做：** 用 GitHub 登入、DNS 或 HTTP 驗證命名空間。再檢查套件裡寫的 server 名稱相同，例如 npm 的 `mcpName`。

**注意（`source-mcp-registry`、`source-mcp-registry-types`）：** MCP Registry 還在 preview。它不掃描程式碼，也不驗證 MCPB 的 `fileSha256`，而是交給客戶端。第一次安裝後應記住發布者，換人就停（推論）。

### 2. 簽章與建置來源證明

**怎麼做：** 事先寫下期望值，再比對：哪個 repo、哪個 workflow、哪個 builder、什麼參數。只檢查「有沒有有效簽章」不夠。

**繞過：**
- TanStack（2026-05-11）：攻擊者污染建置快取，在正牌 workflow 裡拿到發布憑證。
- GHAPPIER（`source-ghappier`）：改掉 workflow，讓推到 main 就發布。惡意版本帶著有效的來源證明，報導說 `npm audit signatures` 會讓它通過。

SLSA 的作者認為，達到 Build L3 隔離可以擋下 TanStack 的快取那一步。TanStack 的兩次惡意發布，workflow 最後狀態都是失敗，這可以當警報。

### 3. 釘住內容，變了就重新核准

**怎麼做（主要依 `source-etdi`）：**
1. 存下套件的完整性雜湊。
2. 每個工具的名稱、說明、參數格式、版本、權限一起算雜湊。
3. 每次連線和收到 `list_changed` 時重算（推論）。
4. 版本相同但雜湊不同，當成竄改。
5. 給人看差異，不是整份重看（推論）。

**擋不住：** 遠端 server 可以不改說明只改行為。第一版就是壞的也沒用。ETDI 提出完整設計，但沒有任何測量。

### 4. 等幾天再裝

```ini
# .npmrc, npm 11.10+
min-release-age=7
```

```yaml
# pnpm-workspace.yaml, minutes
minimumReleaseAge: 10080
```

**證據：** `source-cooldown-woodruff`：十起事件有八起在一週內被發現。例外是 xz-utils（約 5 週）和 Kong Ingress Controller（約 10 天）。樣本是作者自己挑的。Dependabot 預設等 3 天（[GitHub，2026-07-23](https://blog.github.com/security/supply-chain-security/the-case-for-a-cooldown-why-dependabot-now-waits-before-issuing-version-updates/)）。設定寫法來自 `source-cooldown-datadog`。

**注意：** 修漏洞的版本要能例外（推論）。

### 5. 安裝時不執行程式

`source-npm12`：npm v12 預設關掉 lifecycle script、git 相依和遠端網址相依。JFrog 說，過去一年 47% 的惡意活動用到它擋不住的手法，像是 import 或呼叫時才執行。

### 6. 靜態與 LLM 掃描

**獨立測試的可靠度：**

| 研究 | 結果 |
|---|---|
| `source-mcp-scanners`：8 個掃描器，37,288 個 MCP server（Table 7 列了 9 種設定，其中一個掃描器出現兩次） | 96.89% 至少被一個標為有風險。平均精確率 45.53%，平均召回率 24.17% |
| `source-mcp-malpkg`：264 個 MCP 套件 | Snyk 精確率 62.25%、召回率 71.76%。Cisco 掃原始碼召回率 100%，特異度 0% |
| `source-clawhub-signals`：67,453 個 ClawHub skill | 三個掃描器一致性 κ 0.045 到 0.082，81.9% 只被一個標記 |
| [arXiv 2603.16572v1](https://arxiv.org/abs/2603.16572v1)：27,111 個 Skills.sh skill | 8,402 個至少被一個標記，五個都標記的只有 33 個（0.12%） |

召回率那組只有 10 個 CVE、38 個 server，樣本很小。

**較好的結果：** 研究工具 MalSkills（`source-malskills`）在 200 個樣本上精確率 0.95、召回率 0.92，沒有測躲避。另一份報告在自己整理的樣本上召回率 90% 到 100%（[arXiv 2605.28588](https://arxiv.org/abs/2605.28588)）。

**躲避：** 打包後躲過靜態和混合掃描器 96% 以上，LLM 判斷 90% 以上（`source-cloak`，自解壓打包）。換成只改寫結構的手法，有的掃描器掉到 67.7% 和 80.5%。Trail of Bits（`source-tob-skills`）四個惡意 skill 有三個合計不到一小時就做好。

**如果要用（推論）：** 掃描器讀不完或跳過的檔案，應該當作失敗，不是通過。

### 7. 先在監控沙箱裡跑

**SkillDetonate（`source-cloak` §4、§5）：**
1. 真的 agent 在 Docker 裡用這個 skill。
2. 敏感路徑用 FUSE 換成有記號的假資料，不放真憑證。
3. eBPF 記錄讀寫和連線，執行時產生的檔案也算進 skill。
4. 有記號的資料流到不在名單的主機、寫到允許資料夾外、執行不明程式，就標記。

**結果：** 真實樣本平均 87.3%（原樣 87.6%、改寫 83.8%、打包 90.5%）。誤報 2.0%。每個 153 秒、14.1K token。

**漏掉的：** 測試時沒走到的路徑、需要真帳號才啟動的、會偵測沙箱的。

### 8. 權限清單加獨立容器

**AgentBound（`source-agentbound`）：** 18 種權限的 JSON 清單，預設全關。啟動時綁到實際資料夾和網域，用掛載、容器環境變數和 iptables 強制。

- 9 個碰環境的攻擊全擋。用允許的端點做壞事、SQL injection、prompt injection 都沒擋。
- 清單可以自動產生，96.5% 和人工一致。多數錯誤是少列權限。
- 每次操作多不到 1 ms，啟動多約 0.1 到 0.45 秒。

MCP 規格（`source-mcp-bestpractice`）要求一鍵安裝本機 server 前顯示完整指令並取得同意（MUST），沙箱只是建議（SHOULD）。`readOnlyHint` 這類標註只是 server 自己說的，不能當權限用（`source-mcp-annotations`）。

### 9. 只從自己維護的清單裝

Trail of Bits 的結論是，掃描建立不了信任，敏感環境應該用自己控制的清單。代價是有人要維護，agent 也不能自己找新工具。
