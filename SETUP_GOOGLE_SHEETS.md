# Google Sheets Sync — Setup Guide (v2)

The "Sync to Google Sheets" button writes the current pay period to **two tabs** in one Google Sheet:

- **Current** — overwritten on every sync. Mirrors the dashboard view (grouped by FOH/BOH, subtotals, grand total).
- **Master History** — append-only log. One row per employee per pay period. Re-syncing the same period replaces just that period's rows (idempotent — clicking twice is safe).

This is a one-time setup. Once done, the boss just clicks the button.

---

## Step 1 — Create a Google Cloud project + service account

A service account is a "robot" Google account. The app authenticates as the robot. The robot can only see sheets you explicitly share with it.

1. Go to https://console.cloud.google.com/
2. Top bar → project dropdown → **New Project** → name it `chris-bbq-sheets-sync` (or anything) → Create
3. Make sure that new project is selected in the dropdown
4. Left menu → **APIs & Services → Library**
5. Search for **Google Sheets API** → click it → **Enable**
6. Left menu → **APIs & Services → Credentials**
7. **+ Create Credentials → Service account**
   - Service account name: `payroll-sync` (anything works)
   - Click **Create and continue**
   - Skip the "Grant access" step (leave blank) → **Done**
8. You now see the service account in the list. Click it
9. Go to the **Keys** tab → **Add Key → Create new key → JSON** → Create
10. A JSON file downloads. **Keep it safe** — you'll paste its contents into env vars next

---

## Step 2 — Create the destination Google Sheet

1. Go to https://sheets.google.com → **Blank**
2. Name it something like `Chris BBQ Payroll Sync`
3. Copy the sheet ID from the URL — it's the long random string between `/d/` and `/edit`:
   ```
   https://docs.google.com/spreadsheets/d/THIS_PART_HERE/edit
   ```
4. **Share the sheet with the service account:**
   - Click the green **Share** button (top right)
   - In "Add people," paste the service account's email (it ends in `@<project-id>.iam.gserviceaccount.com` — find it on the Credentials page or inside the JSON file under `client_email`)
   - Set permission to **Editor**
   - **Uncheck** "Notify people" (it's a robot, no email needed)
   - Click **Share**

The first sync will create the two tabs automatically. You don't need to set up any columns by hand.

---

## Step 3 — Add the env vars locally

Open the `.env` file in `homebase-timesheet-app-v2/` and add two new lines:

```
GOOGLE_SHEET_ID=<the long ID from Step 2>
GOOGLE_SERVICE_ACCOUNT_JSON=<paste the entire JSON file contents on one line>
```

For `GOOGLE_SERVICE_ACCOUNT_JSON`, you need the JSON as a single line. The easiest way:

1. Open the JSON file in a text editor
2. Copy ALL of it (curly braces included)
3. Paste it after `=` — it's fine to keep the inner newlines, but make sure the whole value is wrapped in single quotes:
   ```
   GOOGLE_SERVICE_ACCOUNT_JSON='{"type":"service_account","project_id":"...","private_key":"-----BEGIN PRIVATE KEY-----\n...\n-----END PRIVATE KEY-----\n","client_email":"..."}'
   ```

> The `\n` inside `private_key` should stay as literal `\n` (two characters). Don't replace them with real line breaks.

---

## Step 4 — Install the new Python deps

```bash
cd homebase-timesheet-app-v2
pip install -r requirements.txt
```

This pulls in `gspread` and `google-auth`.

---

## Step 5 — Test locally

```bash
cd homebase-timesheet-app-v2
python app.py
```

Visit `http://localhost:5000`, sign in, then click the **📊 Sync to Google Sheets** button. You should see a green checkmark + a link to open the sheet.

If something fails, the red error message under the button tells you what went wrong (most common: forgot to share the sheet with the service account email).

You can also test sync directly without the UI:

```bash
python sheets_export.py
```

This syncs the current pay period and prints the URLs.

---

## Step 6 — Deploy to Vercel

When you're ready to push v2 to its own Vercel project:

```bash
cd homebase-timesheet-app-v2
vercel --prod
```

When asked **"Link to existing project?"** answer **N** (don't overwrite v1).

Then in the Vercel dashboard for the new project, go to **Settings → Environment Variables** and add:

| Name | Value |
|---|---|
| `HOMEBASE_API_KEY` | (same as v1) |
| `HOMEBASE_LOCATION_ID` | `6249779e-e861-4438-908c-74f020d276a7` |
| `APP_PASSWORD` | (your password) |
| `SECRET_KEY` | 48+ char random string |
| `GOOGLE_SHEET_ID` | from Step 2 |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | from Step 1 (paste raw JSON, no quotes needed in Vercel UI) |

Then re-deploy: `vercel --prod`.

---

## Troubleshooting

**"Could not open sheet" error**
→ You forgot to share the sheet with the service account email. Open the sheet → Share → add the email (ends in `@<project>.iam.gserviceaccount.com`) as Editor.

**"GOOGLE_SERVICE_ACCOUNT_JSON is not valid JSON" error**
→ The pasted JSON got mangled. Copy directly from the downloaded JSON file. On Vercel's UI, paste raw (no quotes). In `.env`, wrap in single quotes.

**"Google Sheets API has not been used" error**
→ You skipped Step 1.5 (enabling the Sheets API). Go enable it.

**The Master History tab keeps growing forever — what if it gets too big?**
→ Sheets handles millions of rows. At 30 employees × 24 pay periods/year = 720 rows/year. You won't hit a ceiling for decades.

**Boss accidentally edits the Current tab — does the next sync wipe his changes?**
→ Yes. That tab is treated as ephemeral. Tell him: any persistent notes belong in a third tab (he can name it `Notes` or whatever) which the sync never touches.

**Can I sync from a phone?**
→ Yes — the button works on mobile just like Desktop. Boss taps it, gets the green checkmark, taps the "Open the sheet" link.
