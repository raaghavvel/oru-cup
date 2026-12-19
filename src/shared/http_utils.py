from __future__ import annotations

import json
from decimal import Decimal
from typing import Any


CORS_HEADERS = {
    "Content-Type": "application/json",
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET,POST,OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type,Authorization,X-User-Id",
}


class DynamoDecimalEncoder(json.JSONEncoder):
    """Converts DynamoDB Decimal objects cleanly to int or float for JSON."""

    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            if obj % 1 == 0:
                return int(obj)
            return float(obj)
        return super().default(obj)


def json_dumps(data: Any) -> str:
    return json.dumps(data, cls=DynamoDecimalEncoder)


def response(status_code: int, body: dict[str, Any]) -> dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": dict(CORS_HEADERS),
        "body": json_dumps(body),
    }


def error_response(status_code: int, error: str, message: str) -> dict[str, Any]:
    return response(status_code, {"error": error, "message": message})
