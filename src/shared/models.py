from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any


VALID_POST_TYPES = {"request", "offer"}
VALID_STATUSES = {"open", "claimed", "completed", "expired"}
DEFAULT_STARTING_CUPS = 3
DEFAULT_OFFER_TTL_HOURS = 4
FOOD_SAFETY_NOTE = "Shared at donor's own risk"


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: str) -> datetime:
    normalized = value.strip()
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    dt = datetime.fromisoformat(normalized)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def default_offer_window(now: datetime | None = None) -> tuple[str, str]:
    base = now or utc_now()
    return to_iso(base), to_iso(base + timedelta(hours=DEFAULT_OFFER_TTL_HOURS))


def compute_priority_reason(urgent: bool, creator_cups: int) -> str:
    if urgent:
        return "Urgent"
    if creator_cups == 1:
        return "1 cup"
    if creator_cups > 1:
        return f"{creator_cups} cups"
    return "0 cups (standard)"


def sort_posts_by_priority(
    posts: list[dict[str, Any]],
    user_cups_map: dict[str, int] | None = None,
) -> list[dict[str, Any]]:
    """Sort open posts by: urgent first, higher creator cups desc, earliest createdAt asc."""
    enriched: list[dict[str, Any]] = []
    for post in posts:
        item = dict(post)
        creator_id = item.get("createdBy", "")
        cups = (
            user_cups_map[creator_id]
            if user_cups_map and creator_id in user_cups_map
            else int(item.get("creatorCups", 0))
        )
        item["creatorCups"] = cups
        item["priorityReason"] = compute_priority_reason(bool(item.get("urgent", False)), cups)
        enriched.append(item)

    enriched.sort(
        key=lambda p: (
            0 if p.get("urgent") else 1,
            -int(p.get("creatorCups", 0)),
            p.get("createdAt", ""),
        )
    )
    return enriched
