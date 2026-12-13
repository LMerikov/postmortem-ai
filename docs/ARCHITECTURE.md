# Architecture

*([Versión en español](ARQUITECTURA.md))*

Postmortem.ai turns logs, stack traces or a free-form description into a structured postmortem. This document explains the flow, what data leaves the server, and where the trust boundaries are.

## Analysis flow

```
Browser ──POST /api/analyze──▶ Flask
  (X-Client-Id)                  │
                                  ├─ Phase 1 · Local filter
                                  │    Sets aside INFO/DEBUG/TRACE (also in JSON and logfmt), hashes,
                                  │    UUIDs and addresses for triage and caching (the model receives
                                  │    the text without this filter). It answers without calling the
                                  │    AI only when no signal is left: empty input, pure noise or a
                                  │    very short text. A WARN/ERROR or a free description goes to
                                  │    the model.
                                  │
                                  ├─ Phase 2 · Similarity cache (isolated per browser)
                                  │    Exact hash or Jaccard similarity ≥ 0.70 over keywords,
                                  │    only across the previous analyses of the same X-Client-Id.
                                  │
                                  └─ Phase 3 · Language model
                                       If the log does not fit the provider's limit, it is
                                       reduced: repeated lines are collapsed, and WARN/ERROR
                                       lines and changes (deploy, config…) are kept first.
                                       Groq (GPT-OSS 120B), GPT-OSS 20B if the first one is
                                       rate limited, and Anthropic Claude as fallback. A
                                       configured self-hosted OpenAI-compatible model is
                                       the only provider in the chain (see README).
                                  │
                                  ▼
                       Postmortem JSON ─▶ normalized shape ─▶ check against the log
                                       ─▶ database ─▶ { id, postmortem }
```

With `DEMO_MODE=true` no phase runs: only the example incidents are accepted, and their postmortem stored in `backend/demo/` is returned.

The result has a fixed schema: title, severity (P0–P4), summary, typed timeline, root cause, impact, actions taken, follow-up tasks, lessons and monitoring recommendations. The UI and the exporters (PDF and Markdown) consume the same JSON.

### After the model answers

- **Shape** (`backend/services/postmortem_shape.py`). If the model returns a timeline entry or a task as text, even with a JSON object inside the text, it is turned into an object. The same runs when reading from history or the cache and when exporting, for records stored before this fix.
- **Check against the log** (`backend/services/verification.py`). It runs against the whole masked log, not only the part the model saw. Evidence lines, root cause quotes, timeline clock times and the versions or times in actions taken must appear in the log; if they do not, they are removed and recorded in `_verification` so the UI can show them. Versions, times and impact figures that cannot be removed without rewriting the text are only pointed out.
- **Log reduction** (`backend/services/log_reduction.py`). If the log had to be reduced, the result carries `_input_reduction` and the UI says the model did not see the whole log.

These notices only appear in the UI; the PDF and Markdown exports do not include them.

## Components

| Layer | Location | Responsibility |
|------|-------|-----------------|
| Frontend | `frontend/` (React 18, Vite, Tailwind, i18next) | Log input, result, history, dashboard. English and Spanish. |
| API | `backend/app.py`, `backend/routes/` | Analysis, history, export, statistics. Per-IP rate limiting. |
| Pipeline | `backend/services/` | Local filter, cache, long log reduction, LLM providers, check against the log, PDF and Markdown generation. |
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
- The masked content (reduced if it does not fit the provider's limit, without the phase 1 noise filter) is sent to Groq or Anthropic to generate the postmortem, unless a self-hosted OpenAI-compatible model is configured (`OPENAI_COMPATIBLE_BASE_URL` + `OPENAI_COMPATIBLE_MODEL`): then that endpoint is the only provider, external fallbacks are disabled, and the text goes only there. Neither external provider uses API data for training by default, but the text does leave our infrastructure. That is why the UI asks you to remove passwords and tokens before pasting.
- The database stores the generated postmortem and, in the cache, up to 2,000 characters of the normalized content (no timestamps, IPs, UUIDs or long numbers).

## Trust boundaries

| Input | Treatment |
|---------|-------------|
| Free text pasted by the user | Treated as data. Common secrets are masked before reaching the model and never executed. |
| Model output | Parsed as JSON and its shape normalized. If it is not valid JSON, the analysis fails with an error instead of showing made-up content. It is then checked against the log, and what does not appear there is removed. |
| `X-Client-Id` | Validated against `^[A-Za-z0-9-]{16,128}$`. An invalid value is treated as anonymous. |
| Browser | Strict CSP (`script-src 'self'`, `font-src 'self'`), `X-Frame-Options: DENY`, no cookies. Fonts are served from the same domain. |

## Verification

- `cd frontend && npm run check` runs ESLint and the production build.
- `cd backend && python -m pytest tests` tests, among other things, cross-browser isolation, deletion, shared links, migration of existing databases, the local filter, long log reduction, the check against the log and the exports.
- GitHub Actions (`.github/workflows/ci.yml`) runs both on every push and pull request.
