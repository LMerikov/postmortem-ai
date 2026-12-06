#!/usr/bin/env python3
"""
Regenerate the demo postmortems in backend/demo/ with a real model.

    cd backend && PORT=5050 venv/bin/python app.py      # in one terminal, DEMO_MODE off
    backend/venv/bin/python scripts/generate_demo.py    # in another

Each backend/demo/<id>.json holds the fictional log ("logs") and its
postmortem in Spanish and English ("postmortem": {"es": ..., "en": ...}).
The script fills in only the languages that are missing, so to regenerate
one, delete that key (or the whole file and write a new one with just
"logs"). Both languages should end with the same severity; the backend
tests check it. Logs with a matching file in examples/logs/ must be identical (also tested).
"""
import json
import os
import time
import uuid
from pathlib import Path

import requests

API = os.getenv("API", "http://127.0.0.1:5050")
DEMO = Path(__file__).resolve().parent.parent / "backend" / "demo"


def analyze(logs: str, language: str) -> dict:
    client = {"X-Client-Id": f"demo-gen-{uuid.uuid4().hex}"}  # new client: no cache hit
    for _ in range(8):
        resp = requests.post(f"{API}/api/analyze", json={"content": logs, "language": language},
                             headers=client, timeout=180)
        if resp.status_code == 429:
            wait = int(resp.json().get("retry_after", 20)) + 2
            print(f"    rate limited, waiting {wait}s", flush=True)
            time.sleep(wait)
            continue
        resp.raise_for_status()
        body = resp.json()
        if body.get("_source") != "llm":
            raise SystemExit(f"Expected a model answer, got {body.get('_source')!r}. Is DEMO_MODE on?")
        requests.delete(f"{API}/api/postmortems/{body['id']}", headers=client, timeout=10)
        postmortem = body["postmortem"]
        postmortem.pop("_meta", None)
        return postmortem
    raise SystemExit("Still rate limited; try again in a minute.")


def main():
    for path in sorted(DEMO.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        data.setdefault("postmortem", {})
        for language in ("es", "en"):
            if language in data["postmortem"]:
                continue
            pm = analyze(data["logs"], language)
            data["postmortem"][language] = pm
            path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            print(f"{path.stem} {language}: {pm['severity']} · {pm['title']}", flush=True)
        sev = {lang: pm["severity"] for lang, pm in data["postmortem"].items()}
        if len(set(sev.values())) > 1:
            print(f"  warning: {path.stem} severities differ {sev}; delete one language and run again")


if __name__ == "__main__":
    main()
