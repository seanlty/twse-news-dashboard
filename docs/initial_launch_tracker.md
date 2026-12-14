# Initial Launch Tracker

This tracker covers deployment of the Railway dashboard and its built-in scheduler.

## Current Target

- Platform: Railway
- Docker entrypoint: `python /app/src/main.py serve`
- Persistent cache mount: Railway Volume mounted at `/data`
- Runtime cache folder: `/data/raw`
- Scheduler: one worker inside the running Railway dashboard service

## Required Production Environment

Set these on Railway:

```text
HOST=0.0.0.0
PORT=<platform-port>
TWSE_DASHBOARD_DATA_ROOT=/data
TWSE_DASHBOARD_RANGE_CACHE_FILE=/data/raw/material_info_2026-06-01_2026-06-27_financial_self_report.json
TWSE_DASHBOARD_MONTHLY_REVENUE_CACHE_FILE=/data/raw/monthly_revenue_latest.json
TWSE_DASHBOARD_FINANCIAL_REPORT_CACHE_FILE=/data/raw/financial_report_latest.json
TWSE_DASHBOARD_FINANCIAL_REPORT_LOOKBACK_DAYS=3
TWSE_DASHBOARD_FINLAB_FINANCIAL_REPORT_CACHE_FILE=/data/raw/finlab_financial_report_inputs.pkl
TWSE_DASHBOARD_FINANCIAL_REPORT_FINLAB_ENABLED=1
TWSE_DASHBOARD_UPDATE_MIN_INTERVAL=300
TWSE_DASHBOARD_UPDATE_TOKEN=<secret-token>
TWSE_DASHBOARD_RECENT_DAYS=7
FINMIND_TOKEN=<secret-token>
```

Set these GitHub Actions secrets for manual updates only.

```text
TWSE_RAILWAY_BASE_URL=https://<railway-domain>
TWSE_RAILWAY_UPDATE_TOKEN=<same-secret-token-as-railway>
```

## Progress Checklist

| Item | Status | Implementation |
| --- | --- | --- |
| Railway Dockerfile | Done | `Dockerfile` uses `WORKDIR /app` and starts `/app/src/main.py serve`. |
| Manual GitHub Actions workflow | Done | `.github/workflows/dashboard-update.yml` calls `/api/admin/update`, `/api/admin/update-monthly-revenue`, and `/api/admin/update-financial-report`. |
| Railway persistent cache path | Done | Production defaults now write to `/data/raw/...`; `TWSE_DASHBOARD_DATA_ROOT` can override the root. |
| Railway Volume mount | Manual | Mount a Railway Volume at `/data` before enabling the scheduler. |
| Initial cache seed | Done | Startup seed copies missing bundled `data/raw/material_info_*.json`, `data/raw/monthly_revenue_latest.json`, and optional `data/raw/financial_report_latest.json` into `/data/raw`. |
| Seed cache tracked by Git | Done | `.gitignore` allows the self-report seed JSON, monthly revenue seed JSON, and optional financial report seed JSON into Git/Docker image. |
| Seed overwrite protection | Done | Startup seed does not overwrite existing `/data/raw` cache files. |
| GitHub secrets | Manual | Add `TWSE_RAILWAY_BASE_URL` and `TWSE_RAILWAY_UPDATE_TOKEN` for manual updates. |
| First live update verification | Todo | Manually run the workflow and confirm all three update endpoints return `ok: true` or cooldown `skipped: true`. |
| Health check | Todo | Confirm `GET /health` returns `ok` on the deployed domain. |
| Data check | Todo | Confirm `/api/news?tab=monthly-revenue` and `/api/news?tab=material-info` return records after deploy. |

## Automatic and manual updates

The single Railway server runs all three updates every 15 minutes from 08:00 through 23:45 Taipei time and once at the following midnight. Check the 65 daily slots in Railway logs using `dashboard_scheduler`. See [deployment notes](deployment.md#railway-scheduler) for restart and override behavior.

GitHub Actions runs **Dashboard manual update** only on manual dispatch. It uses these protected endpoints.

```text
POST /api/admin/update
POST /api/admin/update-monthly-revenue
POST /api/admin/update-financial-report
```

All three manual calls use the same bearer token.

```text
Authorization: Bearer <TWSE_DASHBOARD_UPDATE_TOKEN>
```

## Cache Seed Contract

Bundled repo seed files:

- `data/raw/material_info_2026-06-01_2026-06-27_financial_self_report.json`
- `data/raw/monthly_revenue_latest.json`
- optional `data/raw/financial_report_latest.json`

Runtime target files:

- `/data/raw/material_info_2026-06-01_2026-06-27_financial_self_report.json`
- `/data/raw/monthly_revenue_latest.json`
- `/data/raw/financial_report_latest.json`
- `/data/raw/finlab_financial_report_inputs.pkl` after the first successful FinLab financial-report enrichment

The seed is intentionally one-way and non-destructive:

1. If `/data/raw` is empty, seed files are copied in on startup.
2. If a target file already exists, the app leaves it untouched.
3. Scheduler updates then append/merge into the persistent `/data/raw` cache files.

Disable startup seeding only if needed:

```text
TWSE_DASHBOARD_SEED_CACHE_ON_START=0
```

## Remaining Before First Public Use

1. Commit and push the Dockerfile, workflow, and cache-path changes to the default branch.
2. Configure Railway env vars and mount the `/data` Volume.
3. Configure GitHub Actions secrets.
4. Deploy Railway and confirm `/health`.
5. Run `dashboard-update.yml` manually once.
6. Check `/api/news?tab=material-info`, `/api/news?tab=monthly-revenue`, and `/api/news?tab=financial-report`.
7. Confirm a Railway scheduler round and all three page results in the deployment logs.
