# AyurPramana — Deployment Guide

This guide covers containerized backend deployment ([`backend/Dockerfile`](../backend/Dockerfile), [`backend/.dockerignore`](../backend/.dockerignore)) and static frontend deployment (`frontend/`).

> **Honest Runtime & Verification Notice:**
> - **Docker CLI is not installed on the local development machine** (`docker: command not found`), so local `docker build` / `docker run` and cloud deployment have **not** been executed or verified yet. A `Dockerfile` alone is not proof of deployment.
> - Deploying the application without an approved starter corpus, active G0/G5 safety rules, and a live `AyurParam` endpoint (`MODEL_PROVIDER=ayurparam_http`) results in intentional fail-closed **HTTP `503 NOT_CONFIGURED`** responses on `POST /api/v1/vidyarthi/qa`.

---

## 1. Architecture Overview

- **Frontend (`frontend/`):** Static React + TypeScript + Vite bundle (`npm run build` → `frontend/dist/`). Deployable to **Vercel**, **Netlify**, or **Cloudflare Pages**.
- **Backend (`backend/`):** Python 3.12 FastAPI + Uvicorn ([`backend/Dockerfile`](../backend/Dockerfile), non-root `appuser`, `HEALTHCHECK` on `/api/v1/health`). Deployable to **Render**, **Railway**, **Fly.io**, or **Hugging Face Spaces (Docker)**.
- **AyurParam-2.9B Inference:** Requires an external GPU-hosted OpenAI-compatible HTTPS endpoint (`MODEL_PROVIDER=ayurparam_http`, `MODEL_ENDPOINT_URL=https://...`, `MODEL_API_KEY=...`). Free CPU-only tiers cannot run 2.9B `float32` inference. Verify Hugging Face gated-access terms (`bharatgenai/AyurParam`) before public hosted deployment.

---

## 2. Backend Docker Build & Local Verification (When Docker Is Available)

```powershell
docker build -f backend/Dockerfile -t ayurpramana-backend backend/
docker run --rm -p 8000:8000 `
  -e ENVIRONMENT=production `
  -e CORS_ORIGINS="https://your-frontend.example.com" `
  ayurpramana-backend
```

Verify health: `GET http://127.0.0.1:8000/api/v1/health` → `200 OK`.

---

## 3. SQLite Persistence Strategy

- Configure `DATABASE_PATH=/app/data/ayurpramana.db` and mount a **persistent volume** at `/app/data` so SQLite data and pre-migration `.bak` backups survive container restarts.
- **Never** commit `backend/data/*.db*`, `*.bak*`, or `.env` files into Git or Docker images (`backend/.dockerignore` excludes `data/*.db*`, `data/*.bak*`, `.env`, `.env.*`, `tests/`, and `corpus/`).

---

## 4. Environment Configuration References

See [`backend/.env.example`](../backend/.env.example) and [`frontend/.env.example`](../frontend/.env.example).

### Backend (Production)
- `ENVIRONMENT=production`
- `CORS_ORIGINS=https://<your-frontend-domain>`
- `DATABASE_PATH=/app/data/ayurpramana.db`
- `MODEL_PROVIDER=ayurparam_http` *(default `mock` for local/CI tests only)*
- `MODEL_ID=bharatgenai/AyurParam`
- `MODEL_ENDPOINT_URL=https://<your-gpu-endpoint>/v1`
- `MODEL_API_KEY=<secret-bearer-token>` *(platform secret manager only; never committed)*
- `EMBEDDING_PROVIDER=disabled` *(or `http` with `EMBEDDING_ENDPOINT_URL`, `EMBEDDING_MODEL_ID`, `EMBEDDING_DIMENSION`)*

### Frontend (Production)
- `VITE_API_BASE_URL=https://<your-backend-domain>`
