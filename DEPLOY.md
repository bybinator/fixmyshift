# Deploying FixMyShift to Vercel

Deploy this repository as a Vercel project using the steps below.

Project structure (already configured):
- `api/index.py` — Vercel Python entrypoint, re-exports the Flask `app`
- `app.py` — Flask backend with all routes
- `frontend/index.html` — single-page frontend (served at `/`, `/creator`, `/insights`)
- `vercel.json` — routes every path through `api/index.py` (Flask handles routing)
- `requirements.txt` — all Python dependencies

---

## 1. Pick a strong password

Pick a strong password. This is what users will type on first load.
Write it down — you'll need it as `APP_PASSWORD` in step 4.

## 2. Generate a SECRET_KEY

Sessions need a signing key. Run this once and copy the output:

```bash
python -c "import secrets; print(secrets.token_hex(32))"
```

## 3. Deploy via Vercel CLI

From the project root:

```bash
vercel
```

Follow the prompts:
- Set up and deploy? **Y**
- Which scope? **Your account**
- Link to existing project? **N** (this is a NEW project — do not link to v1)
- Project name? **fixmyshift** (or whatever — make sure it's not the v1 name)
- Directory? **./** (default — we're already in v2)
- Modify settings? **N**

First deploy finishes in ~1 min. You'll get a preview URL.

## 4. Add environment variables

Vercel needs every secret. In the dashboard → Settings → Environment Variables, add:

| Key | Value | Required? | Environments |
|---|---|---|---|
| `HOMEBASE_API_KEY` | your Homebase key | Yes | Production, Preview, Development |
| `HOMEBASE_LOCATION_ID` | your location UUID from Homebase | Yes | Production, Preview, Development |
| `APP_PASSWORD` | password from step 1 | Yes | Production, Preview, Development |
| `SECRET_KEY` | hex from step 2 | Yes | Production, Preview, Development |
| `GOOGLE_SHEET_ID` | sheet ID for sync (or blank) | Optional | Production, Preview, Development |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | full JSON, single line | Optional | Production, Preview, Development |
| `CLOVER_MERCHANT_ID` | Clover merchant ID | Optional | Production, Preview, Development |
| `CLOVER_ACCESS_TOKEN` | Clover access token | Optional | Production, Preview, Development |

The Google + Clover keys are optional — leave them blank if you're not using
Sheets sync or Clover sales auto-fill yet. App still runs; those buttons stay
inert until the keys are present.

## 5. Redeploy with env vars loaded

```bash
vercel --prod
```

This pushes to production with the env vars active. You'll get a live URL like
`https://fixmyshift.vercel.app`.

## 6. Smoke test the live URL

Hit each route and confirm:
- `/` → landing page renders, hero text not clipped, nav works
- `/creator` → creator profile page (public, no password)
- After Sign In with `APP_PASSWORD` → dashboard loads, real Homebase data shows
- `/insights` → Labor Analysis page loads after authentication
- Demo Mode (no password) → 3 scenarios render, guided tour fires

## 7. Share with the boss

Send him:
- The URL
- The login: any password matching `APP_PASSWORD`

He can add it to his phone's home screen: **Share → Add to Home Screen**. Feels
like a real app.

---

## Troubleshooting

**"Module not found" on first request**
- Check `requirements.txt` is at the project root (`homebase-timesheet-app-v2/requirements.txt`)
- All current deps: `flask`, `flask-cors`, `python-dotenv`, `requests`, `openpyxl`, `reportlab`, `gspread`, `google-auth`, `tzdata`

**Login modal won't accept the password**
- Check `APP_PASSWORD` in Vercel dashboard matches what you're typing
- Vercel env-var changes require a redeploy: `vercel --prod`

**Session cookie not persisting**
- `SECRET_KEY` is empty or missing — set it in Vercel dashboard and redeploy

**500 errors on `/api/*`**
- `vercel logs <deployment-url>` shows the Python traceback
- Most common: `HOMEBASE_API_KEY` missing or invalid

**Sheets sync 500**
- `GOOGLE_SERVICE_ACCOUNT_JSON` must be the full JSON content as a single env-var
  string (Vercel preserves newlines in env vars; paste the full file content)

**`/andrew.jpg` 404 on /creator**
- The image file lives at `frontend/andrew.jpg` and is bundled via
  `vercel.json`'s `includeFiles: "**"`. If 404s, redeploy with `vercel --prod`
  to force a fresh bundle.

---

## What v2 includes that v1 didn't (for context)

- Demo Mode with 3 scenarios + 2 guided tours
- Labor Analysis page (`/insights`)
- Clover sales auto-fill (read-only)
- Google Sheets sync
- Creator page (`/creator`)
- Sticky demo-exit banner

v1 stays untouched and continues running on its own Vercel deployment.
