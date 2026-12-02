# AP Checkpoint: deploy on Render

This folder is the complete app: an invoice-processing system where you upload a PDF, watch 8 checks run live, and get
a reasoned decision. There is also a dashboard. Same backend as the Hugging Face "Invoice Desk" Space; only the
page differs (`AP_UI=static_voucher`): its own payment-voucher design, wording and three extra features (register filter, print voucher / draft supplier email, payment-run summary).

## What you need
- A GitHub account (Render deploys from a Git repository).
- A Render account (free): https://render.com.
- Your API keys: `GEMINI_API_KEY`, and optionally `GROQ_API_KEY` as the backup. Several keys per variable are allowed,
  comma-separated. The `.env` file in this folder lists them with empty values: fill it in for local runs. It is
  never pushed to GitHub (`.gitignore` excludes it), so on Render you paste the same values in the dashboard.

## Steps (about 10 minutes, then about 5–8 minutes of build)
1. Unzip this folder on the new machine.
2. Put it on GitHub. With the GitHub CLI (`gh auth login` first):
   ```
   cd ap-checkpoint
   git init -b main && git add . && git commit -m "AP Checkpoint"
   gh repo create ap-checkpoint --private --source . --push
   ```
   Without the CLI: create an empty repo on github.com, then follow its "push an existing repository" commands.
3. On Render: **New → Blueprint**, connect GitHub, and pick the `ap-checkpoint` repo. Render reads `render.yaml`
   (a Docker web service on the free plan).
4. Render asks for the two secret values, `GEMINI_API_KEY` and `GROQ_API_KEY`. Paste your keys and click **Apply**.
5. Wait for the build. The site is at `https://invoice-desk-XXXX.onrender.com` (the service name is in
   `render.yaml`).

## Check it works
- Open the URL, then click **Clean invoice, PO quoted** in the Bill register. It should end **Cleared for payment**, with all 8 boxes stamped.
- Click **PO budget already used up**. It should end **Payment stopped** (the order's budget is used up).
- Then open **Control room**: the payment run, the on-hold queue and the voucher book.

## Good to know (free plan)
- **Keep-alive:** Render's free plan normally sleeps after 15 minutes without visitors. The app now includes a built-in
  keep-alive task that pings its own `/health` endpoint every 10 minutes (`KEEP_ALIVE_INTERVAL=600`, using Render's
  `RENDER_EXTERNAL_URL` automatically). For extra reliability (e.g., to wake the service up after a platform restart),
  also add a GitHub repository variable named `RENDER_URL` (e.g. `https://invoice-desk-xxxx.onrender.com`) under
  **Settings → Secrets and variables → Actions → Variables** so [keep-alive.yml](.github/workflows/keep-alive.yml)
  pings `/health` every 10 minutes from GitHub Actions.
- The database is on the container disk and is reset on every redeploy or restart. **Reset demo data** in Control
  room reseeds it at any time.
- 512 MB RAM and a small CPU: text PDFs take a few seconds; scanned or photo PDFs (OCR) take longer.
- **If no API key is set:** the app still runs. Nothing is confirmed by two readers, so invoices go to review instead
  of being auto-approved.

## Run locally instead
```
pip install -r requirements.txt
set GEMINI_API_KEY=...        (PowerShell: $env:GEMINI_API_KEY="...")
set AP_UI=static_voucher
uvicorn app.main:app --port 8000
```
Or with Docker, using the filled-in `.env`: `docker build -t ap-checkpoint . && docker run -p 8000:8000 --env-file .env -e AP_UI=static_voucher ap-checkpoint`

## Where things are
- `ap/`: the pipeline (8 stages).
- `app/`: the web app and API.
  - `app/static/`: the Invoice Desk page.
  - `app/static_voucher/`: this app's page (`index.html`, `voucher.css`, `copy.js` for wording, `voucher.js` for its extra features).
- `corpus/`: demo invoices and the vendor / PO master data.
- `tests/`: automated tests (`python -m pytest tests`).
- Documents:
  - `APPROACH.md`: how it works.
  - `DATASETS_AND_APPROACHES.md`: datasets and results.
  - `NEXT_STEPS.md`: the plan for further improvements.
