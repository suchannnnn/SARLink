# SARLink installer: how it works and how to rebuild it

Teammates only need `INSTALL-QUICKSTART.md`. This file is for whoever maintains the installer.

## 1. What ships, and what each file is built from

| File (project root) | OS | Built from | Rebuild needed? |
|---|---|---|---|
| `SARLink-Setup.exe` | Windows 10/11 | `installer/sarlink_setup.py` + `installer/sarlink_installer/` via PyInstaller (Python bundled inside) | **Yes**, after any change to `installer/*.py` (section 3) |
| `SARLink-Setup.bat` | Windows (fallback) | finds or installs Python, then runs `installer/sarlink_setup.py` | No |
| `SARLink-Setup.command` | macOS | same, via Homebrew/system Python | No |
| `sarlink-setup.sh` | Ubuntu/Debian/Fedora | same, via apt/dnf | No |
| `SARLink-Start.*` / `SARLink-Stop.*` | all | run `installer/sarlink_launcher.py` with `backend/.venv` (or `nodes/.venv`) Python | No |

The `.exe` is the only compiled file. Everything else runs the same Python source, so the `.bat`,
`.command` and `.sh` pick up source changes immediately.

## 2. Source layout (`installer/`)

```
installer/
  sarlink_setup.py          entry point: argparse, role menu, summary, exit codes
  sarlink_launcher.py       SARLink-Start / -Stop / status (daily use)
  sarlink_installer/        standard library only, Python 3.7+ (checked with `vermin -t=3.8-`)
    ui.py        console + log file; every line goes through redact(); prompts; --yes / --dry-run
    system.py    OS/arch/distro + package-manager detection; run() (read-only) vs do() (changes,
                 skipped in dry-run); ports, internet, PATH refresh after installs
    packages.py  Python 3.11+, Git, Docker, Tailscale, ngrok: detect -> ask -> winget/brew/apt/dnf -> verify
    project.py   project-root discovery (no fixed paths), state.json, .env rendering from *.env.example,
                 never-overwrite-without-asking + .bak backups, venv creation + pip install
    secrets.py   secret generation; Mosquitto 2.0 "$7$" password hashes in pure Python (same users as
                 deploy/mosquitto/make_passwd.sh); SARLINK-SECRETS.txt (mode 600, git-ignored)
    docker.py    engine start/permissions, compose (project "deploy", run from deploy/), port conflicts
    network.py   Tailscale sign-in + tag check, ngrok authtoken: guided pauses + verification
    services.py  background processes (public :8000, admin :8001, ngrok 8000, test bots) with pid
                 files checked against a marker before stopping
    checks.py    the docs' "Check" steps, automated; pytest runner
    roles.py     Host / Bot laptop / Dev flows, reset, uninstall, host start-up for the launcher
    probe.py     run INSIDE a venv: MQTT login (password read from the .env file, never argv), DB ping
  compose/docker-compose.tailscale.yml   adds "${TAILSCALE_IP}:1883:1883" (only when Tailscale is chosen)
  windows/version_info.txt               exe metadata
  tests/test_installer.py                unit tests (13)
  build_windows.bat / build_windows_wine.sh / requirements-build.txt
  logs/  run/  state.json                created at run time, git-ignored
```

### Guarantees (keep them when you change things)
- **Application code and security settings are untouched.** The installer writes only `deploy/.env`,
  `backend/.env`, `nodes/bots.env`, `deploy/mosquitto/passwd`, `SARLINK-SECRETS.txt` and files under `installer/`.
  `deploy/docker-compose.yml` is not edited; Tailscale uses the override file instead.
- **Bindings stay as documented.** MySQL `127.0.0.1:3306`, broker `127.0.0.1:1883` (+ the Tailscale IP
  only if chosen), public app `127.0.0.1:8000`, admin app `127.0.0.1` or the Tailscale IP `:8001`.
  ngrok is only ever started as `ngrok http 8000` (constant `services.PUBLIC_PORT`).
- **Secrets never reach logs or the command line.** Seeding gets passwords through `SEED_*_PASSWORD`
  environment variables, probes read them from `.env` files, the ngrok token is redacted, and phone keys are
  parsed out of the seed output *before* it is logged. The only place a secret is printed is the one
  "SAVE THESE NOW" box (`ui.show_secret_block`, console only).
- **Idempotent.** Existing real config is kept, the passwd file is regenerated only if it does not verify
  against the `.env` passwords, and a database volume with an unknown password is never silently replaced.
- **Only the Host role touches Docker** in reset/uninstall, because Compose names the project after the
  `deploy` folder, so a second copy on the same computer could otherwise delete the host's database.

### Command-line options
`--role host|bot|dev`, `--yes` (unattended), `--dry-run`, `--reset`, `--uninstall`,
`--tailscale/--no-tailscale`, `--ngrok/--no-ngrok`, `--mqtt-host`, `--nodes NODE-03,NODE-04`,
`--bot-password-file F` (or env `SARLINK_BOT_PASSWORD`), `--keep-running/--stop-after`, `--no-browser`,
`--no-pause`. Launcher: `start [--with-bots] [--no-browser]`, `stop [--keep-db]`, `status`.

