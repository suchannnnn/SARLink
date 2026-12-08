# SARLink — Distributed Real-Time Responder Tracking

**SARLink** is a working implementation of the SARLink v3 concept: a **public edge** for authorized dashboards and GPS-enabled phones, connected to a **private core** for responder bots, messaging, tracking, and administration.

This project was developed jointly for **Distributed Systems (Special Topics)** and **IT71 System Integration and Architecture**.

## System Architecture

```text
PUBLIC EDGE — Internet access over HTTPS/WSS through ngrok (authentication required)

  Dashboards (any device)                  2 Android phones (phone.html + GPS)
             \                                      /
              \                                    /
               +---------- HTTPS/WSS -------------+
                               |
                             ngrok
                               |
                     FastAPI PUBLIC application
                         127.0.0.1:8000
                      ONLY tunneled port

===============================================================================

PRIVATE CORE — Host LAN / Tailscale; never published through ngrok

  8 responder bots (across 2+ laptops)
                 |
                 | MQTT over Tailscale
                 v
          Mosquitto broker (:1883)
                 |
                 v
           Ingest adapter ----> Tracking service ----> MySQL (127.0.0.1:3306)
                                      ^
                                      |
                       FastAPI ADMIN application
                         Tailscale IP (100.x.y.z:8001)
```

**Security boundary:** Only the public FastAPI application on port `8000` is exposed through ngrok. The MQTT broker, MySQL database, and administration application remain on private network paths. Authorized bot laptops and administrators connect through Tailscale.

## Quick Start: One-Click Setup

Download and extract the project ZIP (or clone the repository), then open the `sarlink` folder. **If the installer files are included in your copy or release**, use the setup file for your operating system:

| Operating system | Setup file |
| --- | --- |
| Windows 10/11 | `SARLink-Setup.exe` or `SARLink-Setup.bat` |
| macOS | `SARLink-Setup.command` |
| Linux | `sarlink-setup.sh` |

During setup, choose the appropriate mode:

- **Host** — Runs the main SARLink services.
- **Bot laptop** — Runs simulated responder nodes.
- **Dev / smoke test** — Checks the project on a single machine.

After installation, use the generated `SARLink-Start` and `SARLink-Stop` launchers (when available) for normal operation.

For full setup instructions, see **[INSTALL-QUICKSTART.md](INSTALL-QUICKSTART.md)**. Maintainers can refer to **[installer/build.md](installer/build.md)**. The manual installation procedure is documented in **[docs/02-INSTALLATION.md](docs/02-INSTALLATION.md)**.

> **Note:** Installer availability depends on successful builds for each operating system. Check your repository's GitHub Actions results or release assets before relying on a particular installer.

## Repository Structure

| Path | Description | Report reference |
| --- | --- | --- |
| `backend/app/` | FastAPI service layer with separate public (`public.py`) and private admin (`admin.py`) entry points | 3.1, 3.3, 5.3 |
| `backend/app/services/` | Tracking state, MQTT ingest adapter, heartbeat monitor, WebSocket hub, history, and audit services | 4.2, 5.2, 5.6 |
| `backend/tests/` | 21 automated tests covering duplicates, ordering, dead-letter handling, RBAC, failures and recovery, and public/admin isolation | 6.5 |
| `frontend/` | Seven dashboard screens and `phone.html`, the GPS-enabled phone client | Wireframes 1–7, 3.4 |
| `nodes/` | Simulated responder nodes (`bot.py`) and launcher/controller (`run_bots.py`) | 3.4 |
| `deploy/` | Docker Compose configuration for MySQL and Mosquitto, broker configuration and ACLs, and Tailscale policy | Appendix A |
| `scripts/` | Testing and evidence utilities: `scenario_tests.py`, `load_test.py`, `exposure_test.py`, and `phone_sim.py` | 6.5 |
| `docs/` | Architecture, installation, testing, presentation, and API documentation | — |

## Documentation

For a complete walkthrough, read these files in order:

1. **[Architecture](docs/01-ARCHITECTURE.md)** — System components and message flow.
2. **[Installation](docs/02-INSTALLATION.md)** — Manual deployment from a clean machine to the full 10-node setup with Tailscale and ngrok.
3. **[Testing](docs/03-TESTING.md)** — Automated tests, live scenarios, exposure testing, and evidence collection.
4. **[Presentation](docs/04-PRESENTATION.md)** — Demo checklist, presentation flow, talking points, and possible panel questions.
5. **[API Reference](docs/05-API-REFERENCE.md)** — Endpoints, event contract, MQTT topics, and error formats.

## Local Smoke Test (One Laptop)

Run the automated test suite without setting up Docker or MySQL:

```bash
cd backend
python -m venv .venv
```

Activate the environment for your terminal:

| Terminal | Activation command |
| --- | --- |
| Git Bash on Windows | `source .venv/Scripts/activate` |
| PowerShell on Windows | `.\.venv\Scripts\Activate.ps1` |
| macOS / Linux | `source .venv/bin/activate` |

Then install dependencies and run the tests:

```bash
python -m pip install -r requirements.txt
python -m pytest -q
```

For the full multi-device deployment, follow **[docs/02-INSTALLATION.md](docs/02-INSTALLATION.md)**.

## Demo Accounts and Security

The demo user accounts are created by:

```bash
cd backend
python -m app.seed
```

| Username | Role |
| --- | --- |
| `admin` | Admin |
| `operator` | Operator |

**Change all default demo passwords before exposing the public application or sharing a deployment.** Use the seed command's password options:

```bash
python -m app.seed --admin-password "<new-admin-password>" --operator-password "<new-operator-password>"
```

Do **not** commit real passwords, `.env` files, private keys, API tokens, or Tailscale/ngrok credentials to GitHub, even in a private repository. Keep credentials in environment variables or another secure configuration mechanism.
