# 02 · Installation: from an empty laptop to the full 10-node deployment

Work through the parts **in order**. Each part ends with a **✅ Check** you must pass before moving on.
That way, when something breaks, you know it broke in the part you just did.

| Part | What you get | Time |
|---|---|---|
| A | A plan: which machine does what | 10 min |
| B | Software installed on every machine | 30-60 min |
| C | Host running locally (vertical slice: bots → broker → API → DB → dashboard) | 30 min |
| D | Tailscale private overlay; bots on other laptops | 30 min |
| E | ngrok public edge; phones and outside dashboards | 20 min |
| F | LAN fallback (option D in the report) | 10 min |
| G | Daily start/stop cheat sheet and reset | - |
| H | Troubleshooting | - |

Commands are shown for **macOS/Linux** first and **Windows PowerShell** where they differ.

---

## Part A · Plan the machines

| Machine | Runs | Owner (suggested, report 6.2) |
|---|---|---|
| **Host** (most reliable laptop, plugged in) | MySQL, Mosquitto, FastAPI public app (:8000), FastAPI admin app (:8001), ngrok agent, Tailscale | Member 2 (backend) with Member 5 (network) |
| **Bot laptop A** | `NODE-03` to `NODE-06`, Tailscale | Member 4 |
| **Bot laptop B** (or a VM) | `NODE-07` to `NODE-10`, Tailscale | Member 1 or 3 |
| **Phone 1, Phone 2** (Android, GPS, mobile data) | `phone.html` as `NODE-01`, `NODE-02`. **No VPN** | Members with consenting own devices |
| **Dashboard devices** | Any browser (one on mobile data for the outside-network test) | Everyone |

> The host must stay awake during tests: disable sleep and keep it on power.

---

## Part B · Install software

### B1. Every laptop (host and bot laptops)

1. **Git**: https://git-scm.com/downloads
2. **Python 3.11 or newer** (3.12 recommended): https://www.python.org/downloads/
   Windows: tick **"Add python.exe to PATH"** in the installer.
3. Get the code onto each machine. One member pushes this folder to a **private** GitHub repo, then:
   ```bash
   git clone https://github.com/<your-team>/sarlink.git
   cd sarlink
   ```

✅ **Check:** `python --version` prints 3.11+ (on macOS/Linux it may be `python3`).

### B2. Host only

4. **Docker Desktop** (runs MySQL and Mosquitto for you): https://www.docker.com/products/docker-desktop/
   No Docker? See "Native install" boxes in Part C.
5. **Tailscale**: https://tailscale.com/download
6. **ngrok**: https://ngrok.com/download, then sign up for a free account.

### B3. Bot laptops

7. **Tailscale**: https://tailscale.com/download

### B4. Phones

8. **Chrome for Android**, up to date. Turn on **Location** (high accuracy).
   Settings → Apps → Chrome → Battery → **Unrestricted** (so Android does not pause GPS).

✅ **Check:** `docker --version`, `tailscale version`, `ngrok version` all work on the host.

---

## Part C · Host: run everything locally first (the vertical slice)

All commands run on the **host**, from the `sarlink` folder.

### C1. Choose your passwords (write them in your team's private notes, never in Git)

| Secret | Used in |
|---|---|
| MySQL password | `deploy/.env` and `backend/.env` |
| Broker service password (for FastAPI) | `deploy/mosquitto/passwd` and `backend/.env` |
| Broker bot password | `deploy/mosquitto/passwd` and every `nodes/bots.env` |
| JWT secret (long random string) | `backend/.env` |
| Admin and Operator login passwords | `python -m app.seed` |

Generate a random secret:
```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### C2. Create the broker password file

```bash
cd deploy/mosquitto
SERVICE_PW='<broker service password>' BOT_PW='<broker bot password>' ./make_passwd.sh
cd ../..
```
Windows PowerShell (run inside `deploy\mosquitto`):
```powershell
$img = "eclipse-mosquitto:2.0.20"
New-Item passwd -ItemType File -Force | Out-Null
docker run --rm -v "${PWD}:/w" -w /w $img mosquitto_passwd -b passwd fastapi-service "<broker service password>"
foreach ($i in "03","04","05","06","07","08","09","10") {
  docker run --rm -v "${PWD}:/w" -w /w $img mosquitto_passwd -b passwd "NODE-$i" "<broker bot password>" }
cd ..\..
```
This creates user `fastapi-service` (read-only) and users `NODE-03` to `NODE-10`. The ACL in
`deploy/mosquitto/acl` lets each bot write **only** to `sarlink/+/nodes/<its own ID>/#`.

✅ **Check:** `deploy/mosquitto/passwd` exists and has 9 lines. Warnings about "world readable
permissions" are expected: the container's `mosquitto` user must be able to read the file.

