# Direct futures-company CTP, compared with the current Ronghang path

This note reads the local pack in `期货公司接入案例/` and compares it with the way this project trades today. That folder stays on this machine. It is listed in `.gitignore` because it holds chat screenshots, a stamped customer form, live account details, and certification reports. Do not push it to GitHub.

Passwords, auth codes, and phone numbers from the pack are left out here.

## What the example pack is

The pack is one completed onboarding of a self-developed program to **国泰君安期货** (Guotai Junan Futures). The software in the reports is **Eigen CTA Futures v0.0.1**, developed by 上海衡颐资产管理有限公司. The live capital account after approval is `39617768`. The certification test account is `0085120036`.

It is an **external-system access** case: the customer's own program logs in to the futures company's **CTP主席** counter with its own AppID.

The folder contains five files:

| File | What it is |
| --- | --- |
| `1.png`, `2.png` | WeChat record of the broker handing over CTP addresses, explaining that a self-built system needs its own AppID, listing the stamped materials, and finally issuing the AppID after approval. |
| `39617768-附件1：客户信息申报表（新增APPID）.docx` | Customer information form for futures-market external access / programmatic trading. This filing is a **change**: add a new AppID on an account that already had Ronghang reported. |
| `测试报告-20260812-GTJA_CERT_REPORT.docx` | Guotai Junan programmatic external-system function test report, dated 2026-08-12. |
| `补测-国君期货补充测试报告_20261105.docx` | Supplementary test on 2026-11-05: antivirus scan, and look-through collection of terminal / hardware information. |

### What the broker chat shows

The futures company first sent ordinary CTP connection facts:

- Telecom and Unicom trade fronts
- Trade port `61205`, market-data port `61213`
- `brokerId` `7090`

They then said the auth code they could give immediately was only the one for the **Ronghang** system (`Rohon_RHPlatform_1.6`). A self-built system has to apply through external-system access. One AppID pairs with one auth code, and that pair works only after it is bound to the capital account.

The customer then applied for a new AppID, `eigen_ctafutures_0.0.1`. The broker asked for:

1. Customer information form, company stamp
2. Test report: stamp on page 1, tester signature on page 2
3. Supplementary test report: stamp on page 1, tester signature on page 2
4. Cross-page stamp on multi-page documents

After those materials were accepted, the broker replied that account `39617768` was ready, the AppID was bound, and the matching auth code had been issued. The chat also says the account was bound on the Ronghang side. The declaration form still describes the new software as a **direct** CTP connection. Treat the live login facts (fronts, BrokerID, AppID, AuthCode, capital account) as whatever the futures company issues after approval.

### What the declaration form shows

The same capital account already had Ronghang reported as software 1:

- Business type: programmatic filing
- Developer: 上海融航信息技术股份有限公司
- Look-through type: **relay, many-to-many**
- RelayAppID `Rohon_RHPlatform_1.6`, AppID `Rohon_RHTrade_5.20`
- Software: 融航期货交易平台 V4.0
- Operation: entrusted to the futures company

The new application adds software 2:

- Business type: **external programmatic access**
- Developer: 上海衡颐资产管理有限公司, self-developed
- Look-through type: **direct**, AppID `eigen_ctafutures_0.0.1`
- Software: Eigen CTA Futures v0.0.1
- Operation: investor self-operated, deployed on the customer's own machines
- Target counter: **CTP主席**
- Declared functions include auto open/close, take-profit/stop-loss, batch orders, and spread trading
- Declared instruction mode on the form: manual order
- Declared limits: 10 orders+cancels per second, 3000 per day
- Product type on the form: special-unit customer, raised funds, 9 sub-accounts

The form is the regulatory filing. The test reports are the proof that the software can actually sit on the futures company's CTP.

### What the certification tests require

The 2026-08-12 report is a function test of the customer's own program against CTP. Required items that passed:

- Connectivity: authenticate and log in
- Basic trading: open, close, cancel
- Connection monitoring: connected, disconnected, reconnected
- Order and cancel counts
- Threshold setting and alert when a count reaches the threshold
- Order checks: bad instrument, bad tick size, size above the per-order maximum
- Display of counter errors: insufficient funds, nothing to close, market state
- Pause trading
- Logs: trades, runtime, monitoring, errors

Optional items they left untested: duplicate-order monitoring, and batch cancel of working orders.

The 2026-11-05 supplementary report adds two access conditions:

- The trading terminal can be scanned by mainstream antivirus software
- The program can collect and report terminal and hardware information (look-through / 看穿式采集)

The example ran on a Mac mini with OpenCTP. This project runs on Windows with `openctp-ctp`. The test items stay the same; the collection library and the evidence screenshots would be the Windows ones.

## How this project connects today

Today the live path is **Ronghang**, documented in `融航CTP接入流程说明.docx` and `how-we-connected.md`.

The program still calls CTP functions: connect, `ReqAuthenticate`, `ReqUserLogin`, confirm settlement, query, send orders. The counter behind those calls is Ronghang, not the futures company's CTP主席.

Current live facts, from the local config files:

- Operator accounts such as `rx222` and `rx000`, issued by Ronghang
- BrokerID `RohonReal`
- Trade front `tcp://47.100.188.5:51001`
- Ronghang market-data fronts
- AppID / AuthCode issued per Ronghang operator account, for example `client_AntiG_1.1.8` on `rx222`
- Python package `openctp-ctp==6.7.2.8`
- Official CTP **trader** library replaced by Ronghang's 64-bit 6.7.2 files: `thosttraderapi_se.dll`, `RohonBaseV64.dll`, `WinDataCollect.dll`
- Official CTP **market-data** library left unchanged

