# Installation guide (for beginners)

This guide takes you from nothing to asking Claude *"How did I sleep this week?"*
and getting an answer from your own Garmin data. You don't need to know how to code:
you will copy and paste a few commands.

**What you will do**

1. [Copy this project to your GitHub account](#step-1-copy-the-project)
2. [Install Python on your computer](#step-2-install-python)
3. [Log in to Garmin and get your token](#step-3-get-your-garmin-token)
4. [Choose a password and create a signing key](#step-4-create-your-two-other-secrets)
5. [Put the server online with Render](#step-5-put-the-server-online)
6. [Connect Claude to it](#step-6-connect-claude)

**What you need**

- A Garmin Connect account with some data in it
- A computer (Windows, Mac or Linux)
- A free [GitHub](https://github.com) account
- A free [Render](https://render.com) account (this is the server)
- A [Claude](https://claude.ai) account. The Free plan works, but allows only one custom connector.

## Words used in this guide

| Word | Meaning |
|---|---|
| **MCP server** | A small program that gives Claude extra tools. Here: tools that read Garmin data. |
| **Garmin token** | A long text that proves to Garmin that you are logged in. **This project uses it instead of an API key.** |
| **Environment variable** | A setting you type into the server's website, so secrets never appear in the code. |
| **Terminal** | The window where you type commands. Windows: open **PowerShell**. Mac: open **Terminal**. |

> **Where do I get a Garmin API key?** You don't need one. You log in once on your own
> computer with your normal Garmin account, and a script creates a token file for you (step 3).

---

## Step 1: Copy the project

1. Sign in to GitHub and open this project's page.
2. Click **Fork** (top right), then **Create fork**. You now have your own copy.
3. On **your copy**, click the green **Code** button, then **Download ZIP**.
4. Unzip it somewhere easy to find, such as your Desktop.

## Step 2: Install Python

You need **Python 3.12 or newer**, from [python.org/downloads](https://www.python.org/downloads/).

> **Windows:** if the installer shows a box about adding Python to **PATH**, tick it.

Open a terminal and check that it works:

```bash
python --version
```

On Mac and Linux, type `python3 --version` instead. You should see `Python 3.12` or higher.

## Step 3: Get your Garmin token

**3.1. Go to the project folder.** In the terminal, type `cd` and a space, drag the unzipped
folder (the one that contains `server.py`) into the window, and press Enter. It looks like this:

```bash
cd "C:\Users\you\Desktop\garmin-mcp-main"
```

**3.2. Install what the project needs, then start the Garmin login.** Run one line at a time.

Windows (PowerShell):

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python login_local.py
```

Mac / Linux:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python login_local.py
```

**3.3. Answer the questions:** your Garmin email, your password, and the MFA code if Garmin
sends you one. Nothing appears while you type the password. That is normal.

When it works, you see `Logged in as <your name>`, and there is a new file called
**`garmin_tokens.json`** in the folder.

> ⚠️ **This file works like your Garmin password.** Don't send it to anyone, and don't upload
> it to GitHub. You will paste its contents in one place only: Render, in step 5.

## Step 4: Create your two other secrets

**`LOGIN_PASSWORD`**: invent a password of **at least 12 characters**. You will type it once,
when you connect Claude. Don't reuse your Garmin password.

**`SIGNING_KEY`**: a long random text that you never have to remember. Create it with:

Windows:

```powershell
.venv\Scripts\python -c "import secrets; print(secrets.token_hex(32))"
```

Mac / Linux:

```bash
.venv/bin/python -c "import secrets; print(secrets.token_hex(32))"
```

Save both in a password manager.

## Step 5: Put the server online

Claude needs to reach your server over the internet. Render runs it for you, using the code in
your GitHub copy. You don't upload any files yourself.

1. Sign in to the [Render Dashboard](https://dashboard.render.com).
2. Click **New > Blueprint**.
3. Connect your GitHub account if asked, then click **Connect** next to your copy of `garmin-mcp`.
4. Give the Blueprint any name. Render reads the settings from the `render.yaml` file.
5. Fill in the three secret values:

   | Name | What to paste |
   |---|---|
   | `GARMINTOKENS` | **Everything** inside `garmin_tokens.json` (see the tip below) |
   | `LOGIN_PASSWORD` | The password you invented in step 4 |
   | `SIGNING_KEY` | The random text from step 4 |

6. Click **Deploy Blueprint** and wait for it to finish.

> **Tip: copy the whole token file without opening it.**
> Windows: `Get-Content garmin_tokens.json | Set-Clipboard`
> Mac: `pbcopy < garmin_tokens.json`
> Then paste into Render.

If Render didn't ask for the values, open the service, click **Environment**, add the three
variables there, and choose **Save and deploy**.

**Check that it works.** Open your service in Render and copy its address, which looks like
`https://garmin-mcp-xxxx.onrender.com`. Open it in your browser. You should see just:

```
ok
```

## Step 6: Connect Claude

1. Open [claude.ai/customize/connectors](https://claude.ai/customize/connectors) in a browser.
2. Click **+ Add**, then **Add custom connector**.
3. Enter your Render address **with `/mcp` at the end**, then click **Continue**:

   ```
   https://garmin-mcp-xxxx.onrender.com/mcp
   ```

4. Name it `Garmin`. For the sign-in method, choose **OAuth**. If you are asked which kind,
   choose **Automatic registration (DCR)**. You don't need a client ID or secret.
5. Click **Add**, then **Connect** if Claude shows that button.
6. A page called **Garmin connector** opens. Type your `LOGIN_PASSWORD` and click **Allow**.

> **Team and Enterprise plans:** an owner first adds the connector in
> **Organization settings > Connectors**. You then click **Connect** on your own connectors page.

**Try it.** In a new chat, click **+**, then **Connectors**, and make sure Garmin is on. Ask:

- *How did I sleep last night?*
- *Summarize my last 5 activities.*
- *How has my resting heart rate changed this month?*

🎉 That's it!

---

## If something goes wrong

| What you see | What to do |
|---|---|
| `python` is not recognized (Windows) | Reinstall Python with the PATH box ticked, then open a **new** terminal. |
| `No such file or directory: requirements.txt` | You are in the wrong folder. Repeat step 3.1. |
| `pip` can't find a matching `garminconnect` version | Your Python is too old. Install 3.12 or newer, delete the `.venv` folder, and repeat step 3.2. |
| Garmin refuses the login or says "too many requests" | Check that you can log in on [connect.garmin.com](https://connect.garmin.com). Then wait a while before trying again. |
| Render log: `SIGNING_KEY must be a random string...` | `SIGNING_KEY` is missing or shorter than 32 characters. |
| Render log: `LOGIN_PASSWORD must be at least 12 characters` | Choose a longer password. |
| Claude can't connect | Check that the address starts with `https://` and ends with `/mcp`. Open the address **without** `/mcp`, wait for `ok`, and try again. |
| The first answer is slow | Normal on Render's free plan: the server sleeps after 15 minutes without use and takes about a minute to wake up. |
| "This login link has expired" | Start again from **Connect** in Claude. The link lasts 15 minutes. |
| "Too many wrong attempts" | Wait 15 minutes. |
| "No Garmin tokens" | `GARMINTOKENS` is empty in Render. Repeat step 5. |
| "Garmin login expired" | Run `login_local.py` again (step 3) and replace `GARMINTOKENS` in Render. |

To change a value later: Render > your service > **Environment** > edit > **Save and deploy**.

---

## Optional: how the code works, and adding your own tool

You don't need this part to use the connector.

| File | What it does |
|---|---|
| `login_local.py` | Runs on **your computer**, once. Logs in to Garmin and saves the token. |
| `server.py` | Runs on **the server**. Contains the tools Claude can use. |
| `auth.py` | Runs on **the server**. Shows the password page and keeps strangers out. |
| `requirements.txt` | The list of Python packages to install. |
| `render.yaml` | Tells Render how to install and start the server. |

In an MCP server, each tool is a normal Python function with `@mcp.tool()` above it. Claude reads
the text in `"""quotes"""` to decide when to use it. For example, to let Claude see how much water
you logged, add this to `server.py`, next to the other tools:

```python
@mcp.tool()
def hydration(date: str | None = None) -> str:
    """Water intake logged for one day."""
    return call("get_hydration_data", _day(date))
```

- `call(...)` runs a function from the
  [`garminconnect`](https://github.com/cyberjunky/python-garminconnect) library, which has many more.
- `_day(date)` uses today when no date is given.

You can edit `server.py` directly on GitHub (pencil icon, then **Commit changes**). Render should
then redeploy by itself. If Claude doesn't see the new tool, disconnect and reconnect the connector.

### Test the server on your computer

This only checks that the server starts. Claude can't connect to it, because it isn't on the internet.

Windows (PowerShell):

```powershell
$env:PUBLIC_URL = "https://example.com"
$env:LOGIN_PASSWORD = "a-test-password"
$env:SIGNING_KEY = "0123456789abcdef0123456789abcdef"
.venv\Scripts\python server.py
```

Mac / Linux:

```bash
PUBLIC_URL="https://example.com" LOGIN_PASSWORD="a-test-password" \
SIGNING_KEY="0123456789abcdef0123456789abcdef" .venv/bin/python server.py
```

Open <http://localhost:8000>. You should see `ok`. Press **Ctrl+C** to stop. These are test
values: never use them on the real server.
