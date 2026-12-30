# Garmin MCP connector for Claude

A small, self-hosted [MCP](https://modelcontextprotocol.io) server that gives Claude
**read-only** access to your own Garmin Connect data (sleep, HRV, Body Battery,
activities, training status, VO2 max and more), so you can ask about your training
from claude.ai on desktop or phone.

```
Claude (web / phone)  ──►  this server (e.g. on Render)  ──►  Garmin Connect
                           password-protected OAuth           your data
```

> Unofficial. Not affiliated with Garmin or Anthropic. It relies on the
> unofficial [`garminconnect`](https://github.com/cyberjunky/python-garminconnect)
> library, so Garmin changes can break it.

## How it works

- **Garmin login happens on your own computer** (`login_local.py`). Garmin often
  blocks logins from cloud servers, and this way your Garmin password and MFA code
  only ever go to Garmin. The script saves tokens to `garmin_tokens.json`.
- **The server** (`server.py`) uses those tokens to call Garmin and exposes 21
  read-only tools to Claude. Garmin's short-lived token is refreshed automatically.
  Large per-minute data arrays are down-sampled before being returned.
- **Access control** (`auth.py`): the server is its own single-user OAuth server.
  When Claude connects, you get a password page; only someone who knows
  `LOGIN_PASSWORD` can connect. Safe to add as an organization-wide connector
  (e.g. on a Claude Team plan): other members can see it but cannot sign in.
  - Only redirect URIs on `claude.ai` / `claude.com` are accepted.
  - 5 wrong passwords lock the login for 15 minutes.
  - Client IDs, codes and tokens are HMAC-signed and stateless, so they survive
    restarts. Access tokens last 1 hour, refresh tokens 90 days.
  - Changing `SIGNING_KEY` signs every client out.

## Tools

`daily_summary`, `recent_activities`, `activities_between`, `activity_detail`,
`activity_splits`, `activity_track` (full per-second route: GPS, elevation, HR, pace, cadence, power), `activity_hr_zones`, `sleep`, `sleep_scores_range`, `hrv`,
`body_battery`, `stress`, `heart_rate`, `daily_stats_range` (resting HR trend),
`training_readiness`, `training_status`, `vo2max_and_fitness`, `race_predictions`,
`endurance_score`, `personal_records`, `body_composition`.

## Setup

> Follow the [step-by-step installation guide](INSTALL.md) for full instructions, including
> how to run it on a home server. The short version is below.

### 1. Log in to Garmin locally

```bash
python -m venv .venv
.venv/bin/pip install -r requirements.txt      # Windows: .venv\Scripts\pip
.venv/bin/python login_local.py                # Windows: .venv\Scripts\python
```

Enter your Garmin email, password and MFA code. This creates `garmin_tokens.json`
(git-ignored). **Treat it like your password.**

### 2. Deploy (Render example)

Render is optional: any server that runs Python and has a public HTTPS address works.

Fork this repo, then in Render: **New → Blueprint** → select the repo
(`render.yaml` is included). Set these environment variables:

| Variable | Value |
|---|---|
| `GARMINTOKENS` | the full contents of `garmin_tokens.json` |
| `LOGIN_PASSWORD` | the password you'll type when Claude connects (12+ chars) |
| `SIGNING_KEY` | a long random string, e.g. `python -c "import secrets;print(secrets.token_hex(32))"` |
| `REDIS_URL` | *optional*: a Render Key Value / Redis URL to persist refreshed Garmin tokens across restarts |

`PUBLIC_URL` is taken from Render's `RENDER_EXTERNAL_URL` automatically; set it
yourself on other hosts. The free Render plan sleeps after 15 minutes idle, so
the first request after a break can be slow.

### 3. Add it to Claude

Claude → Settings → Connectors → **Add custom connector**:

- URL: `https://<your-service>.onrender.com/mcp`
- Authentication: **OAuth**

Then click **Connect**, enter `LOGIN_PASSWORD` on the page that opens, and click
**Allow**.

## Maintenance

- **"Garmin login expired"**: run `login_local.py` again and update `GARMINTOKENS`.
- **Sign everyone out**: change `SIGNING_KEY`.
- **Change your password**: change `LOGIN_PASSWORD`, then reconnect in Claude.

## Security notes

- Never commit `garmin_tokens.json` or `.env` (both are in `.gitignore`).
- All secrets live in environment variables; none are in the code.
- The server only reads data; it has no tools that change your Garmin account.

## License

MIT
