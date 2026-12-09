# How the CTP connections were made

Two connections were tested on this PC on 9 December 2026.

- SimNow demo: the front, authentication, login, and account query all succeeded.
- Ronghang live: the front and app authentication succeeded after the Python environment was fixed. Account login then returned `交易核心未初始化`.

Passwords are not written here. The SimNow password is in `ctpdemo.txt`. The Ronghang account, app id, and auth code are in `congfig.txt`.

## Environment

The interpreter that ran both tests is Python 3.12.10:

`D:\coding\ronghang_ctp_connection\.venv312\Scripts\python.exe`

The package is `openctp-ctp==6.7.2.8`. The login script is:

`D:\coding\mom_trading_server\scripts\test_ronghang_simnow_login.py`

The folder `.venv` in `D:\coding\ronghang_ctp_connection` is the environment from the March demo. It was created with Python 3.13.7 for a different Windows user (`C:\Users\13904\...`), and that interpreter is not installed on this PC, so `.venv` cannot be launched here. Its installed CTP files were still usable.

## Why the Ronghang front kept failing

The Python binding does not load a file named `thosttraderapi_se.dll`. The 3.12 extension imports this exact name:

`thosttraderapi_se-5906db0c1e76dd2e0484413dad8ebc61.dll`

That file lives in:

`D:\coding\ronghang_ctp_connection\.venv312\Lib\site-packages\openctp_ctp.libs\`

A fresh install of `openctp-ctp==6.7.2.8` puts the normal 3.4 MB CTP library there. The old `.venv` had replaced that same filename with Ronghang's 218 KB library (`thosttraderapi_se.dll` from the 6.7.2 replacement package, together with `RohonBaseV64.dll` and `WinDataCollect.dll`).

Loading Ronghang's DLL under the name `thosttraderapi_se.dll` does not change what the binding opens. Every earlier live attempt was still using the stock library, which is why `47.100.188.5:51001` closed the socket with `4097` before `OnFrontConnected`.

## Ronghang live front

The stock library was backed up, then the old environment's Ronghang files were copied into the 3.12 package:

- `thosttraderapi_se.dll` from `.venv\Lib\site-packages\openctp_ctp\` was copied over `openctp_ctp.libs\thosttraderapi_se-5906db0c1e76dd2e0484413dad8ebc61.dll`
- `RohonBaseV64.dll`, `WinDataCollect.dll`, `msvcr100.dll`, `msvcp100.dll`, and `mfc100.dll` were copied into that same `openctp_ctp.libs` folder

The stock file was saved beside it as `thosttraderapi_se-5906db0c1e76dd2e0484413dad8ebc61.stock.dll`.

The script was then run with `--skip-dll-staging`, so it used only the files inside the package. Credentials were passed through `CTP_PASSWORD`, `CTP_APP_ID`, and `CTP_AUTH_CODE`. The command was:

```text
.venv312\Scripts\python.exe -u scripts\test_ronghang_simnow_login.py ^
  --front tcp://47.100.188.5:51001 ^
  --broker RohonReal ^
  --user rx222 ^
  --query-account ^
  --skip-dll-staging ^
  --timeout 25
```

Result at 19:08:

- `OnFrontConnected`
- `ReqAuthenticate` for the app id in `congfig.txt` returned `ErrorID=0` (`正确`)
- `ReqUserLogin` for `rx222` returned `ErrorID=-1`, `交易核心未初始化`

The session and the app authentication are working. Ronghang rejected the account login because its trading core is not initialized. The balance was not returned.

## SimNow demo

This login used the stock CTP library, before the Ronghang file was copied over it. SimNow is a normal CTP front and does not use the Ronghang replacement.

At 18:45 the daytime fronts were closed. `182.254.243.31:30001` refused the TCP connection. The 7×24 front was open:

`tcp://182.254.243.31:40001`

Broker `9999`, investor `257515`, app id `simnow_client_test`, auth code `0000000000000000`. The password came from `ctpdemo.txt`. The command was:

```text
.venv312\Scripts\python.exe -u scripts\test_ronghang_simnow_login.py ^
  -p simnow1 ^
  --front tcp://182.254.243.31:40001 ^
  --user 257515 ^
  --broker 9999 ^
  --query-account ^
  --skip-dll-staging ^
  --timeout 20
```

Result:

- `OnFrontConnected`
- authentication `ErrorID=0`
- login `ErrorID=0` at 18:58:52
- trading day `20261208` (the 7×24 environment reports the previous trading day)
- balance `19938278.00`
- available `19938278.00`
- margin, position profit, close profit, and commission all `0`

After the Ronghang DLL replacement above, this same `.venv312` no longer contains the stock library under the name the binding loads. To use SimNow again, restore `thosttraderapi_se-5906db0c1e76dd2e0484413dad8ebc61.stock.dll` over the hashed filename, or use a separate virtual environment that still has the stock library.
