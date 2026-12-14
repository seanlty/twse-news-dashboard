# Deployment Notes

## Update API protection

Production deployments should set `TWSE_DASHBOARD_UPDATE_TOKEN` in the platform environment variables or `.env`.
Do not commit the token to Git.

The update endpoint requires this token by default. For local development only, `--allow-unprotected-local-update` or `TWSE_DASHBOARD_DEV_ALLOW_UNPROTECTED_UPDATE=1` can allow localhost calls without a token. Do not use that setting in production.

The cache update endpoint is:

```text
POST /api/admin/update
```

Call it with a Bearer token:

```powershell
curl -X POST https://your-domain.example/api/admin/update -H "Authorization: Bearer <token>"
```

The same token can also be sent with `X-Update-Token`, but `Authorization: Bearer <token>` is the preferred deployment contract.

## Production server environment

Recommended environment variables:

```text
HOST=0.0.0.0
PORT=<platform-port>
TWSE_DASHBOARD_DATA_ROOT=/data
TWSE_DASHBOARD_RANGE_CACHE_FILE=/data/raw/material_info_2026-06-01_2026-06-27_financial_self_report.json
TWSE_DASHBOARD_MONTHLY_REVENUE_CACHE_FILE=/data/raw/monthly_revenue_latest.json
TWSE_DASHBOARD_FINANCIAL_REPORT_CACHE_FILE=/data/raw/financial_report_latest.json
TWSE_DASHBOARD_FINANCIAL_REPORT_LOOKBACK_DAYS=3
TWSE_DASHBOARD_RECENT_DAYS=7
TWSE_DASHBOARD_UPDATE_MIN_INTERVAL=300
TWSE_DASHBOARD_UPDATE_TOKEN=<secret-token>
FINMIND_TOKEN=<secret-token>
FINLAB_TOKEN=<secret-token>
TWSE_DASHBOARD_FINLAB_CACHE_TTL_SECONDS=86400
TWSE_DASHBOARD_FINLAB_CACHE_FILE=/data/raw/finlab_monthly_revenue_eps_inputs.pkl
TWSE_DASHBOARD_FINLAB_FINANCIAL_REPORT_CACHE_FILE=/data/raw/finlab_financial_report_inputs.pkl
TWSE_DASHBOARD_FINANCIAL_REPORT_FINLAB_ENABLED=1
```

The `serve` command reads these environment variables as defaults:

```powershell
python src/main.py serve
```

## Railway Docker entrypoint

The repository includes a `Dockerfile` for Railway deployment. It sets:

```text
WORKDIR /app
CMD ["python", "/app/src/main.py", "serve"]
```

Keep the HTTP service running continuously with one replica and Serverless sleeping disabled.

## Production deployment TODO

The current stable production direction is:

1. Prepare one enriched cache file before first deploy.
2. Ship or mount that cache file with the production instance.
3. Set `TWSE_DASHBOARD_RANGE_CACHE_FILE` to that cache path.
4. Start the server with `python src/main.py serve`.
5. Confirm the built-in scheduler starts in the Railway deployment logs. Do not configure another cron trigger.
6. Keep `TWSE_DASHBOARD_UPDATE_TOKEN` set and call the update endpoint with `Authorization: Bearer <token>`.
7. Verify all three deployed tabs have data and check the next scheduled round in the service logs.

This avoids an empty first page while the app is waiting for the first live crawl.

## Railway persistent cache

For Railway, mount a Volume at:

```text
/data
```

The app defaults to `/data/raw/...` for production cache files. Keep update endpoints writing to this mounted path instead of repo-relative `./data` or `./cache` paths, because the default service filesystem is stateless and can reset on restart or redeploy.

For material-info/self-report data, the active cache is `/data/raw/material_info_range.json` and the lifecycle metadata file is `/data/raw/material_info_range_meta.json`. On first boot, `python src/main.py serve` promotes an existing legacy `/data/raw/material_info_*.json` file into the active cache when present; otherwise it seeds the active cache from the bundled repo `data/raw` folder. This preserves already-updated volume data while moving the page away from date-stamped seed filenames.