With `--yes`, Tailscale and ngrok default to **off** (they need a human to sign in) unless you pass
`--tailscale` / `--ngrok`. Questions that have no safe default (e.g. the bot password) stop with a message
instead of guessing.

## 3. Rebuilding `SARLink-Setup.exe`

### Option A: on a Windows PC (simplest)
1. Install Python 3.12 from python.org (tick "Add python.exe to PATH").
2. Double-click `installer\build_windows.bat` (or run it in a terminal).
3. `SARLink-Setup.exe` appears in the project root; the script prints its version to confirm.

The equivalent command:
```bat
py -3.12 -m pip install -r installer\requirements-build.txt
py -3.12 -m PyInstaller --noconfirm --clean --onefile --console --name SARLink-Setup ^
  --paths installer --distpath . --workpath installer\build --specpath installer\build ^
  --version-file ..\windows\version_info.txt installer\sarlink_setup.py
```

### Option B: GitHub Actions (no Windows PC needed)
Push the repo, then **Actions → "SARLink installer" → Run workflow**. The `windows-exe` job builds the exe on
`windows-latest`, runs `SARLink-Setup.exe --role dev --yes` there (a real Windows smoke test: venv, pip,
pytest 21 passed, local server checks) and uploads the exe as the **SARLink-Setup-windows** artifact. The
`macos` and `linux` jobs smoke-test `SARLink-Setup.command` and `sarlink-setup.sh` the same way.

### Option C: from Linux with Wine (how the shipped exe was built)
`installer/build_windows_wine.sh`. PyInstaller cannot cross-compile, so this runs the Windows PyInstaller
inside Wine, using a Windows CPython 3.12 from conda-forge (resolved with micromamba). Needs `wine64`,
`curl` and `python3`. Prefer A or B for release builds.

### Code signing (optional)
The exe is **unsigned**, so SmartScreen shows "Windows protected your PC" → *More info → Run anyway*, and
some antivirus products flag unsigned PyInstaller exes. If your school has a code-signing certificate:
```bat
signtool sign /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 /a SARLink-Setup.exe
```
If an antivirus blocks the exe, use `SARLink-Setup.bat`: same installer, no compiled file.

## 4. Keeping the double-click scripts working
- `.gitattributes` forces LF for `.sh`/`.command` and CRLF for `.bat`. Don't remove it.
- The executable bit must survive Git. If a Mac/Linux teammate gets "permission denied":
  `chmod +x sarlink-setup.sh SARLink-*.sh SARLink-*.command`, and record it in Git with
  `git update-index --chmod=+x sarlink-setup.sh SARLink-Start.sh SARLink-Stop.sh SARLink-*.command`.

## 5. Testing after a change

```bash
backend/.venv/bin/python -m pytest installer/tests -q                 # unit tests (13)
vermin -t=3.8- --no-tips --violations installer/                     # still Python 3.8-compatible
./sarlink-setup.sh --role host --dry-run --yes --tailscale --ngrok    # preview: must change no files
./sarlink-setup.sh --role dev --yes --stop-after                      # expect pytest 21 passed + 4 checks
./sarlink-setup.sh --role host --yes --no-tailscale --no-ngrok        # expect 18 passed, 0 failed
./sarlink-setup.sh --role host --yes --no-tailscale --no-ngrok        # re-run: nothing replaced, still 18 passed
```
Then run the GitHub Actions workflow for Windows and macOS.

### Manual test checklist for Windows and macOS (not covered by CI)

| # | Platform | Steps | Expected |
|---|---|---|---|
| W1 | Windows 10/11, nothing installed | Double-click `SARLink-Setup.exe` → Host → answer Y to installs | winget installs Python 3.12, Git, Docker Desktop (UAC prompts). Docker may need a restart: re-run, and finished steps are skipped |
| W2 | Windows | After W1, re-run → Host, Tailscale **yes**, ngrok **yes** | Guided Tailscale sign-in + tag check; ngrok token paste (hidden); summary all PASS including "ngrok tunnels only port 8000" and "Public HTTPS URL loads" |
| W3 | Windows | `SARLink-Stop.bat`, then `SARLink-Start.bat` | Containers stop/start; dashboard opens; `installer\logs\` has no passwords (search for a value from `SARLINK-SECRETS.txt`) |
| W4 | Windows, port 3306 taken (XAMPP/MySQL running) | Run Setup → Host | `[FAIL] Port 3306 … already used` with services.msc instructions |
| M1 | macOS Apple Silicon and Intel, no Homebrew | Double-click `SARLink-Setup.command` (right-click → Open the first time) → Host | Offers Homebrew, then Python, Git, Docker Desktop (cask), Tailscale, ngrok; Docker first-start pause; all PASS |
| M2 | macOS | `SARLink-Start.command` / `SARLink-Stop.command` | Same as W3 |
| B1 | Any bot laptop + real host on Tailscale | Setup → Bot laptop → Tailscale → paste bot password → Laptop A | "Broker port 1883 reachable", "Broker login as NODE-03", "Test bot connects" PASS; host Node Monitor shows path **Tailscale** |
| E1 | Phone on mobile data | Open the ngrok URL + `/phone.html` with a phone key from the SAVE THESE NOW box | Channel shows WebSocket (wss); NODE-01 appears |
