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

## Security issues

Do not open a public issue with exploit details or leaked data. Open an issue asking for a private contact, without the details.

## License

By contributing, you agree that your contribution is licensed under the [MIT License](LICENSE).