### C3. Start MySQL and Mosquitto (private core)

```bash
cp deploy/.env.example deploy/.env           # Windows: copy deploy\.env.example deploy\.env
# edit deploy/.env: set MYSQL_ROOT_PASSWORD and MYSQL_PASSWORD
cd deploy && docker compose up -d && cd ..
docker ps                                    # sarlink-mysql and sarlink-mosquitto are "Up"
```
Both are published on **127.0.0.1 only** (Appendix A.1). Nothing else on the network can reach them yet.

> **Native install instead of Docker**
> *MySQL 8:* install MySQL Community Server, keep `bind-address = 127.0.0.1`, then in the MySQL shell:
> `CREATE DATABASE sarlink; CREATE USER 'sarlink'@'localhost' IDENTIFIED BY '<pw>'; GRANT ALL ON sarlink.* TO 'sarlink'@'localhost';`
> *Mosquitto:* install from https://mosquitto.org/download/, edit `deploy/mosquitto/mosquitto.conf`
> so `password_file` and `acl_file` point at the files in `deploy/mosquitto/`, then run
> `mosquitto -c deploy/mosquitto/mosquitto.conf -v`.

✅ **Check:** `docker logs sarlink-mosquitto` shows `mosquitto version 2.0.20 running`.

### C4. Configure and install the backend

```bash
cd backend
cp .env.example .env                         # Windows: copy .env.example .env
```
Edit `backend/.env`:
```ini
DATABASE_URL=mysql+pymysql://sarlink:<MySQL password>@127.0.0.1:3306/sarlink
JWT_SECRET=<long random string>
MQTT_HOST=127.0.0.1
MQTT_USERNAME=fastapi-service
MQTT_PASSWORD=<broker service password>
```
Install:
```bash
python -m venv .venv
source .venv/bin/activate                    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m pytest -q                          # expect: 21 passed
```

### C5. Create tables and demo data

```bash
python -m app.seed --admin-password '<admin pw>' --operator-password '<operator pw>'
```
It prints the **two phone keys** (for `NODE-01`, `NODE-02`). Copy them into your private notes now;
they are shown only once. (Lost? Part E4 shows how to issue new ones.)

### C6. Start the public app

```bash
uvicorn app.public:app --host 127.0.0.1 --port 8000 --loop asyncio:SelectorEventLoop
```
`--loop asyncio:SelectorEventLoop` is **required on Windows** (the MQTT client cannot run on Windows' default
event loop, and the broker would show as "down"). It is harmless on macOS and Linux, so always include it.
Leave this terminal open. You should see `subscribed to sarlink/+/nodes/+/+` and `SARLink public app ready`.

✅ **Check:** open http://127.0.0.1:8000 on the host, sign in as `operator`. The Node Monitor shows
10 nodes as **Waiting** and the MQTT broker as **connected**.

### C7. Start bots on the host (vertical slice)

New terminal:
```bash
cd nodes
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp bots.env.example bots.env                          # set BOT_PASSWORD; keep MQTT_HOST=127.0.0.1 for now
python run_bots.py NODE-03 NODE-04
```
✅ **Check:** two diamonds move on the Live dashboard. On the Node Monitor, `NODE-03` and `NODE-04` are
**Online** with path **Local**. Type `stop NODE-04` in the bot terminal; after 15 s it turns
**Stale**, and after 30 s **Offline** with a toast. Type `start NODE-04`; it shows **Reconnected**.
That is the whole pipeline working.

### C8. Test the phone path without a phone

New terminal (backend venv active, from the `sarlink` folder):
```bash
python scripts/phone_sim.py --node NODE-01 --key <NODE-01 key>
```
✅ **Check:** `NODE-01` (a circle) appears, path **Public tunnel**, ingest **https**. Stop it with Ctrl+C.

---

## Part D · Tailscale: the private overlay (bots and admin)

### D1. Create the tailnet (one member, once)

1. The Network/Security member (Member 5) signs in at https://login.tailscale.com with a Google,
   Microsoft or GitHub account **that has MFA turned on**.
2. **Users → Invite users**: invite the other four members. Each accepts with their own account
   (do not share one login). The free Personal plan currently allows up to 6 users; confirm at
   https://tailscale.com/pricing.

### D2. Install the policy (tags + ACLs)

1. Open `deploy/tailscale/policy.hujson`, replace the five emails with your members' login emails.
2. Admin console → **Access controls** → paste it → **Save**. The built-in `tests` block confirms that
   a bot can reach only port 1883 on the host.

### D3. Join the machines

On the host and on each bot laptop: open Tailscale → **Log in** with your own account.
Then in the admin console → **Machines**:
- Host: **⋯ → Edit machine name** → `sarlink-host`; **⋯ → Edit ACL tags** → `tag:host`
- Each bot laptop: **⋯ → Edit ACL tags** → `tag:bot`

