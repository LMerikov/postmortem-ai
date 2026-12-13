# Postmortem.ai

**English** · [Español](README.es.md)

![Postmortem.ai turns messy logs into a postmortem ready for review](./frontend/public/og.png)

[![CI](https://github.com/LMerikov/postmortem-ai/actions/workflows/ci.yml/badge.svg)](https://github.com/LMerikov/postmortem-ai/actions/workflows/ci.yml)

> From messy logs to a postmortem ready for review.

Postmortem.ai turns logs, stack traces or an incident description into a structured postmortem: timeline, root cause, impact, follow-up tasks and monitoring recommendations. Export it as PDF or Markdown.

**[Try the live demo →](https://postmortem-ai-demo.onrender.com)** (demo mode: example incidents, no sign-up; the first visit can take a minute while the free server wakes up)

Spanish and English UI · No sign-up · Runs locally (see [Quick start](#quick-start))

![Paste logs, generate, review the root cause and export the PDF](./docs/screenshots/demo.gif)

## Why

After an incident, a team has logs, chat messages and memory. Writing the postmortem takes hours and is often left unfinished, right when learning matters most. Postmortem.ai writes the first draft so the team can spend its time reviewing and deciding instead of transcribing.

The model proposes; the team validates. The document separates the initial trigger from the symptoms it caused, so the discussion starts with the cause and not the noise.

## How it works

1. Paste logs, drop a `.log`, `.txt` or `.json` file, or describe what happened.
2. Press the generate button or `Ctrl/⌘ + Enter`.
3. The server masks common secrets, checks locally whether there is an incident signal, looks for a similar earlier analysis from your browser and, if there is none, asks the model. The answer is then checked against your log (see [How it uses AI](#how-it-uses-ai)).
4. Review the result: severity and root cause first, then summary, timeline, evidence, impact and tasks.
5. It is a model draft: check every point against the logs, tick the tasks and mark it as reviewed. Those marks stay in your browser.
6. Export to PDF or Markdown, which show when the postmortem was created in your time zone, or copy the JSON into your ticketing tool.
7. Come back from **History**, which only lists what this browser generated.

![Home page](docs/screenshots/homepage.jpg)

![Result with side index](docs/screenshots/resultado.jpg)

![Per-browser private history](docs/screenshots/historial.jpg)

## Quick start

### Requirements

- Python 3.11+ and Node.js 20+.
- A [Groq](https://console.groq.com) or [Anthropic](https://console.anthropic.com) API key, or a self-hosted model with an OpenAI-compatible API (see [Self-hosted or local model](#self-hosted-or-local-model-openai-compatible)). With both keys, Claude is the fallback for Groq.

### Backend

```bash
cd backend
python3 -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements-dev.txt
cp .env.example .env            # Add GROQ_API_KEY and/or ANTHROPIC_API_KEY, or a local model (see below)
python app.py                   # http://127.0.0.1:5000
```

### Frontend

In a second terminal:

```bash
cd frontend
npm install
npm run dev                     # http://localhost:5173
```

On macOS, the AirPlay Receiver uses port 5000. Run the backend on another port and point the frontend to it:

```bash
PORT=5050 python app.py                              # in backend/
VITE_API_TARGET=http://127.0.0.1:5050 npm run dev    # in frontend/
```

To try it without your own logs, use the built-in example button or open one of the files in [examples/logs](examples/logs): five fictional incidents, from P2 to a total P0 outage, with their expected root cause.

### Demo mode (no API key)

Set `DEMO_MODE=true` in `backend/.env` to run a public demo without an API key. The page then offers the example incidents. Analyzing one returns a postmortem generated beforehand (in Spanish or English), so no model is called and no visitor logs are processed: any other log gets a message pointing to this repository. History, dashboard and PDF/Markdown export work as usual.

The stored postmortems live in [backend/demo](backend/demo); `scripts/generate_demo.py` regenerates them with a real key.

## How it uses AI

- **Groq with GPT-OSS 120B** (`openai/gpt-oss-120b`) is the primary provider. Change it with `GROQ_MODEL`.
- **Groq free tier:** the limit is 8,000 tokens per minute (`GROQ_TPM_LIMIT`). Long logs are reduced to fit (see below); the server falls back to `openai/gpt-oss-20b` (`GROQ_FALLBACK_MODEL`) when the primary is saturated and, if still limited, answers 429 with the wait time so the UI can retry.
- **Anthropic Claude** takes over if Groq fails or is not configured.
- **Self-hosted OpenAI-compatible model**: when `OPENAI_COMPATIBLE_BASE_URL` and `OPENAI_COMPATIBLE_MODEL` are both set, that model is the **only** provider used (see [below](#self-hosted-or-local-model-openai-compatible)): Groq and Anthropic are skipped even if their keys are present, so logs never leave your network.
- Before calling a model, a **local filter** sets aside `INFO`/`DEBUG` lines, hashes, UUIDs and memory addresses to decide whether there is an incident signal. If there is none, it answers without making a call. The filtered text is only used for that decision and the cache: the model receives the log with secrets masked but noise included, reduced if it is too long (see below).
- A **similarity cache** reuses an earlier analysis when logs are nearly identical, only within the same browser.
- A **check against the log** runs after the model answers. Evidence lines, quotes in the root cause, timeline clock times and the versions or times in actions taken must appear in the log; if they do not, they are removed and the page says what was removed. Impact figures that are not in the log are pointed out on the page.

The model must answer with JSON matching a fixed schema. If it does not, the analysis fails with a visible error; the UI never fills gaps with invented content.

### Long logs and the Groq free tier

With the free Groq key, each analysis has room for only **about 2,700 characters of log (about 20–35 lines of a typical log)**: the rest of the 8,000 tokens per minute goes to the instructions and the answer. Longer logs are not cut blindly. Repeated lines are collapsed, and lines with `WARN`/`ERROR` or changes (deploy, config, terraform…) are kept first. The result page then says **"The model did not see the whole log"** and whether every `WARN`/`ERROR` line reached it.

If you usually paste longer logs, use a provider with a higher limit:

- **Paid Groq plan:** set `GROQ_TPM_LIMIT` to your plan's tokens per minute, or `0` if it has no per-minute limit.
- **Anthropic Claude:** set `ANTHROPIC_API_KEY` and leave `GROQ_API_KEY` empty, so Claude is the primary provider.
- **Self-hosted model:** see the next section. It receives up to 12,000 characters of log, like Anthropic.

In these cases the model receives up to 12,000 characters of log. Longer logs are reduced the same way.

### Self-hosted or local model (OpenAI-compatible)

Point the backend at any model that serves the OpenAI chat-completions API, for example [Ollama](https://ollama.com), llama.cpp, LM Studio or vLLM. In `backend/.env`:

```bash
OPENAI_COMPATIBLE_BASE_URL=http://127.0.0.1:11434/v1   # Ollama example: API root, without /chat/completions
OPENAI_COMPATIBLE_MODEL=llama3.1
# OPENAI_COMPATIBLE_API_KEY=            # optional: most local servers need no key
# OPENAI_COMPATIBLE_TIMEOUT=120         # optional: seconds to wait for an answer
```

Only the `OPENAI_COMPATIBLE_*` names are read: the generic `OPENAI_BASE_URL`, `OPENAI_MODEL` and `OPENAI_API_KEY` are intentionally ignored, since they are often set for other tools and must not silently switch the provider. No Groq or Anthropic key is needed.

When the base URL and model are set, this provider is **exclusive**: it is the only one in the chain, for both the streaming and non-streaming paths. Groq and Anthropic keys in the same `.env` are ignored, and if the local endpoint fails or answers with invalid JSON, the analysis fails with a visible error instead of sending the logs to an external fallback. Leave the two variables empty and the behaviour above is unchanged.

**Context window (Ollama):** the analysis prompt is ~4,500 tokens, so Ollama's default context length (4096) silently truncates it and the model may answer with an empty postmortem. Raise the context **on the Ollama server side** before starting it, for example `OLLAMA_CONTEXT_LENGTH=16384 ollama serve` (or set it in the Ollama service/container environment; this variable is read by Ollama, not by the backend, and models that support a larger context need more RAM). As a safety net, a response without a non-empty title or with neither a timeline nor action items is now rejected with an error naming the missing fields instead of being stored and shown as a successful analysis (a postmortem with only one of timeline/action_items is still accepted).

**Timeouts:** a local model can need well over 120 s (a cold start on an M-series GPU exceeded 120 s) while the provider default is 120 s. Set e.g. `OPENAI_COMPATIBLE_TIMEOUT=300` in `backend/.env`. Under production gunicorn this is enough on its own: `gunicorn.conf.py` derives the worker timeout from the same variable (`max(GUNICORN_TIMEOUT, OPENAI_COMPATIBLE_TIMEOUT + 30)`, defaults 120/120 → 150 s), so set `GUNICORN_TIMEOUT` only to raise that floor further — raising `OPENAI_COMPATIBLE_TIMEOUT` alone would previously still be killed by the worker at 120 s. Restart the backend after changing either. If a reverse proxy sits in front, raise its read timeout too (the bundled `deploy/nginx.conf` already uses 300 s).

The model receives the same prompts, so it needs to follow instructions and answer with JSON matching the fixed schema; a small model may produce a weaker or invalid draft, which the page then reports as an error. `/api/health` reports it as the `openai-compatible` primary provider with no fallback.

## Architecture

| Layer | Technology |
|-------|------------|
| UI | React 18, Vite, Tailwind CSS, i18next, Framer Motion |
| API | Flask 3, Gunicorn, Flask-Limiter |
| AI | Groq (GPT-OSS 120B), Anthropic Claude, or a self-hosted OpenAI-compatible model |
| Data | PostgreSQL in production, SQLite locally |
| Export | ReportLab (PDF) and Markdown |
| Deployment | Docker, Nginx and PostgreSQL |

Flow, trust boundaries and decisions are in [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Privacy and security

- **Per-browser private history.** Each browser has an anonymous ID; the server stores only its hash.
- **Shareable links.** Anyone with a postmortem link can open it.
- **Review state is local.** Ticked tasks and the "reviewed" mark live in `localStorage` and are not shared or exported.
- **Common secrets are masked on the server** (passwords, API keys, tokens, authorization headers, cookies, private keys and credentials in URLs) before the model call, the cache and the database. It is best effort and does not cover personal data.
- **Your logs are sent to Groq or Anthropic** to generate the analysis, unless a [self-hosted model](#self-hosted-or-local-model-openai-compatible) is configured, in which case they go only to that endpoint. Remove secrets and personal data before pasting anyway.
- API keys live only in `backend/.env`, which Git ignores.
- Strict CSP, no cookies, per-IP rate limiting and self-hosted fonts.

## API

| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/analyze` | Analyzes logs, returns `{ id, postmortem }` |
| GET | `/api/postmortems` | This browser's history (`X-Client-Id`) |
| GET | `/api/postmortems/:id` | One postmortem by link |
| DELETE | `/api/postmortems/:id` | Deletes it if this browser owns it |
| POST | `/api/export/markdown` | Markdown export |
| POST | `/api/export/pdf` | PDF export |
| GET | `/api/dashboard` | This browser's totals, severities and error types |
| GET | `/api/stats` | Global count of generated postmortems, no content |
| GET | `/api/health` | Service status (includes `demo`) |
| GET | `/api/demo` | Whether demo mode is on, and its example incidents |

## Checks

```bash
cd frontend && npm run check          # ESLint + production build
cd backend && python -m pytest tests  # Backend tests
python scripts/e2e.py                 # End to end with a real model (see the script header)
```

GitHub Actions runs the first two on pushes to `main` and on every pull request.

## Contributing

Contributions are welcome, in English or Spanish. Start with [CONTRIBUTING.md](CONTRIBUTING.md).

## Deployment

The project was built for the CubePath 2026 Hackathon by [midudev](https://github.com/midudev) × CubePath and ran on a VPS with Docker, Nginx and PostgreSQL. `deploy/setup.sh` documents how to run it on your own VPS. Configure `backend/.env` with your keys (see `backend/.env.example`).

**Public demo on Render (free).** [render.yaml](render.yaml) deploys the Docker image in [demo mode](#demo-mode-no-api-key), with no API keys: on [dashboard.render.com](https://dashboard.render.com) choose **New → Blueprint** and pick this repository. The free plan sleeps after 15 minutes without traffic (the next visit takes about a minute), and history resets on each deploy because SQLite lives on the instance disk.

To run the same image locally:

```bash
docker build -t postmortem-ai .
docker run -p 8080:5000 -e DEMO_MODE=true postmortem-ai    # http://localhost:8080
```

## Design and product

These documents are in Spanish: [PRODUCT.md](PRODUCT.md), [DESIGN.md](DESIGN.md) and [docs/UX_AUDIT.md](docs/UX_AUDIT.md).

## Author

Made by **Luis Merino**. Format inspired by the [Google SRE Book](https://sre.google/sre-book/postmortem-culture/).

## License

[MIT](LICENSE)
