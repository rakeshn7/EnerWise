# EnerWise Security & Deployment Guide

This document summarizes the security controls verified across **EnerWise** and the mandatory hardening steps for production deployment.

## 1. Implemented Application Security Controls

1. **Authentication & Password Policy**:
   - Passwords hashed with `bcrypt` (`core/security.py`).
   - Account registration requires passwords of 8–128 characters containing at least one uppercase letter, one lowercase letter, and one digit (`validate_password_strength`).
   - Uniform `401` login failure responses across invalid credentials, missing accounts, and deactivated users prevent account enumeration.
   - Server-side brute-force protection locks repeated failed login attempts (`429 Too Many Requests` + `Retry-After: 60`) via `LoginBruteForceGuard`.
2. **JWT Claims, Refresh Tokens, and Revocation**:
   - Every access token (`type="access"`) and refresh token (`type="refresh"`) includes an issuer (`iss="enerwise-api"`), expiration (`exp`), subject (`sub`), and unique token ID (`jti`).
   - `POST /api/auth/logout` revokes the caller's active `jti` (and optional refresh token `jti`) in the `revoked_tokens` table so logged-out JWTs cannot be reused.
   - `POST /api/auth/refresh` issues short-lived access tokens cleanly from valid, non-revoked refresh tokens.
3. **Role-Based Access Control (RBAC) & Object Ownership (IDOR Prevention)**:
   - Supported roles: `admin`, `facility_manager`, and `viewer` (`app/api/deps.py`).
   - Self-registration always assigns `facility_manager`; role modifications are restricted to `admin` endpoints (`/api/admin/users`, `/api/admin/users/{id}/role`, `/api/admin/security-logs`).
   - Centralized `authorize_building_access` checks enforce:
     - `admin`: full read/write access across facilities.
     - `facility_manager`: read access on own + shared demo facilities (`is_shared_demo`), write/delete access restricted strictly to owned facilities (blocking cross-user IDOR attempts with `403`).
     - `viewer`: read-only access on owned/shared-demo facilities; all create/update/delete/control/training endpoints return `403`.
4. **Rate Limiting, Concurrency Protection & Safe File/Path Handling**:
   - Rate limiters protect compute-heavy endpoints (`/api/forecast/generate`, `/api/optimization/run`, `/api/verification/run`, `/api/simulation/start`, `/api/reports/{id}`, `/api/rl/train`, `/api/rl/evaluate`).
   - `rl_job_guard` prevents concurrent RL training/evaluation runs per building (`429`).
   - CSV schema validation upload (`POST /api/integrations/datasets/validate`) rejects directory traversal (`..`, `/`, `\`), null bytes, non-`.csv` extensions, and payloads exceeding 2 MB (`413`).
   - RL model file helpers (`get_model_path`, `get_metadata_path`) validate positive integer IDs and canonicalize paths strictly inside the configured `RL_MODELS_DIR`.
5. **Transport, Middleware & Audit Logging**:
   - FastAPI HTTP middleware limits request payloads to 2 MB (`413`), sets security headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy`, `Permissions-Policy`, `Content-Security-Policy`, and conditional `Strict-Transport-Security` under `APP_ENV=production` HTTPS).
   - CORS explicitly restricts allowed methods (`GET`, `POST`, `PUT`, `DELETE`, `OPTIONS`) and headers (`Authorization`, `Content-Type`) to configured `CORS_ORIGINS`.
   - Unhandled internal server errors return generic `500` JSON without exposing stack traces, credentials, or filesystem paths.
   - Security-relevant events (`login_failed`, `rate_limit`, `unauthorized_access`, `permission_denied`, `token_revoked`, `role_updated`, `invalid_upload_rejected`) are written to `security_audit_logs` and structured logs without storing secrets or tokens.

## 2. Production Deployment Checklist

- **Secrets Management**: Set a unique cryptographically strong `JWT_SECRET_KEY` (at least 32 characters; enforced at startup by `get_settings()` when `APP_ENV=production`), database password, and API keys via environment variables or a secret manager; never commit `.env` files with production credentials.
- **Short-Lived Tokens**: Reduce `JWT_ACCESS_TOKEN_EXPIRE_MINUTES` from the local convenience default (`720`) to `15`–`60` minutes in production and rely on `POST /api/auth/refresh` for session renewal.
- **Database & Migrations**: Run PostgreSQL / TimescaleDB instead of SQLite in multi-worker production deployments and apply `alembic upgrade head`.
- **Disable Demo Seed & Debug Mode**: Set `ENABLE_DEMO_SEED=false` and `APP_ENV=production` in production environments. Startup validates non-default `JWT_SECRET_KEY` and rejects wildcard `*` `CORS_ORIGINS`.
- **HTTPS, Reverse Proxy & Security Headers**: Serve both frontend and backend behind a TLS-terminating reverse proxy (Nginx, Caddy, Envoy, or cloud ALB). Run Uvicorn with `--proxy-headers --forwarded-allow-ips="<proxy-ip>"` so `request.url.scheme == "https"` activates `Strict-Transport-Security: max-age=31536000; includeSubDomains`.
- **Frontend vs API Content-Security-Policy (CSP)**:
  - API responses (`/api/...`) intentionally use strict `default-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'self'` (while `/docs` and `/redoc` permit Swagger assets from `cdn.jsdelivr.net` / `fastapi.tiangolo.com`).
  - When serving the Vite SPA HTML (`frontend/dist`) from a reverse proxy, apply a compatible frontend CSP that avoids `'unsafe-inline'` scripts while permitting Recharts SVG inline styles and Inter fonts:
    `default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; img-src 'self' data:; connect-src 'self' https://api.yourdomain.example; frame-ancestors 'none'; object-src 'none'; base-uri 'self'`
- **Browser Token Storage Note**: Local development stores short-lived bearer tokens in `localStorage` for Vite dev proxy compatibility (`VITE_API_BASE_URL=/api`). For single-origin public internet deployments behind HTTPS, transition access/refresh tokens to `HttpOnly; Secure; SameSite=Lax` cookies with CSRF protection.
- **Routine Dependency Audits**: Run `pip-audit` (backend) and `npm audit` (frontend) on every release build.
