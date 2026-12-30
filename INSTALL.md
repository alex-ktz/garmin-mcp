# Installation guide

Run your own copy of this server and ask Claude about your Garmin data.

This guide assumes you already have Python, can use a terminal, and know the basics of
GitHub (fork, clone).

1. [Get the code](#1-get-the-code)
2. [Get your Garmin token](#2-get-your-garmin-token)
3. [Prepare the settings](#3-prepare-the-settings)
4. [Run it on a server](#4-run-it-on-a-server): [Render (free)](#option-a-render-free-nothing-to-maintain) or [your own / home server](#option-b-your-own-server-or-a-home-server)
5. [Connect Claude](#5-connect-claude)

**You need**

- Python **3.12 or newer** (`python --version`)
- A Garmin Connect account
- A Claude account (the Free plan allows one custom connector)
- Somewhere to run the server. **Render is optional**: any machine that can run Python and be
  reached from the internet over HTTPS will do.

## 1. Get the code

Fork this repo (Render needs your own copy), then clone your fork:

```bash
git clone https://github.com/<your-username>/garmin-mcp.git
cd garmin-mcp
python -m venv .venv
```

Install the dependencies:

```bash
.venv/bin/python -m pip install -r requirements.txt        # Mac / Linux
.venv\Scripts\python -m pip install -r requirements.txt    # Windows
```

On Mac and Linux, the first command may be `python3` instead of `python`.

## 2. Get your Garmin token

**There is no Garmin API key to request.** You log in once with your normal Garmin account, and
the script saves a token that the server uses instead:

```bash
.venv/bin/python login_local.py        # Mac / Linux
.venv\Scripts\python login_local.py    # Windows
```

Enter your email, password (nothing shows while you type) and MFA code if asked. This creates
**`garmin_tokens.json`**.

Do this on a computer at home, because Garmin often blocks logins from cloud servers.

> ⚠️ **Treat `garmin_tokens.json` like your Garmin password.** It is in `.gitignore`, so git
> won't commit it. Don't share it.

## 3. Prepare the settings

The server reads its settings from environment variables, wherever you run it:

| Variable | Value |
|---|---|
| `GARMINTOKENS` | The full contents of `garmin_tokens.json` |
| `LOGIN_PASSWORD` | A password you invent, 12+ characters. You type it when connecting Claude. |
| `SIGNING_KEY` | A long random string (command below) |
| `PUBLIC_URL` | Your server's public `https://` address, without `/mcp`. **Not needed on Render.** |
| `PORT` | Optional, default `8000`. **Not needed on Render.** |

Generate the `SIGNING_KEY`:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## 4. Run it on a server

Claude connects from the internet, so the server needs a public **HTTPS address on the standard
port (443)**. `localhost` or a local address like `192.168.x.x` won't work.

| | A. Render | B. Your own / home server |
|---|---|---|
| Cost | Free plan | Free if you already have the machine |
| Setup | Easiest | A bit more work |
| Speed | Sleeps after 15 min idle, then takes about a minute to wake | Always on |
| Garmin token | Stored at Render | Stays on your machine |
| Maintenance | None | Updates, power and internet are up to you |

### Option A: Render (free, nothing to maintain)

1. In the [Render Dashboard](https://dashboard.render.com), click **New > Blueprint** and connect your fork.
   The included `render.yaml` holds the build settings.
2. Enter `GARMINTOKENS`, `LOGIN_PASSWORD` and `SIGNING_KEY`. If you aren't asked for them, add them
   afterwards in the service's **Environment** page and choose **Save and deploy**.
3. Click **Deploy Blueprint**.
4. Copy the service's address (`https://garmin-mcp-xxxx.onrender.com`) and open it. You should see `ok`.

Go to [step 5](#5-connect-claude).

### Option B: Your own server or a home server

An old laptop, a Raspberry Pi, a NAS or a VPS can all work. On any system it comes down to:

1. Install the project (step 1).
2. Set the environment variables (step 3), including `PUBLIC_URL`.
3. Run `python server.py` and keep it running.
4. Send a public HTTPS address to its port (8000).

For number 4, use whatever you like: Tailscale Funnel, Cloudflare Tunnel, or a reverse proxy such as
Caddy or nginx with your own domain. Here is a full example for **Ubuntu/Debian with
[Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel)**, which is free and needs
no domain or router changes.

**B1. Install the project on the server.** Do step 1 there, in your home folder. If creating the
venv fails, run `sudo apt install python3-venv` first. Then run step 2 there too, or copy
`garmin_tokens.json` into the project folder.

**B2. Get a public address.**

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale funnel --bg 8000
tailscale funnel status
```

If Tailscale shows a link to turn on Funnel, open it and accept. The last command shows your address,
like `https://myserver.my-tailnet.ts.net`. `--bg` keeps it active after a reboot.

**B3. Create the `.env` file** in the project folder. Change the first two values, and don't use a
`'` in the password:

```bash
cat > .env <<END
PUBLIC_URL=https://myserver.my-tailnet.ts.net
LOGIN_PASSWORD='your-password-here'
PORT=8000
SIGNING_KEY=$(python3 -c "import secrets; print(secrets.token_hex(32))")
GARMINTOKENS='$(cat garmin_tokens.json)'
END
chmod 600 .env garmin_tokens.json
```

**B4. Test it.**

```bash
set -a; . ./.env; set +a
.venv/bin/python server.py
```

Open your public address in a browser. You should see `ok`. Stop the server with **Ctrl+C**.

**B5. Keep it running** after a crash or reboot, with systemd. Run this from the project folder:

```bash
sudo tee /etc/systemd/system/garmin-mcp.service > /dev/null <<END
[Unit]
Description=Garmin MCP server
After=network-online.target
Wants=network-online.target

[Service]
User=$USER
WorkingDirectory=$PWD
EnvironmentFile=$PWD/.env
ExecStart=$PWD/.venv/bin/python server.py
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
END

sudo systemctl daemon-reload
sudo systemctl enable --now garmin-mcp
```

The path to the project folder must not contain spaces. Useful commands:

```bash
systemctl status garmin-mcp            # is it running?
journalctl -u garmin-mcp -n 50         # last log lines
sudo systemctl restart garmin-mcp      # after changing .env
```

## 5. Connect Claude

1. Open [claude.ai/customize/connectors](https://claude.ai/customize/connectors) and click
   **+ Add > Add custom connector**. On Team and Enterprise plans, an owner adds it in
   **Organization settings > Connectors**.
2. Enter your public address **followed by `/mcp`**, for example `https://garmin-mcp-xxxx.onrender.com/mcp`.
3. Sign-in method: **OAuth**, with **Automatic registration (DCR)** if asked. No client ID or secret is needed.
4. Click **Add**, then **Connect** if shown. Enter your `LOGIN_PASSWORD` and click **Allow**.

In a chat, check that the connector is on under **+ > Connectors**, then ask: *"How did I sleep this week?"*

## Troubleshooting

| Problem | Fix |
|---|---|
| `pip` finds no matching `garminconnect` version | Use Python 3.12+, delete `.venv` and create it again. |
| Garmin login refused or rate-limited | Check that you can log in on [connect.garmin.com](https://connect.garmin.com), then wait before retrying. |
| The server stops at startup | Read the log. It names the setting that is missing or too short. |
| The public address doesn't show `ok` | The server isn't running, or the tunnel/proxy doesn't point to its port. |
| It shows `ok`, but Claude can't connect | The URL in Claude must end with `/mcp`, and `PUBLIC_URL` must match your real address exactly. |
| The first answer is slow on Render | The free plan was asleep. Try again after a minute. |
| "Too many wrong attempts" | Wait 15 minutes. |
| "Garmin login expired" | Run `login_local.py` again, then update `GARMINTOKENS` and restart. If you use the optional `REDIS_URL`, also delete the `garmin:tokens` key, because it is read first. |

## How the code works, and adding a tool

| File | Role |
|---|---|
| `login_local.py` | Run once by you. Logs in to Garmin and saves the token. |
| `server.py` | The MCP server and its tools. |
| `auth.py` | The password page and OAuth, so only you can connect. |
| `render.yaml` | Used only by Render. |

A tool is a Python function with `@mcp.tool()` above it. Claude reads the docstring to decide when to
use it. For example, add this next to the other tools in `server.py`:

```python
@mcp.tool()
def hydration(date: str | None = None) -> str:
    """Water intake logged for one day."""
    return call("get_hydration_data", _day(date))
```

`call()` runs any read method of the [`garminconnect`](https://github.com/cyberjunky/python-garminconnect)
library. Push the change to redeploy on Render, or on your own server run `git pull` and restart the
service. If Claude doesn't show the new tool, disconnect and reconnect the connector.