The metadata file records seed/update lifecycle fields such as `seeded_at`, `last_success_at`, `last_error`, `record_count`, and `newest_spoke_at`. The page header should describe source/update state from metadata, not infer freshness from the cache filename.

For financial-report data, the active cache is `/data/raw/financial_report_latest.json` and the lifecycle metadata file is `/data/raw/financial_report_latest_meta.json`. The update endpoint is `POST /api/admin/update-financial-report`; it scans recent MOPS material-information query dates, parses `quarter`, `eps`, `gross_margin_pct`, `operating_margin_pct`, and `non_operating_pct`, then merges/dedupes rows into the active cache. The metadata separates `target_quarter` from `display_quarter`, so the page can keep showing the latest available completed quarter until a newer quarter is detected.

When `FINLAB_TOKEN` is set, the financial-report update also enriches the active cache with single-quarter metrics using FinLab financial-statement line items. The FinLab input cache is `/data/raw/finlab_financial_report_inputs.pkl` by default and can be changed with `TWSE_DASHBOARD_FINLAB_FINANCIAL_REPORT_CACHE_FILE`. The calculation rolls by quarter: Q2 subtracts FinLab Q1 from the MOPS H1 cumulative values, Q3 subtracts FinLab Q1+Q2 from the MOPS Q3 cumulative values, and Q4 subtracts FinLab Q1+Q2+Q3. If FinLab is unavailable, the MOPS cache still updates and the enrichment status is recorded in financial-report metadata.

Seed behavior can be disabled with:

```text
TWSE_DASHBOARD_SEED_CACHE_ON_START=0
```

## Railway scheduler

The existing `serve` process starts one background worker when Railway supplies `RAILWAY_SERVICE_ID`. Local servers default to manual updates. Set `TWSE_DASHBOARD_SCHEDULER_ENABLED=0` to disable scheduling or `1` to enable it explicitly. Offline mode always disables scheduling. Keep a single always-on replica with the persistent volume mounted at `/data`.

The worker runs on Taipei quarter hours from 08:00 through 23:45, plus the following midnight (65 rounds daily, weekends included). It calls the material information, monthly revenue summary and financial report update methods directly, in order. Each update takes the same process lock as its HTTP counterpart. Ordinary reads remain available. A failed page does not block the following pages, and the existing material cooldown still applies.

Each attempted round records its slot, finish time and page results in `/data/raw/dashboard_scheduler.json` after all three calls. On restart or an overrun the worker considers only the current quarter hour, without replaying older slots. The last round can start during the 00:00 minute. From 00:01 until 08:00 the worker waits. The next scheduled time stays aligned to the clock even when a crawl takes several minutes.

Filter Railway deployment logs for `dashboard_scheduler` to see startup, slot, per-page outcome and completion. Outcomes include `success`, `partial`, `cooldown` and `failed`. An interrupted round may be retried on restart during the same slot. The state file is separate from the three cache metadata files.

## Manual updates on GitHub Actions

Run **Dashboard manual update** at any time using `workflow_dispatch`. The workflow has no schedule. It calls the following protected Railway endpoints in order.

- `POST /api/admin/update`
- `POST /api/admin/update-monthly-revenue`
- `POST /api/admin/update-financial-report`

Repository Actions secrets:

| Target | Base URL secret | Update token secret |
| --- | --- | --- |
| Railway | `TWSE_RAILWAY_BASE_URL` | `TWSE_RAILWAY_UPDATE_TOKEN` |

The GitHub secret `TWSE_RAILWAY_UPDATE_TOKEN` must match the Railway environment variable `TWSE_DASHBOARD_UPDATE_TOKEN`. Legacy Zeabur secrets are no longer referenced by this workflow. Keep credentials out of this repository and workflow logs.

All three Railway update endpoints are attempted even if one fails. The job summary shows each HTTP status and outcome; raw API response bodies are not printed. A 200 response must also contain `ok: true` to count as successful. Degraded source results are reported as warnings.