Get the host's Tailscale IP (you will need it twice):
```bash
tailscale ip -4                # on the host, e.g. 100.101.102.103
```

### D4. Let the broker listen on the Tailscale interface

Docker: in `deploy/.env` set `TAILSCALE_IP=100.101.102.103`, then in `deploy/docker-compose.yml`
uncomment the line `- "${TAILSCALE_IP}:1883:1883"` and run:
```bash
cd deploy && docker compose up -d --force-recreate mosquitto && cd ..
```
Native Mosquitto: in `mosquitto.conf` uncomment `listener 1883 100.x.y.z` with your IP and restart it.

> Tailscale must be **connected before** the broker starts, otherwise the bind to `100.x.y.z` fails.
> If Docker Desktop refuses to bind to the Tailscale IP (seen on some Windows setups), run Mosquitto natively on the host.

### D5. Start the admin app on the Tailscale interface

New terminal on the host (backend venv active):
```bash
cd backend
uvicorn app.admin:app --host 100.101.102.103 --port 8001
```
✅ **Check:** from **your own** laptop on the tailnet, open http://sarlink-host:8001/docs.
Use `POST /admin/v1/auth/login` (admin), copy the `accessToken`, click **Authorize**, paste it,
then run `GET /admin/v1/health`: database and broker show `"ok": true`.

### D6. Run the bots on the bot laptops

On **bot laptop A**:
```bash
cd sarlink/nodes
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp bots.env.example bots.env
```
Edit `nodes/bots.env`:
```ini
MQTT_HOST=sarlink-host          # MagicDNS name (or the 100.x IP)
BOT_PASSWORD=<broker bot password>
```
Test the path, then start:
```bash
python -c "import socket; socket.create_connection(('sarlink-host',1883),3); print('broker reachable over Tailscale')"
python run_bots.py NODE-03 NODE-04 NODE-05 NODE-06
```
On **bot laptop B**: same steps, then `python run_bots.py NODE-07 NODE-08 NODE-09 NODE-10`.

(Stop the two host bots from C7 first: type `quit` there.)

✅ **Check:** Node Monitor shows `NODE-03` to `NODE-10` **Online** with network path **Tailscale**.

### D7. Measure the VPN reconnect time (sets the timeout margin)

On bot laptop A: disconnect Tailscale, wait 10 s, reconnect, and note how long until its bots are
Online again (watch the Node Monitor). The heartbeat timeout (30 s) must be comfortably larger than a
normal reconnect. If not, raise it in Operation Setup. Write the number down for the report (test "Timeout margin").

### D8. Database access for teammates (optional)

Never open 3306. From a tailnet laptop:
```bash
ssh -L 3306:127.0.0.1:3306 <user>@sarlink-host      # then connect a MySQL client to 127.0.0.1:3306
```

---

## Part E · ngrok: the public edge (phones and outside dashboards)

### E1. Connect the agent (host, once)

```bash
ngrok config add-authtoken <token from https://dashboard.ngrok.com/get-started/your-authtoken>
```

### E2. Tunnel port 8000 only

```bash
ngrok http 8000
```
The free plan gives you one **dev domain** like `https://<name>.ngrok-free.app` that stays the same
across restarts. Copy it to the team chat. Never run `ngrok` for 8001, 1883 or 3306.

✅ **Check:** open the https URL on a phone **on mobile data**. ngrok shows a one-time warning page
(click **Visit Site**), then the SARLink login. Sign in and see the live map. That is the
"accessible from a public network, DNS + SSL" requirement.

