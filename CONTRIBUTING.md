# Contributing to Postmortem.ai

Thanks for helping. Issues and pull requests are welcome in **English or Spanish**.
*Puedes escribir issues y pull requests en español.*

## Where to start

- Look for issues labeled [`good first issue`](https://github.com/LMerikov/postmortem-ai/labels/good%20first%20issue) or [`help wanted`](https://github.com/LMerikov/postmortem-ai/labels/help%20wanted).
- For anything larger than a small fix, open an issue first so we can agree on the approach.
- New fictional incidents in [examples/logs](examples/logs) are a useful first contribution.

## Setup

1. Fork the repository and clone your fork.
2. Follow the [Quick start](README.md#quick-start).
3. Create a branch: `git switch -c fix/short-description`.

You do not need an API key to run the backend tests or the frontend checks. You do need one to generate a real postmortem.

## Before opening a pull request

Run what CI runs:

```bash
cd frontend && npm run check
```

```bash
cd backend && python -m pytest tests
```

For browser export checks, install the backend development dependencies and
Poppler's `pdftotext` (`brew install poppler` on macOS or
`sudo apt-get install poppler-utils` on Ubuntu), then:

```bash
cd frontend
npm ci --ignore-scripts
node node_modules/playwright/cli.js install chromium
npm run build
npm run test:browser
```

Set `E2E_PYTHON` to your backend virtual environment's Python executable if it
is not on PATH. The suite starts the real backend on `127.0.0.1:5064` with
fictional saved incidents in a temporary SQLite database. It needs no running
server, API key, or real incident data. A separate CI job installs Chromium
and checks both exported formats across six emulated time zones.

If you changed the analysis pipeline, also run the end-to-end script with a real key:

```bash
cd backend && PORT=5050 python app.py          # terminal 1
backend/venv/bin/python scripts/e2e.py         # terminal 2, from the repository root
```

## Project map

| Path | Contents |
|------|----------|
| `frontend/src/` | React UI. Translations in `i18n/` |
| `backend/routes/` | API endpoints |
| `backend/services/` | Log filter, cache, model providers, exports |
| `backend/models/` | Persistence |
| `backend/demo/` | Stored postmortems for demo mode (`DEMO_MODE=true`); regenerate with `scripts/generate_demo.py` |
| `backend/tests/` | Backend tests |
| `docs/ARQUITECTURA.md` | Architecture and trust boundaries (Spanish) |

Many code comments are in Spanish. New comments can be in either language.

## Conventions

- Keep each pull request focused on one change.
- UI text goes in both `frontend/src/i18n/es.json` and `en.json`.
- Add or update tests when you change backend behavior.
- If you edit `backend/requirements.txt` or `requirements-dev.txt`, regenerate `requirements-dev.lock` (the command is at the top of `requirements-dev.txt`).
- Never commit API keys, `.env` files or real logs. Example logs must be fictional.
- Do not make the UI fill in content the model did not return.

## Making a release

Before publishing a GitHub release, bump the frontend package version to match the
release tag without its leading `v`. From `frontend/`, run
`npm version X.Y.Z --no-git-tag-version`, replacing `X.Y.Z` with the release version.
Commit both `package.json` and `package-lock.json` so their root versions stay in
sync, then run the frontend and backend checks listed above.

## How pull requests are reviewed

Written by hand or with an AI assistant, a pull request is reviewed the same way. What matters is that you read the change, understand it and have tested it.

- **Logic.** Reviewers read the whole diff and try edge cases, not just the description.
- **Tests.** The suite runs on a separate copy. New tests should fail without the change and pass with it.
- **Security.** Anything that touches dependencies, CI workflows, install scripts or secrets gets a closer look.
- **Scope.** The change does what the title says and nothing else.
- **Your description.** Say how you tested it and what you could not test. A short, honest note is enough, and mentioning that you used an AI assistant is welcome.

CI for first-time contributors starts once a maintainer approves it. That is normal and nothing to worry about. Reviews are not always quick, and that's fine.

*En español: se revisan igual los PR hechos a mano o con IA. Lo que importa es que hayas leído el cambio, lo entiendas y lo hayas probado.*

## Security issues

Do not open a public issue with exploit details or leaked data. Open an issue asking for a private contact, without the details.

## License

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE).
