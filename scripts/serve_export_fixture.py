"""Serve the real app with fictional saved records in a disposable SQLite database."""
import json
import os
from pathlib import Path
import signal
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))


def main():
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    with tempfile.TemporaryDirectory(prefix="postmortem-export-") as temporary:
        # Override inherited production configuration before importing the app.
        os.environ.update(
            DATABASE_URL="", DATABASE_PATH=str(Path(temporary) / "fixture.sqlite"),
            DEMO_MODE="true", GROQ_API_KEY="", ANTHROPIC_API_KEY="", FLASK_ENV="production",
        )
        from app import app
        from models.postmortem import get_db, release_db, save_postmortem

        fixture = json.loads((ROOT / "backend/demo/00-checkout-stripe-timeout.json").read_text())
        postmortem = fixture["postmortem"]["en"]
        for fixture_id, created_at in (
            ("11111111-1111-4111-8111-111111111111", "2026-07-04T01:30:00Z"),
            ("22222222-2222-4222-8222-222222222222", "2026-12-01T23:30:00Z"),
        ):
            record_id = save_postmortem(postmortem)
            connection = get_db()
            try:
                connection.execute(
                    "UPDATE postmortems SET id = ?, created_at = ? WHERE id = ?",
                    (fixture_id, created_at, record_id),
                )
                connection.commit()
            finally:
                release_db(connection)
        app.run(host="127.0.0.1", port=5064, debug=False, use_reloader=False)


if __name__ == "__main__":
    main()