> Free-plan quotas (check https://ngrok.com/docs/pricing-limits/free-plan-limits): about 1 GB of
> transfer and 20,000 HTTP requests per month. SARLink is designed around this: phones and dashboards
> use **one WebSocket each** instead of polling. Still, close dashboards you are not using and don't
> leave phones tracking overnight.

### E3. Pair the two phones

On each phone (mobile data, **Tailscale not installed or off**):
1. Open `https://<name>.ngrok-free.app/phone.html`
2. Enter `NODE-01` (or `NODE-02`), its key from C5, and `OP-001` → **Pair this phone**
3. **Start tracking** → allow location → keep the screen on.
4. The "Channel" row should say **WebSocket (wss)**.

✅ **Check:** the circles `01` and `02` appear on the dashboard with path **Public tunnel** and a GPS accuracy in metres.

### E4. Issue or rotate a phone key (lost key, lost phone)

From a tailnet device: http://sarlink-host:8001/docs → login → Authorize →
`POST /admin/v1/nodes/NODE-01/credential` (shows a new key once) or
`POST /admin/v1/nodes/NODE-01/revoke` (blocks the phone immediately).

---

## Part F · LAN fallback (report option D)

Use this only when all bot machines are in the same room as the host and Tailscale gives trouble.

1. Find the host's LAN IP (`ipconfig` / `ip addr`), e.g. `192.168.1.20`.
2. Docker: set `LAN_IP` in `deploy/.env` and uncomment the `${LAN_IP}` port line; recreate Mosquitto.
   Native: uncomment `listener 1883 192.168.1.20`.
3. On each bot laptop set `MQTT_HOST=192.168.1.20` in `nodes/bots.env` and restart `run_bots.py`.

✅ **Check:** the Node Monitor path column says **LAN**. Everything else behaves the same.
Undo the LAN listener when you go back to Tailscale.

---

## Part G · Daily cheat sheet

**Start order (host):**
```
1. Tailscale connected                    tailscale status
2. MySQL + Mosquitto                      cd deploy && docker compose up -d
3. Public app       (terminal 1)          cd backend && uvicorn app.public:app --host 127.0.0.1 --port 8000 --loop asyncio:SelectorEventLoop
4. Admin app        (terminal 2)          cd backend && uvicorn app.admin:app --host <TAILSCALE_IP> --port 8001
5. ngrok            (terminal 3)          ngrok http 8000
6. Bot laptops                            cd nodes && python run_bots.py NODE-03 NODE-04 NODE-05 NODE-06
7. Phones                                 https://<domain>/phone.html → Start tracking
8. Health check                           http://sarlink-host:8001/docs → GET /admin/v1/health  (all ok, 1 tunnel)
```
**Stop order:** phones → bots (`quit`) → ngrok (Ctrl+C) → admin app → public app → `docker compose stop`.

**Fresh start between rehearsals (deletes all history):**
```bash
cd backend && python -m app.seed --reset --admin-password '...' --operator-password '...'
```
Then re-pair the phones with the new keys and delete `nodes/.state/` on each bot laptop.

**After the final demo (privacy, report 5.4):** run the reset above to delete real location data,
remove the bot laptops and phones from the tailnet (Machines → Remove), revoke the ngrok authtoken,
and change all passwords.

---

## Part H · Troubleshooting

| Symptom | Likely cause | Fix |
|---|---|---|
| Node Monitor: **MQTT broker down** | Broker not running, or wrong `MQTT_PASSWORD` in `backend/.env` | `docker logs sarlink-mosquitto`; recreate `passwd` (C2) and restart Mosquitto |
| Bot log: `broker refused connection: Not authorized` | Wrong `BOT_PASSWORD`, or node not in `passwd` | Rerun C2 with the right password |
| Bot connects but nothing appears | Operation not **Live**, or `OPERATION_ID` differs | Operation Setup → Go Live; check `bots.env` |
| Bots on laptop A can't connect | Not tagged `tag:bot`, broker not listening on the Tailscale IP, or Tailscale off | D2, D3, D4; run the socket test in D6 |
| Every bot on one laptop goes Offline at once | That laptop's Tailscale dropped (correlated failure) | Expected behaviour; it recovers on reconnect. For the clean one-node demo stop a single bot instead |
| Phone page: "Open this page through the https:// ngrok URL" | Opened over http or by IP | Use the https ngrok URL; geolocation needs a secure origin |
| Phone: no GPS fix | Indoors, or permission denied | Go outdoors/near a window; Chrome → Site settings → Location → Allow |
| Phone stops updating when screen locks | Android throttles background tabs | Keep the screen on; battery → Unrestricted for Chrome |
| Phone: "credential was revoked or is wrong" | Key mistyped, or you re-seeded the DB | Issue a new key (E4) |
| Dashboard shows the ngrok warning page instead of data | First visit on that device | Click **Visit Site** once (cookie lasts 7 days) |
| Node Monitor: broker **down** on Windows; `public.log` mentions `add_reader` / `NotImplementedError` | Public app started without the Selector event loop | Start it with `--loop asyncio:SelectorEventLoop` (or use SARLink-Start, which adds it) |
| ngrok: `ERR_NGROK_121` "agent version … is too old" | ngrok older than 3.28 | `ngrok update` (or `winget upgrade -e --id Ngrok.Ngrok`), check `ngrok version`, restart ngrok |
| `GET /admin/v1/health` → tunnel not ok | ngrok not running, or more than one tunnel | Run only `ngrok http 8000` |
| `uvicorn app.admin ... --host 100.x` fails: "cannot assign requested address" | Tailscale not connected | Connect Tailscale, then start the admin app |
| Positions jump in ~100 m steps | Old database created with FLOAT columns | `python -m app.seed --reset` (columns are DOUBLE now) |
