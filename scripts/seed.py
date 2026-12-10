"""Seed Harborline Labs. This is the command the project documents.

    python scripts/seed.py

Passwords come from SEED_PASSWORD_* in the environment or .env. The admin
database URL writes the rows. The API login is not used.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.seed import main  # noqa: E402

if __name__ == "__main__":
    main()
