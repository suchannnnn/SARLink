# SARLink: Install in 3 steps

You do **not** need to read `docs/02-INSTALLATION.md`. The setup program does those steps for you
and asks before it installs anything.

## Which role is my computer?

| You are | Choose | What it sets up |
|---|---|---|
| The **host** laptop (Member 2, plugged in, always on) | **Host** | Database, message broker, the SARLink website, and optionally Tailscale and ngrok |
| A **bot laptop** (Members 1 and 4) | **Bot laptop** | The 8 simulated responders (4 per laptop) |
| Anyone who wants to **try it or run the tests** | **Dev / smoke test** | A local copy on SQLite, with no Docker needed |
| A **phone** (NODE-01, NODE-02) | *nothing to install* | Open `https://<public address>/phone.html` in Chrome |

---

## Step 1: Extract the zip

Right-click `SARLink.zip` → **Extract All** (Mac: double-click it). Open the extracted **`sarlink`** folder.
Don't run anything from *inside* the zip.

## Step 2: Double-click the setup file for your computer

| Computer | Double-click | The first time only |
|---|---|---|
| **Windows 10/11** | `SARLink-Setup.exe` | Windows may say "Windows protected your PC". Click **More info → Run anyway**. (If the .exe is blocked, use `SARLink-Setup.bat` instead.) |
| **Mac** (Intel or Apple Silicon) | `SARLink-Setup.command` | macOS may say it's from an unidentified developer. **Right-click → Open → Open**. |
| **Linux** (Ubuntu/Debian/Fedora) | `sarlink-setup.sh` | Right-click → **Run as a Program**, or open a terminal in the folder and type `./sarlink-setup.sh` |

## Step 3: Answer the questions

- Pick your **role** (see the table above).
- Press **Enter** to accept the suggested answer (shown in brackets, e.g. `[Y/n]`).
- When it asks *"Install … now?"*, answer **Y**. Windows will show permission pop-ups and Mac/Linux will
  ask for **your computer password**. That's normal.

### What the setup asks you to do by hand (it pauses and shows you exactly what to click)

| When | What you do |
|---|---|
| Docker's first start (Host) | Accept Docker Desktop's terms and wait for "Docker Desktop is running". Windows may need **one restart**; afterwards, double-click Setup again and it continues where it stopped. |
| Tailscale (Host and bot laptops) | Click the Tailscale icon → **Log in** with the account your team's network engineer (Member 5) invited. |
| Tailscale name and tag | Member 5 names the host `sarlink-host` and tags machines in the Tailscale admin page (the link is shown). |
| ngrok (Host) | Copy your **authtoken** from the link shown and paste it. It stays hidden while you type. |
| Bot laptops | Paste the **broker bot password** that the host owner sends you privately. It's `broker_bot_password` in the host's `SARLINK-SECRETS.txt`. |

### At the end

You'll see a list of **PASS / FAIL** checks and the addresses to open. On the **Host**, a box marked
**SAVE THESE NOW** shows the dashboard logins and the two **phone keys**. These are also saved in
**`SARLINK-SECRETS.txt`** in the `sarlink` folder. Keep that file private: never put it in Git or a group chat.

---

## Every day after that

| To | Double-click |
|---|---|
| Start SARLink | `SARLink-Start` (`.bat` on Windows, `.command` on Mac, `.sh` on Linux) |
| Stop SARLink | `SARLink-Stop` (same) |

- **Host:** Start brings up the database, broker, website and ngrok, prints the addresses and opens the
  dashboard. Connect Tailscale **before** pressing Start.
- **Bot laptop:** Start runs your bots *in that window*. Type `stop NODE-05`, `start NODE-05`, `list` or `quit`.

---

## If something goes wrong

1. **Read the line marked `->`** under the `[FAIL]`. It tells you what to do.
2. Fix it, then **double-click Setup again**. Finished steps are skipped, so it's always safe to re-run.
3. Still stuck? Send your team lead the **log file** shown at the bottom of the window (it's in
   `installer/logs/`). Logs never contain passwords.

| Message | What to do |
|---|---|
| "Port 3306/1883 is already used" | Another MySQL/XAMPP or MQTT program is running. Stop it (the message says how), then re-run. |
| "Docker engine is not running" | Open Docker Desktop and wait until it says running, then re-run. |
| "Tailscale is not connected" | Open Tailscale → make sure it says **Connected**, then re-run / Start. |
| "No internet connection detected" | Connect to the internet (or a phone hotspot) and re-run. |
| "broker refused … Not authorized" (bot laptop) | The bot password is wrong. Copy it again from the host's `SARLINK-SECRETS.txt` and re-run. |
| Python was just installed but "not found" (Windows) | Close the window and double-click Setup again. |

## Starting over

Open a terminal in the `sarlink` folder (Windows: click the folder's address bar, type `cmd`, press Enter),
then run:

| Command | Effect |
|---|---|
| `SARLink-Setup.exe --reset` (Mac/Linux: `./sarlink-setup.sh --reset`) | Deletes the database and tracking history (new phone keys on the next setup). Keeps settings. |
| `SARLink-Setup.exe --uninstall` | Removes SARLink's containers, data, virtual environments and settings. Asks before deleting `SARLINK-SECRETS.txt`. |
| `SARLink-Setup.exe --dry-run` | Shows everything Setup *would* do, without changing anything. |
