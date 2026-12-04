# KitchenVerse

Multi-portal Cloud Kitchen & Food Delivery platform (`Multiple Kitchens. One Destination.`) with a React + TypeScript frontend, FastAPI + SQLAlchemy + PostgreSQL backend, real-time WebSocket order/inventory sync, OpenStreetMap Nominatim + Leaflet geospatial intelligence, and ML demand forecasting.

## Architecture & Repository Layout

```text
KitchenVerse/
├── src/                  # Vite + React 18 + TypeScript + Tailwind frontend (repo root)
│   ├── components/       # Location pickers, Demand Center map, FSSAI modal viewer, shared UI
│   ├── context/          # Auth, Cart, Realtime WebSocket, and Toast notification providers
│   ├── pages/            # Customer, Kitchen Owner, and Admin portals
│   └── services/         # Typed API clients targeting /api/v1/*
├── backend/              # FastAPI backend application
│   ├── alembic/          # Idempotent PostgreSQL & SQLite database migrations
│   └── app/              # API routes, SQLAlchemy models, services, core config/security
├── ml/                   # Demand forecasting training & algorithm comparison pipeline
├── tests/                # Backend, ML, and E2E test suites
├── vercel.json           # Vercel SPA routing + /api/:path*, /uploads/:path* proxy rewrites
├── render.yaml           # Render backend build & startup configuration
└── .env.example          # Environment variable template
```

## Key Features

- **Customer Portal**: Geolocation & address-pinned kitchen discovery, dynamic distance-based delivery pricing, cart & promotion code validation, live order tracking, and reviews.
- **Kitchen Owner Portal**: Live order queue (`ACCEPT` / `REJECT` / `PREPARING` / `READY` / `DELIVERED`), recipe-linked atomic inventory deduction, per-kitchen case-insensitive ingredient management, restocking recommendations, wastage analytics, and FSSAI license management.
- **Admin Portal**: Kitchen & FSSAI license verification (authenticated blob streaming with modal preview/download), user & order governance, audit logs, promotions, and ML Demand Predictions + Demand Center Coverage Map.
- **Resilient Production Storage & Maps**:
  - Uploaded menu images (`/uploads/menu_images/*`) and FSSAI license documents (`/api/v1/kitchen/license/document/{id}`) are persisted in PostgreSQL (`stored_assets`) so ephemeral container restarts never break media or license viewing.
  - OpenStreetMap Nominatim geocoding & Leaflet map rendering work automatically without requiring a paid `VITE_GOOGLE_MAPS_API_KEY`.
- **ML Demand Forecasting**: Random Forest Regressor selected from chronological benchmarking (`ml/compare_algorithms.py`) across Random Forest, XGBoost, Gradient Boosting, Ridge Linear Regression, and Time-Series baseline, paired with strict real-DB isolation for kitchen operational forecasting.

## Local Development Setup

### 1. Environment Configuration

Copy `.env.example` to `.env` (and/or `backend/.env` as needed) and configure your local credentials:

```bash
cp .env.example .env
```

Important environment variables (see `.env.example` for full list):
- `DATABASE_URL` — PostgreSQL (or SQLite for local dev) connection string
- `SECRET_KEY` — JWT signing secret
- `CORS_ORIGINS` — Comma-separated allowed frontend origins
- `FRONTEND_URL` — Frontend base URL used in verification and password-reset links (e.g. `https://kitchen-verse-pi.vercel.app`)
- `EMAIL_PROVIDER` — `console`, `smtp`, `resend`, or `sendgrid`
- `RESEND_API_KEY` — Optional HTTPS Resend API key (recommended on hosts like Render free tier that block outbound SMTP ports)
- `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_FROM` — SMTP delivery configuration
- `VITE_API_URL` — Optional API origin for local dev; leave unset/empty in Vercel Production to use same-origin `/api/:path*` proxy rewrites
- `VITE_GOOGLE_MAPS_API_KEY` / `GOOGLE_MAPS_API_KEY` — Optional; OpenStreetMap Nominatim + Leaflet are used automatically as fallback

### 2. Backend Setup (FastAPI + Alembic + ML Model)

```powershell
# Create and activate virtual environment (Windows PowerShell)
python -m venv backend\venv
backend\venv\Scripts\Activate.ps1

# Install Python dependencies
pip install -r backend/requirements.txt

# Train / generate ML demand forecasting artifact (if not already present)
python ml/train_demand_forecast.py --model random_forest

# Run database migrations from repo root
alembic -c backend/alembic.ini upgrade head

# Start FastAPI backend
uvicorn backend.app.main:app --reload --port 8000
```

### 3. Frontend Setup (Vite + React + TypeScript)

```powershell
npm install
npm run dev
```

Frontend dev server proxies `/api`, `/ws`, and `/uploads` to `http://localhost:8000` via `vite.config.js`.

## Verification Commands

```powershell
# Frontend typecheck and production build
npm run typecheck
npm run build

# Backend test suite
backend\venv\Scripts\pytest.exe tests/backend -v
```

## Production Deployment

- **Frontend (Vercel)**: Deploys the root Vite app using `vercel.json`. Keep `VITE_API_URL` unset in Vercel Production so API and upload requests route through `/api/:path*` and `/uploads/:path*` same-origin rewrites to Render, and SPA routes fall back to `/`.
- **Backend (Render)**: Configured via `render.yaml`. Build step installs dependencies, builds the `random_forest` forecasting artifact, and executes idempotent migrations (`alembic -c backend/alembic.ini upgrade head`) before starting Uvicorn.
