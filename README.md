# FixMyShift

**AI-powered workforce analytics for restaurant operations.**  
Live at [fixmyshift.vercel.app](https://fixmyshift.vercel.app)

FixMyShift connects to [Homebase](https://joinhomebase.com) (scheduling & timecards) and [Clover](https://clover.com) (point-of-sale) to give restaurant managers a real-time view of labor costs, flag unclosed shifts before they become payroll errors, and surface day-of-week staffing patterns — all from a single password-protected dashboard.

Built to solve a real problem: manually reconciling Homebase exports against Clover sales data every pay period was taking ~45 minutes. FixMyShift cuts it to under 5.

---

## Features

### Pay Period Dashboard
- Semi-monthly period selector (1st–15th, 16th–end of month) with custom date range support
- FOH / BOH labor split with hours and estimated wages per employee
- Grand total with % breakdown
- Excel and PDF export with branded styling

### Open Shift Detector
- Flags employees who clocked in but never clocked out
- Prevents phantom hours from inflating payroll

### Clover Sales Integration
- One-click auto-fill pulls net sales directly from the Clover API
- Per-day sales overlay in the Labor Snapshot view
- Graceful fallback to manual entry when Clover is not configured
- 5-minute in-process cache to avoid redundant API calls

### Google Sheets Sync
- Pushes the current pay period report to a Google Sheet with one click
- Useful for sharing with ownership or feeding downstream accounting workflows

### Insights Page
- Day-of-week labor pattern detection across the full pay period
- Per-day breakdown: total hours, FOH/BOH split, employee count, open shifts
- Sales-to-labor ratio when Clover data is available
- Designed to surface staffing outliers (unusually high labor on a slow day, etc.)

### Security
- Session-based authentication with a 60-day persistent cookie
- `APP_PASSWORD` environment variable gates the dashboard — no accounts database needed
- All secrets loaded from environment variables; nothing hardcoded
- HTTPS-only session cookies in production (Vercel sets `VERCEL=1` automatically)

---

## Tech Stack

| Layer | Technology |
|-------|-----------|
| Backend | Python 3.11 · Flask · flask-cors · python-dotenv |
| Deployment | Vercel (serverless, `@vercel/python`) |
| Frontend | Vanilla JS / HTML / CSS — no framework, no build step |
| Homebase | REST API — timecards, employees, locations |
| Clover | REST API — orders, net sales by date range |
| Google Sheets | gspread + Google Service Account OAuth |
| Excel export | openpyxl |
| PDF export | ReportLab |
| Auth | Flask session cookies |

---

## Project Structure

```
fixmyshift/
├── app.py                  # Flask app — all routes and auth
├── homebase_client.py      # Homebase API wrapper
├── clover_client.py        # Clover REST client (read-only, cached)
├── sheets_export.py        # Google Sheets push
├── excel_export.py         # .xlsx report builder
├── pdf_export.py           # PDF report builder
├── daily_insights.py       # Per-day aggregation for Insights page
├── report.py               # Core pay period report logic
├── pay_period.py           # Semi-monthly period math
├── classifier.py           # FOH/BOH/wage classifier (reads roles.json)
├── rounding.py             # Quarter-hour rounding
├── roles.json              # Employee role and wage configuration
├── requirements.txt
├── vercel.json             # Vercel build config
├── frontend/
│   ├── index.html          # Single-page app shell (dashboard + insights + creator)
│   └── andrew.jpg          # Creator page photo
└── api/
    └── index.py            # Vercel entrypoint (re-exports Flask app)
```

---

## Local Setup

**Requirements:** Python 3.11+

```bash
git clone https://github.com/bybinator/fixmyshift.git
cd fixmyshift
pip install -r requirements.txt
cp .env.example .env
# Edit .env and fill in your Homebase API key and a SECRET_KEY
python app.py
```

Open [http://localhost:5000](http://localhost:5000). Leave `APP_PASSWORD` blank in `.env` to skip the login screen during local development.

### roles.json

`roles.json` maps employee first names to their house (FOH/BOH) and role, and sets wage rates for pay calculations. The file in this repo uses placeholder names. For your own restaurant, replace the `classifications` object with your actual staff list:

```json
{
  "wage_rates": { "FOH": 18.00, "BOH": 20.00, "Manager": 22.00, "Unclassified": 18.00 },
  "inactive": [],
  "classifications": {
    "Alice": { "house": "FOH", "role": "Server" }
  }
}
```

---

## Deploying to Vercel

```bash
npm i -g vercel
vercel login
cd fixmyshift
vercel --prod
```

Set the following environment variables in **Vercel → Settings → Environment Variables**:

| Variable | Required | Description |
|----------|----------|-------------|
| `HOMEBASE_API_KEY` | Yes | Homebase API key |
| `HOMEBASE_LOCATION_ID` | Yes | Your location UUID from Homebase |
| `SECRET_KEY` | Yes | Flask session signing key (`python -c "import secrets; print(secrets.token_hex(32))"`) |
| `APP_PASSWORD` | Yes | Dashboard login password |
| `GOOGLE_SHEET_ID` | Optional | Sheet ID for Sync to Sheets |
| `GOOGLE_SERVICE_ACCOUNT_JSON` | Optional | Full service-account JSON (paste as a single string) |
| `CLOVER_BASE_URL` | Optional | `https://api.clover.com` |
| `CLOVER_MERCHANT_ID` | Optional | Your Clover merchant ID |
| `CLOVER_API_TOKEN` | Optional | Clover API token (read-only scopes) |

See `.env.example` for the full reference.

---

## Background

I built FixMyShift while working as an assistant manager at a Korean BBQ restaurant. Every pay period involved:

1. Exporting Homebase timecards to a spreadsheet
2. Manually cross-referencing against Clover sales to catch labor percentage outliers
3. Hunting down employees who forgot to clock out (and whose shifts were still "open")
4. Copying totals into a separate payroll sheet

FixMyShift automates all four steps. It reads directly from the Homebase and Clover APIs, flags open shifts in real time, and lets you export a clean pay-period report in one click.

The Insights page grew out of noticing that the raw data had patterns nobody was looking at — Friday dinner consistently ran high labor-to-sales ratios, certain employees regularly forgot to clock out on Sundays, etc. Surfacing those patterns automatically is what turned this from a time-saving tool into something that actually changed how we staff.

---

## Author

Built by Andrew Bybee · [fixmyshift.vercel.app/creator](https://fixmyshift.vercel.app/creator)
