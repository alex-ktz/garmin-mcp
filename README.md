# Personal Garmin MCP connector

Read-only Garmin Connect data for Claude (custom connector), hosted on Render.

1. `python login_local.py` on your PC → creates `garmin_tokens.json` (never commit it).
2. Render web service from this repo (render.yaml). Env vars:
   - `MCP_SECRET` – long random hex string
   - `GARMINTOKENS` – contents of `garmin_tokens.json`
   - `REDIS_URL` – optional, Render Key Value internal URL (keeps refreshed tokens across restarts)
3. Claude → Settings → Connectors → Add custom connector:
   `https://<your-service>.onrender.com/<MCP_SECRET>/mcp`

If Claude reports the Garmin login expired, rerun step 1 and update `GARMINTOKENS`.
