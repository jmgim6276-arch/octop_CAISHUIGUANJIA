KXCZ 财税管家 portable package
============================

Extract this zip anywhere. It includes a portable CPython runtime and 财税管家
dependencies. No system Python install is required.

Start
-----
  macOS / Linux:  ./start.sh
  Windows:        start.bat

Listen address and port come from .kxcz/config.json (default
http://127.0.0.1:8088). Data dir = ./.kxcz (OCTOP_HOME).

  ./start.sh --home /path/to/data
  ./start.sh --host 0.0.0.0 --port 8088

--host and --port are saved back to config.json. Omit them to keep the file.

Standard packages open 财税管家 setup (administrator and model).

Company customer edition (contains company-content/)
--------------------------------------------------
  Sign in with your company-issued software account. An internet connection
  is required. The first login prepares the included skills and experts and
  may take several minutes; keep the application open until it finishes.
  Later logins keep existing experts and personal instructions.

  Configure your own model provider after login. No company model API key
  or operator account is included. Updates are available under 技能包 → 公司内容更新.
  A company package requires its own fresh data directory. Do not point it
  at an existing local-edition installation.

Layout
------
  runtime/     portable CPython
  packages/    财税管家 + locked dependencies (site-packages)
  launch.py    entry bootstrap (loads packages/ + Windows pywin32 DLLs)
  start.sh / start.bat
  README.txt
  VERSION.txt
  company-content/  signed company skills, expert templates and public trust
  company-node/     locked company skill modules (company edition only)
  node/             Node runtime and license (company edition only)

Notes
-----
  Do not set PYTHONPATH=packages. Always start via start.sh / start.bat /
  launch.py so .pth files (pywin32) are processed.

  macOS: if Gatekeeper quarantines the unzipped folder:

    xattr -dr com.apple.quarantine .

Windows: if import pywintypes fails, rebuild from a current
  green package (launch.py + pywin32 DLL copy). Do not set PYTHONPATH manually.
