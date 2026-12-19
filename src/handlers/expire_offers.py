from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

SRC_DIR = str(Path(__file__).resolve().parent.parent)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from shared.http_utils import response  # noqa: E402
from shared.service import OruCupService  # noqa: E402
from shared.store import get_store  # noqa: E402


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    service = OruCupService(get_store())
    result = service.expire_overdue_offers()
    return response(200, result)