### Material-information resilience and diagnostics

The material-information updater queries the listed and OTC markets independently. Each market has a 75-second request budget; connection/read failures and HTTP 429/500/502/503/504 receive at most one retry, with a two-second delay. Two consecutive detail failures defer the remaining details until the next update. Request timeouts shrink as the budget is consumed; this is a request-start budget, not a hard process deadline.

Complete announcement details are reused for one hour when company, announcement date/time, title, and sequence still match. New or changed announcements are fetched first; unchanged details are refreshed after one hour to catch corrections to the body. Historical cached records are retained without reclassifying the entire archive on every update.

Successful records are atomically merged into the existing cache even if the other market or some details fail. Such responses have `degraded: true`, and the page shows `部分更新`; the last complete-update timestamp does not advance. If neither market's list is available, the endpoint fails and leaves the cache file unchanged. Failed or deferred details are retried on a later update. The normal five-minute cooldown also applies to partial updates.

Actions logs include only numeric detail counts (`fetched_details`, `reused_details`, `pending_details`), HTTP status, and outcome. They never print full response bodies or credentials. Market metadata stores error types rather than upstream exception text.

For a low-volume network comparison, manually run **MOPS connectivity diagnostic**. It sends the same credential-free list query once per market, with a 20-second timeout, and reports status, duration, and whether the expected form was returned. It does not fetch announcement details or write dashboard data. A successful diagnostic workflow means the probe ran; inspect its JSON results to determine whether MOPS responded successfully.

## Monthly Revenue Scheduler Memo

When enabling the monthly revenue tab in production, keep the update flow separate from material information, self-profit, and financial report crawlers.

The monthly revenue cache update endpoint is `POST /api/admin/update-monthly-revenue` and uses the same `Authorization: Bearer <TWSE_DASHBOARD_UPDATE_TOKEN>` contract.

Monthly revenue scheduler direction:

1. The Railway worker runs this update every 15 minutes during `08:00-24:00 Asia/Taipei`, including the following day's `00:00` final round.
2. Each scheduled call dynamically targets the previous calendar month as the revenue month. For example, calls during July 2026 target `2026/06` monthly revenue.
3. First fetch MOPS `t21sc04_ifrs` monthly revenue summary for both `sii` and `otc`.
4. If `sii` fails, use TWSE OpenAPI `https://openapi.twse.com.tw/v1/opendata/t187ap05_L` as the listed-company fallback.
5. If `otc` fails, use TPEX OpenAPI `https://www.tpex.org.tw/openapi/v1/mopsfin_t187ap05_O` as the OTC-company fallback.
6. Append only new or changed rows to the monthly revenue cache. Use crawler `detected_at` as the data-observed timestamp.
7. Do not use official `出表日期` as the row data time. Keep `出表日期` only as a source field.
8. Write monthly revenue lifecycle metadata to `/data/raw/monthly_revenue_latest_meta.json`.
9. If a fallback also fails, keep the previous cache for that market and record the market failure in both the monthly revenue update response and metadata.
10. The page reads the multi-period cache but displays only the newest available revenue month. Before the new month appears, it keeps showing the prior month; after any new-month row appears, it switches to that month only.
11. When `FINLAB_TOKEN` is set, the monthly revenue update enriches the newest displayed month with `EPS(估)`, `前季EPS`, and `EPS季增率(估)` using FinLab monthly revenue, previous-quarter EPS, previous-quarter capital, previous-quarter net margin, and `company_basic_info:普通股每股面額`. The par-value field replaces the old fixed NT$10 multiplier so split or non-NT$10 par-value stocks are adjusted correctly. FinLab input data is cached for `TWSE_DASHBOARD_FINLAB_CACHE_TTL_SECONDS`, defaulting to one day.
12. If FinLab refresh fails, the updater can use its existing FinLab cache. When FinLab inputs are incomplete, the updater uses the matching financial report's single-quarter EPS and revenue to scale EPS by projected quarter revenue. The monthly update records how many companies used the financial-report estimate.
13. Set `FINMIND_TOKEN` or `FINMIND_API_TOKEN` in the production environment so the page can use FinMind `TaiwanStockTradingDate` for the latest completed market-close date. If FinMind is unavailable, the page falls back to weekday-based close detection.

