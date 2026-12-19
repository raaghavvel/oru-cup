from __future__ import annotations

import base64
import json
import sys
from pathlib import Path
from typing import Any
from urllib.parse import unquote

# Ensure src/ is on sys.path when invoked by AWS Lambda or local runners
SRC_DIR = str(Path(__file__).resolve().parent.parent)
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from shared.http_utils import error_response, response  # noqa: E402
from shared.service import OruCupService  # noqa: E402
from shared.voice_agent import parse_voice_transcript  # noqa: E402
from shared.store import (  # noqa: E402
    ConflictError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
    get_store,
)


def _get_service() -> OruCupService:
    return OruCupService(get_store())


def _parse_body(event: dict[str, Any]) -> dict[str, Any]:
    raw_body = event.get("body")
    if not raw_body:
        return {}
    if isinstance(raw_body, dict):
        return raw_body
    if event.get("isBase64Encoded"):
        try:
            raw_body = base64.b64decode(raw_body).decode("utf-8")
        except Exception as exc:
            raise ValidationError("Invalid base64-encoded request body.") from exc
    try:
        parsed = json.loads(raw_body)
    except json.JSONDecodeError as exc:
        raise ValidationError("Request body must be valid JSON.") from exc
    if not isinstance(parsed, dict):
        raise ValidationError("Request body must be a JSON object.")
    return parsed


def _extract_user_id(event: dict[str, Any], body: dict[str, Any]) -> str:
    # 1. Explicit body field (Stage 1 / local testing)
    if body.get("userId"):
        return str(body["userId"]).strip()

    # 2. X-User-Id header (case-insensitive)
    headers = event.get("headers") or {}
    for k, v in headers.items():
        if k.lower() == "x-user-id" and v:
            return str(v).strip()

    # 3. Cognito JWT claims (when API Gateway JWT authorizer is attached)
    claims = (
        event.get("requestContext", {})
        .get("authorizer", {})
        .get("jwt", {})
        .get("claims", {})
    )
    if claims.get("phone_number"):
        return str(claims["phone_number"]).strip()
    if claims.get("sub"):
        return str(claims["sub"]).strip()

    return ""


def dispatch_request(
    method: str,
    path: str,
    query_params: dict[str, str],
    headers: dict[str, str],
    body: dict[str, Any],
    service: OruCupService | None = None,
    raw_event: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Framework-agnostic router used by both AWS Lambda and local_server.py."""
    svc = service or _get_service()
    norm_method = method.upper()
    norm_path = path.rstrip("/") or "/"

    if norm_method == "OPTIONS":
        return response(200, {"ok": True})

    try:
        if norm_method == "GET" and norm_path in ("/", "/health"):
            return response(
                200,
                {
                    "status": "ok",
                    "service": "oru-cup-backend",
                    "endpoints": [
                        "GET /health",
                        "POST /users/login",
                        "GET /users/{userId}",
                        "GET /posts",
                        "POST /posts",
                        "POST /posts/{postId}/claim",
                        "POST /posts/{postId}/confirm",
                        "POST /posts/expire",
                        "POST /voice/parse",
                    ],
                },
            )

        if norm_method == "POST" and norm_path == "/users/login":
            user, created = svc.login_user(body)
            return response(201 if created else 200, {"user": user})

        if norm_method == "GET" and norm_path.startswith("/users/"):
            user_id = unquote(norm_path[len("/users/") :])
            if not user_id or "/" in user_id:
                return error_response(404, "not found", "Route not found.")
            return response(200, svc.get_user_profile(user_id))

        if norm_method == "GET" and norm_path == "/posts":
            data = svc.list_posts(
                post_type=query_params.get("type"),
                status=query_params.get("status", "open"),
                user_id=query_params.get("userId"),
            )
            return response(200, data)

        if norm_method == "POST" and norm_path == "/posts":
            user_id = _extract_user_id(raw_event or {"headers": headers}, body)
            data = svc.create_post(user_id, body)
            return response(201, data)

        if norm_method == "POST" and norm_path == "/posts/expire":
            return response(200, svc.expire_overdue_offers())

        if norm_method == "POST" and norm_path == "/voice/parse":
            transcript = str(body.get("transcript", "")).strip()
            if not transcript:
                raise ValidationError("transcript is required.")
            return response(200, {"draft": parse_voice_transcript(transcript)})

        if norm_method == "POST" and norm_path.startswith("/posts/"):
            parts = norm_path.split("/")
            # Expected: ["", "posts", "{postId}", "claim"|"confirm"]
            if len(parts) == 4 and parts[3] in ("claim", "confirm"):
                post_id = unquote(parts[2])
                user_id = _extract_user_id(raw_event or {"headers": headers}, body)
                if parts[3] == "claim":
                    return response(200, svc.claim_post(post_id, user_id))
                return response(200, svc.confirm_post(post_id, user_id))

        return error_response(404, "not found", f"No route for {norm_method} {norm_path}.")

    except ValidationError as exc:
        return error_response(400, "validation error", str(exc))
    except ForbiddenError as exc:
        return error_response(403, "forbidden", str(exc))
    except NotFoundError as exc:
        return error_response(404, "not found", str(exc))
    except ConflictError as exc:
        return error_response(409, exc.error, exc.message)


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    http_ctx = event.get("requestContext", {}).get("http", {})
    method = http_ctx.get("method") or event.get("httpMethod", "GET")
    path = event.get("rawPath") or event.get("path", "/")
    query_params = event.get("queryStringParameters") or {}
    headers = event.get("headers") or {}

    try:
        body = _parse_body(event)
    except ValidationError as exc:
        return error_response(400, "validation error", str(exc))

    return dispatch_request(
        method=method,
        path=path,
        query_params=query_params,
        headers=headers,
        body=body,
        raw_event=event,
    )