Ronghang is the relay. In the example form, that is the many-to-many relay AppID. The futures company already accepted Ronghang as the reported software, so this project did not file its own AppID or sit a Guotai Junan certification test.

Follow / copy trading on this server also reads Ronghang client logs and, for some desks, drives `RohonServerRiskControl.exe`. That tooling belongs to the Ronghang client, not to a futures-company CTP front.

## Difference between the two paths

| Item | Current Ronghang path | Direct futures-company path in the example |
| --- | --- | --- |
| Who issues the login | Ronghang | The futures company, after external-access approval |
| Account used at login | Ronghang operator account (`rx222`) | Futures-company capital account (`39617768` in the example) |
| BrokerID | `RohonReal` | Futures-company BrokerID (`7090` in the example) |
| Trade / market fronts | Ronghang fronts | Futures-company CTP fronts (trade `61205`, market `61213` in the example) |
| AppID | Ronghang-issued, bound to the operator account | Customer's own AppID, bound to the capital account |
| Look-through type | Relay through Ronghang | Direct |
| Trader DLL | Ronghang replacement library, about 218 KB, plus `RohonBaseV64.dll` and `WinDataCollect.dll` | Official CTP trader library |
| Market-data DLL | Official CTP | Official CTP |
| Certification of our own software | Handled by Ronghang's existing filing | Customer files the form, runs the broker test, stamps the reports |
| Risk / client tools | Ronghang client, Ronghang risk control | The customer's own program, plus whatever the futures company requires |
| Bank / capital-account extras | Ronghang operator accounts cannot do bank-futures transfer | Direct CTP still follows the futures company's account rules; confirm with the broker before relying on extras |

The Python call sequence can stay the same: `RegisterFront` → authenticate with AppID and AuthCode → login → settlement confirm → query and trade. The values, the trader DLL, and the approval process change.

A Ronghang-replaced environment cannot log in to a standard CTP front. Direct connection needs a separate environment that still has the official trader library, or a restore of the `.stock.dll` backup described in `how-we-connected.md`.

## What to prepare if we connect this way later

### 1. Broker and account

- Confirm which futures company and which capital account will be used.
- Confirm the account may use **external programmatic access** to **CTP主席**.
- Ask whether existing Ronghang reporting on that account stays in place, as in the example form.
- Ask for the test account, production fronts, BrokerID, and whether the trading machine's public IP must be filed.
- Ask whether sub-accounts are in scope. The example account has 9.

### 2. Software identity for the filing

Decide and freeze these before filling the form:

- Software name and version
- AppID string, in the broker's format
- Developer name
- Direct vs relay
- Deployment location
- Declared functions, order mode, strategy type
- Max orders+cancels per second, and per day
- Exchanges and products

The example used Eigen CTA Futures v0.0.1 and AppID `eigen_ctafutures_0.0.1`. This project would file its own name, version, and AppID.

### 3. Stamped paperwork

Prepare the same three documents the broker asked for, with the same stamp and signature rules:

1. Customer information form, company stamp
2. Function test report, stamp on page 1, tester signature on page 2
3. Supplementary test report, stamp on page 1, tester signature on page 2
4. Cross-page stamp on multi-page files

Keep scans locally. Do not put the stamped pack in the git repo.

### 4. Software capabilities the test report checks

Before booking the broker test, the program needs evidence for:

- CTP authenticate and login on the broker test front
- Open, close, and cancel
- Visible connected / disconnected / reconnected state
- Order-count and cancel-count
- Configurable thresholds and an alert when a count is reached
- Local reject of a bad instrument, a bad tick, and an oversized order
- Readable display of counter errors
- A pause that stops new orders
- Logs for trades, runtime, monitoring, and errors
- Look-through collection of terminal and hardware information on the actual trading machine
- Antivirus scan of that machine

This repo already logs in, queries, opens, closes, and cancels through CTP, and the desk can pause copying. The certification list is wider: counters, thresholds, reconnect display, local order checks, and look-through collection need to be shown as a testable system, with screenshots the broker will accept.

Optional, unless the broker later requires them: duplicate-order monitoring, batch cancel.

### 5. Runtime environment on this stack

- Windows 64-bit, Python 3.12 64-bit, matching the current server
- A CTP API version the futures company currently accepts. This project is on 6.7.2 today; confirm the broker's required production version before installing
- Official trader library in that environment. Do not load the Ronghang replacement DLL against a CTP主席 front
- Official look-through collector for Windows (`WinDataCollect` / `CTP_GetSystemInfo` from the CTP package the broker names)
- A writable CTP flow directory
- Network access to the futures-company trade and market fronts
- Config file with capital account, password, BrokerID, AppID, AuthCode, trade front, market fronts. Keep that file gitignored, same as `congfig_rx222.txt`

### 6. After approval

- Write the issued AppID and AuthCode into a local config, bound to the live capital account
- Point the trader at the futures-company fronts and BrokerID
- Log in first on the test account, then on the live account
- Confirm settlement, query balance, then a small live order if the broker allows it
- Keep Ronghang and direct-CTP environments apart so the DLL replacement cannot leak into the other path

## Source folder

`期货公司接入案例/` is ignored by git. The comparison above is the shareable note. The original chat images, declaration form, and test reports stay only on this machine.
