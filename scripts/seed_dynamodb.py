"""Seed clearly labelled demo residents and sample posts into AWS DynamoDB."""
from __future__ import annotations

import os
import sys
from pathlib import Path

SRC_DIR = str(Path(__file__).resolve().parent.parent / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

os.environ.setdefault("STORAGE_BACKEND", "dynamodb")

from local_server import seed_demo_data  # noqa: E402
from shared.service import OruCupService  # noqa: E402
from shared.store import DynamoDBStore  # noqa: E402


def main() -> None:
    required = ("USERS_TABLE", "POSTS_TABLE", "CUPLOG_TABLE")
    missing = [k for k in required if not os.environ.get(k)]
    if missing:
        print(f"Missing required env vars: {', '.join(missing)}")
        print("Set them from `sam deploy` outputs before running this script.")
        sys.exit(1)

    service = OruCupService(DynamoDBStore())
    seed_demo_data(service)
    print("Seeded demo residents and sample posts into DynamoDB.")


if __name__ == "__main__":
    main()
