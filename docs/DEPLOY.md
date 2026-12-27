# Deploying RangeIQ

Recommended host: **Render** (simple Docker builds, automatic HTTPS, persistent disk for SQLite, minimal ops overhead for an early consumer tool). Railway and Fly.io work identically with the same Dockerfiles.

---

## 1. Required environment variables

| Variable | Required? | Purpose | Example |
|---|---|---|---|
| `FRONTEND_ORIGIN` | **Yes (prod)** | Comma-separated allowed CORS origins | `https://rangeiq.example.com` |
| `OPENWEATHER_API_KEY` | Recommended | Live temperature & wind (falls back to seasonal avg with a visible UI warning if unset) | *(secret)* |
| `OSRM_BASE_URL` | Optional | Routing API base URL (defaults to public demo OSRM; self-host for high traffic) | `http://router.project-osrm.org/route/v1/driving` |
| `ELEVATION_API_URL` | Optional | Primary Open-Elevation-compatible endpoint | `https://api.open-elevation.com/api/v1/lookup` |
| `ELEVATION_BACKUP_URL` | Optional | Backup Open-Elevation-compatible endpoint tried if primary fails | *(empty)* |
| `DATABASE_URL` | Optional | SQLite path (or Postgres URI). Keep outside `/workspace/backend/data` in Docker! | `sqlite:////workspace/db/rangeiq.db` |
| `SCAN_RETENTION_DAYS` | Optional | Days to retain stored trip scans/coordinates before startup purge (default `30`) | `30` |
| `LOG_LEVEL` | Optional | Logging verbosity (`INFO` default) | `INFO` |
| `LOG_FORMAT` | Optional | `json` (default for log aggregators) or `text` | `json` |

Templates live at [`.env.example`](../.env.example) (Docker Compose) and [`backend/.env.example`](../backend/.env.example) (local Python dev).

---

## 2. Local Docker Compose

```bash
cp .env.example .env          # optionally add OPENWEATHER_API_KEY
docker compose up --build
```

- Frontend (nginx): `http://localhost:8080` (proxies `/api/` → internal `backend:8000`)
- Backend (FastAPI): internal Docker network only (`expose: ["8000"]`); access via `http://localhost:8080/api/...`
- Healthcheck: `GET http://localhost:8080/api/health` (also aliased at `/api/v1/health`)
- Persistent volume `rangeiq_db` mounts at `/workspace/db` so container rebuilds pick up updated `ev_models_seed.csv` and `calibrated_params.json` cleanly.

---

## 3. Deploy to Render

1. **Backend Web Service (Docker)**
   - Repo root context, Dockerfile path: `backend/Dockerfile`
   - Health Check Path: `/api/health`
   - Persistent Disk: mount at `/workspace/db` (1 GB is plenty for SQLite + route cache)
   - Env vars:
     - `DATABASE_URL=sqlite:////workspace/db/rangeiq.db`
     - `FRONTEND_ORIGIN=https://<your-frontend-domain>`
     - `OPENWEATHER_API_KEY=<secret>`
     - `LOG_FORMAT=json`
2. **Frontend Static Site (or Docker)**
   - Simplest option: Render Static Site with Root Directory `frontend`, Build Command `npm ci && npm run build`, Publish Directory `dist`, and a rewrite rule `/api/*` → `https://<your-backend-service>.onrender.com/api/*` (plus `/*` → `/index.html` for SPA routes).
   - Alternative: Docker Web Service using `frontend/Dockerfile` (update `proxy_pass` in `frontend/nginx.conf` to your backend internal URL).
3. **Post-deploy smoke check**
   - `curl https://<backend>/api/health` → confirm `database_ok: true`, `model_ready: true`, `model_stale: false`.
   - Load `/` on a 375px mobile viewport, run a Pune → Mumbai check, confirm `/results/:scanId` opens in a fresh incognito tab.

---

## 4. Production notes

- Public OSRM and Open-Elevation demo instances have usage limits and occasional 503 outages (e.g. observed on Open-Elevation during Step 6). RangeIQ retries and falls back gracefully with visible warnings, but consider self-hosting OSRM or adding a commercial/backup elevation API before heavy marketing traffic.
- Never commit `.env` or put `OPENWEATHER_API_KEY` into `frontend/` (it must stay server-side only).
