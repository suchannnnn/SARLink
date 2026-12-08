# SARLink: Distributed Real-Time Responder Tracking

Working implementation of the SARLink v3 concept (public edge plus private core), built as
the joint project for **Distributed Systems (Special Topics)** and **IT71 System Integration and Architecture**.

```
 PUBLIC EDGE  (internet, HTTPS/WSS via ngrok, auth required)
   dashboards (any device)        2 Android phones (phone.html, GPS)
              \                       /
               ngrok  ->  FastAPI PUBLIC app  127.0.0.1:8000   <- the ONLY tunneled port
 ============================================================================
 PRIVATE CORE (host LAN + Tailscale only, never tunneled)
   8 bots (2+ laptops) --MQTT over Tailscale--> Mosquitto :1883 --> ingest adapter
                                                 |                       |
                    FastAPI ADMIN app  100.x.y.z:8001         tracking service -> MySQL 127.0.0.1:3306
```

## One-click setup (start here)

Extract the zip, open the `sarlink` folder, and double-click the setup file for your computer:

| Windows 10/11 | macOS | Linux |
|---|---|---|
| `SARLink-Setup.exe` (or `SARLink-Setup.bat`) | `SARLink-Setup.command` | `sarlink-setup.sh` |

Choose **Host**, **Bot laptop** or **Dev / smoke test**. After that, use `SARLink-Start` / `SARLink-Stop` every day.
Instructions for teammates: **[INSTALL-QUICKSTART.md](INSTALL-QUICKSTART.md)**. For maintainers: [installer/build.md](installer/build.md).
The manual steps in `docs/02-INSTALLATION.md` remain the reference for what the installer automates.

## What is in this repository

| Folder | What it is | Report section |
|---|---|---|
| `backend/app/` | FastAPI service layer with **two entry points**: `public.py` (tunneled) and `admin.py` (Tailscale only) | 3.1, 3.3, 5.3 |
| `backend/app/services/` | Tracking state, ingest adapter, heartbeat monitor, WebSocket hub, history, audit | 4.2, 5.2, 5.6 |
| `backend/tests/` | 21 automated tests: duplicates, ordering, dead-letter, RBAC, failure and recovery, public/admin isolation | 6.5 |
| `frontend/` | The 7 dashboard screens + `phone.html` (the real GPS node client) | Wireframes 1-7, 3.4 |
| `nodes/` | The simulated responder nodes (`bot.py`) and the launcher/controller (`run_bots.py`) | 3.4 |
| `deploy/` | Docker Compose (MySQL + Mosquitto), broker config + ACL, Tailscale policy | Appendix A |
| `scripts/` | Evidence generators: `scenario_tests.py`, `load_test.py`, `exposure_test.py`, plus `phone_sim.py` (a phone without a phone) | 6.5 |
| `docs/` | **Read these**: architecture, installation, testing, presentation | - |

## Documentation (read in this order)

1. **[docs/01-ARCHITECTURE.md](docs/01-ARCHITECTURE.md)**: every module explained in one or two sentences, and how one message travels through the system
2. **[docs/02-INSTALLATION.md](docs/02-INSTALLATION.md)**: step by step, from an empty laptop to the full 10-node deployment with Tailscale and ngrok
3. **[docs/03-TESTING.md](docs/03-TESTING.md)**: automated tests, live scenario tests, exposure tests, and the manual test plan with the evidence to capture
4. **[docs/04-PRESENTATION.md](docs/04-PRESENTATION.md)**: demo-day checklist, a minute-by-minute demo script, talking points, and likely panel questions
5. **[docs/05-API-REFERENCE.md](docs/05-API-REFERENCE.md)**: endpoints, event contract, MQTT topics, error format (SIA artifacts)

## 5-minute local smoke test (one laptop, no Docker, no MySQL)

```bash
cd backend
python -m venv .venv && source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q                                       # 21 passed
```
Then follow **docs/02-INSTALLATION.md** for the real deployment.

## Default demo accounts (created by `python -m app.seed`)

| User | Password | Role |
|---|---|---|
| `admin` | `Admin#2026` | Admin |
| `operator` | `Operator#2026` | Operator |

Change them with `python -m app.seed --admin-password ... --operator-password ...` before you expose anything.
