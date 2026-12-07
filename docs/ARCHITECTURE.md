# Architecture

*([Versión en español](ARQUITECTURA.md))*

Postmortem.ai turns logs, stack traces or a free-form description into a structured postmortem. This document explains the flow, what data leaves the server, and where the trust boundaries are.

## Analysis flow

```
Browser ──POST /api/analyze──▶ Flask
  (X-Client-Id)                  │
                                  ├─ Phase 1 · Local filter
                                  │    Sets aside INFO/DEBUG, hashes, UUIDs and addresses for triage
                                  │    and caching (the model receives the text without this filter).
                                  │    If there is no incident signal, returns without calling the AI.
                                  │
                                  ├─ Phase 2 · Similarity cache (isolated per browser)
                                  │    Exact hash or Jaccard similarity ≥ 0.70 over keywords,
                                  │    only across the previous analyses of the same X-Client-Id.
                                  │
                                  └─ Phase 3 · Language model
                                       Groq (GPT-OSS 120B) as primary,
                                       Anthropic Claude as fallback if Groq fails.
                                  │
                                  ▼
                       Postmortem JSON ─▶ database ─▶ { id, postmortem }
```

The result has a fixed schema: title, severity (P0–P4), summary, typed timeline, root cause, impact, actions taken, follow-up tasks, lessons and monitoring recommendations. The UI and the exporters (PDF and Markdown) consume the same JSON.

## Components

| Layer | Location | Responsibility |
|------|-------|-----------------|
| Frontend | `frontend/` (React 18, Vite, Tailwind, i18next) | Log input, result, history, dashboard. English and Spanish. |
| API | `backend/app.py`, `backend/routes/` | Analysis, history, export, statistics. Per-IP rate limiting. |
| Pipeline | `backend/services/` | Local filter, cache, LLM providers, PDF and Markdown generation. |
| Persistence | `backend/models/postmortem.py` | PostgreSQL in production, SQLite locally. Additive migrations on startup. |

## Anonymous ownership and privacy

There are no user accounts. Each browser generates a random identifier (`crypto.randomUUID`), stores it in `localStorage`, and sends it in the `X-Client-Id` header (`frontend/src/services/api.js`).

The server never stores that identifier: it stores its SHA-256 in the `owner_hash` column (`backend/services/owner.py`). With it:

- `GET /api/postmortems` returns only the postmortems from that browser. With no identifier, the list is empty.
- `DELETE /api/postmortems/:id` only deletes if the postmortem belongs to that browser; otherwise it responds 404.
- The phase 2 cache only reuses results from the same browser. One person never receives a postmortem generated from another person's logs.
- `GET /api/postmortems/:id` still works for anyone holding the link. The IDs are UUID v4 and the response does not include `owner_hash`.

Postmortems created before this version have no owner: they remain accessible via link, but they do not appear in any history and cannot be deleted from the UI.

This is not authentication. Anyone who copies a browser's `localStorage` obtains its history. It is the trade-off chosen for a sign-up-free tool.

## Data that leaves the server

- Before phase 1, `backend/services/redaction.py` replaces common secrets with `[REDACTED]`. It is best-effort and does not cover personal data.
- The masked content (truncated if too long, without the phase 1 noise filter) is sent to Groq or Anthropic to generate the postmortem. Neither provider uses API data for training by default, but the text does leave our infrastructure. That is why the UI asks you to remove passwords and tokens before pasting.
- The database stores the generated postmortem and, in the cache, up to 2,000 characters of the normalized content (no timestamps, IPs, UUIDs or long numbers).

## Trust boundaries

| Input | Treatment |
|---------|-------------|
| Free text pasted by the user | Treated as data. Common secrets are masked before reaching the model and never executed. |
| Model output | Parsed as JSON. If invalid, the analysis fails with an error instead of showing made-up content. |
| `X-Client-Id` | Validated against `^[A-Za-z0-9-]{16,128}$`. An invalid value is treated as anonymous. |
| Browser | Strict CSP (`script-src 'self'`, `font-src 'self'`), `X-Frame-Options: DENY`, no cookies. Fonts are served from the same domain. |

## Verification

- `cd frontend && npm run check` runs ESLint and the production build.
- `cd backend && python -m pytest tests` tests cross-browser isolation, deletion, shared links and migration of existing databases.
- GitHub Actions (`.github/workflows/ci.yml`) runs both on every push and pull request.