Source role notes:

- `t21sc04_ifrs`: primary source for listed plus OTC monthly revenue. It supports market/month selection and is better for complete market coverage.
- `t187ap05_L`: fallback or cross-check source for listed companies only. It is fast and JSON-shaped, but it cannot replace `t21sc04_ifrs` for full listed plus OTC coverage by itself.
- `mopsfin_t187ap05_O`: fallback or cross-check source for OTC companies from TPEX OpenAPI. It completes the listed plus OTC fallback plan, but MOPS remains the primary source when available.
- `TaiwanStockTradingDate`: FinMind trading-calendar source used only to classify monthly revenue rows into `市場未反映` versus `歷史公告`. The row timestamp remains crawler `detected_at`.

## Financial Report Scheduler Memo

The financial report cache update endpoint is `POST /api/admin/update-financial-report` and uses the same `Authorization: Bearer <TWSE_DASHBOARD_UPDATE_TOKEN>` contract.

Financial report scheduler direction:

1. The Railway worker runs this update every 15 minutes in the same `08:00-24:00 Asia/Taipei` monitoring window as the other update endpoints, including the following day's `00:00` final round.
2. By default the target quarter is the previous completed calendar quarter. For example, calls during June 2026 target `2026Q1`; calls during July 2026 target `2026Q2`.
3. The endpoint scans recent MOPS material-information query dates. Default lookback is `3` days and can be changed with `TWSE_DASHBOARD_FINANCIAL_REPORT_LOOKBACK_DAYS` or `?lookback_days=7`.
4. MOPS query dates can include rows from adjacent announcement dates, so the updater filters by actual `spoke_date_roc` and de-duplicates by company/date/time/quarter/subject.
5. Manual backfills can pass `target_quarter=2026Q1&lookback_days=14` to the endpoint, but keep request frequency low when widening the lookback.
6. If all query dates fail, the endpoint keeps the previous cache and records `last_failed_at` / `last_error` in `/data/raw/financial_report_latest_meta.json`.
7. If FinLab enrichment succeeds, the endpoint writes single-quarter `EPS`, gross margin, operating margin, non-operating percentage, and previous-quarter comparison fields into `/data/raw/financial_report_latest.json`. If enrichment fails, the endpoint keeps the MOPS records and records the FinLab status in metadata.

## Cache before first deploy

Before deploying, make sure the demo/range cache has derived EPS fields written to disk:

```powershell
python src/main.py enrich-cache data/raw/material_info_2026-06-01_2026-06-27.json --recompute-eps
```

This keeps the page from opening empty while waiting for the first live update.

The initial deployment seed should include:

- a self-reported EPS/material-info range cache, for example `data/raw/material_info_2026-06-01_2026-06-27_financial_self_report.json`
- `data/raw/monthly_revenue_latest.json`
- `data/raw/monthly_revenue_latest_meta.json` is generated on first boot if it is not bundled yet.
- optional `data/raw/financial_report_latest.json`; `data/raw/financial_report_latest_meta.json` is generated on first boot if it is not bundled yet.

At runtime the material-info seed is copied/promoted into `/data/raw/material_info_range.json`; the original dated seed filename is not used as the long-lived active cache identity.
Monthly revenue keeps `/data/raw/monthly_revenue_latest.json` as its long-lived active cache identity and stores lifecycle state in `/data/raw/monthly_revenue_latest_meta.json`.
Financial report keeps `/data/raw/financial_report_latest.json` as its long-lived active cache identity and stores lifecycle state in `/data/raw/financial_report_latest_meta.json`.
Financial-report FinLab line-item inputs are cached separately at `/data/raw/finlab_financial_report_inputs.pkl`.

After Zeabur Volume is mounted at `/data`, these seed files should exist under `/data/raw` after first boot.
