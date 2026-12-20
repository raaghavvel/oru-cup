from __future__ import annotations

import os
from typing import Any

from shared.models import (
    DEFAULT_STARTING_CUPS,
    FOOD_SAFETY_NOTE,
    VALID_POST_TYPES,
    VALID_STATUSES,
    compute_priority_reason,
    default_offer_window,
    parse_iso,
    sort_posts_by_priority,
    to_iso,
    utc_now,
)
from shared.store import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    OruCupStore,
    ValidationError,
    make_welcome_log,
    new_id,
)


def _clean_str(value: Any, default: str = "") -> str:
    if value is None:
        return default
    cleaned = str(value).strip()
    return cleaned if cleaned else default


def _parse_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        norm = value.strip().lower()
        if norm in ("true", "1", "yes", "y"):
            return True
        if norm in ("false", "0", "no", "n", ""):
            return False
    raise ValidationError("urgent must be a boolean (true or false).")


class OruCupService:
    """Core Stage 1 application logic shared by AWS Lambda and the local dev server."""

    def __init__(self, store: OruCupStore) -> None:
        self.store = store

    def login_user(self, payload: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        phone = _clean_str(payload.get("phone"))
        name = _clean_str(payload.get("name"))
        flat = _clean_str(payload.get("flat"))
        user_id = _clean_str(payload.get("userId")) or phone

        if not user_id:
            raise ValidationError("phone (or userId) is required.")

        existing = self.store.get_user(user_id)
        if existing:
            if name or flat:
                existing = self.store.update_user_profile(user_id, name or None, flat or None)
            return existing, False

        if not name:
            name = "Resident"
        now_iso = to_iso(utc_now())
        user = {
            "userId": user_id,
            "name": name,
            "flat": flat,
            "phone": phone or user_id,
            "cups": DEFAULT_STARTING_CUPS,
            "createdAt": now_iso,
        }
        created = self.store.create_user(user)
        self.store.add_cup_log(make_welcome_log(user_id, now_iso))
        return created, True

    def get_user_profile(self, user_id: str) -> dict[str, Any]:
        user = self.store.get_user(user_id)
        if not user:
            raise NotFoundError(f"User '{user_id}' not found.")
        logs = self.store.list_cup_logs(user_id)
        return {"user": user, "cupHistory": logs}

    def create_post(self, user_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not user_id:
            raise ValidationError("userId is required.")

        user = self.store.get_user(user_id)
        if not user:
            raise NotFoundError(f"User '{user_id}' not found. Please log in first.")

        post_type = _clean_str(payload.get("type"), "request").lower()
        if post_type not in VALID_POST_TYPES:
            raise ValidationError("type must be 'request' or 'offer'.")

        item = _clean_str(payload.get("item"))
        if not item:
            raise ValidationError("item is required.")

        quantity = _clean_str(payload.get("quantity"), "1")
        urgent = _parse_bool(payload.get("urgent", False))
        notes = _clean_str(payload.get("notes")) or None

        now = utc_now()
        now_iso = to_iso(now)
        post_id = new_id("post")

        # Cup rule: normal (non-urgent) request costs 1 cup if user has >= 1.
        # Users with 0 cups can still post without priority; urgent requests are free.
        current_cups = int(user.get("cups", DEFAULT_STARTING_CUPS))
        if post_type == "request" and not urgent and current_cups >= 1:
            try:
                updated_user = self.store.adjust_user_cups(user_id, -1)
                current_cups = int(updated_user["cups"])
                self.store.add_cup_log(
                    {
                        "logId": new_id("log"),
                        "userId": user_id,
                        "postId": post_id,
                        "change": -1,
                        "reason": f"Posted request: {item}",
                        "time": now_iso,
                    }
                )
            except ConflictError:
                # Concurrent request dropped cups to 0; still allow posting at 0 cups
                refreshed = self.store.get_user(user_id)
                current_cups = int(refreshed["cups"]) if refreshed else 0

        cooked_at = None
        expires_at = None
        safety_note = None
        if post_type == "offer":
            default_cooked, default_exp = default_offer_window(now)
            cooked_at = str(payload.get("cookedAt") or default_cooked).strip()
            expires_at = str(payload.get("expiresAt") or default_exp).strip()
            # Validate ISO format
            try:
                parse_iso(cooked_at)
                parse_iso(expires_at)
            except ValueError as exc:
                raise ValidationError("cookedAt and expiresAt must be valid ISO-8601 timestamps.") from exc
            safety_note = FOOD_SAFETY_NOTE

        post = {
            "postId": post_id,
            "type": post_type,
            "item": item,
            "quantity": quantity,
            "urgent": urgent,
            "notes": notes,
            "status": "open",
            "createdBy": user_id,
            "createdByName": user.get("name", ""),
            "createdByFlat": user.get("flat", ""),
            "creatorCups": current_cups,
            "claimedBy": None,
            "claimedByName": None,
            "claimedByFlat": None,
            "cookedAt": cooked_at,
            "expiresAt": expires_at,
            "safetyNote": safety_note,
            "createdAt": now_iso,
            "claimedAt": None,
            "completedAt": None,
            "priorityReason": compute_priority_reason(urgent, current_cups),
        }
        self.store.create_post(post)
        self._notify_new_post(post)
        return {"post": post, "userCups": current_cups}

    def _notify_new_post(self, post: dict[str, Any]) -> None:
        topic_arn = os.environ.get("SNS_TOPIC_ARN", "").strip()
        if not topic_arn:
            return
        try:
            import boto3

            sns = boto3.client("sns")
            prefix = "URGENT " if post.get("urgent") else ""
            sns.publish(
                TopicArn=topic_arn,
                Subject=f"Oru Cup: {prefix}{post.get('type', 'post').title()}",
                Message=(
                    f"{post.get('createdByName', 'A neighbour')} ({post.get('createdByFlat', '')}) "
                    f"posted: {post.get('quantity')} {post.get('item')}."
                ),
            )
        except Exception:
            # Never fail post creation if SNS delivery has an issue
            pass

    def list_posts(
        self,
        post_type: str | None = None,
        status: str | None = "open",
        user_id: str | None = None,
    ) -> dict[str, Any]:
        # Expire overdue open offers on read so stale food never stays open
        if status in ("open", "all", None):
            self.expire_overdue_offers()

        status_filter = status or "open"
        if status_filter != "all" and status_filter not in VALID_STATUSES:
            raise ValidationError(f"status must be one of {sorted(VALID_STATUSES)} or 'all'.")

        if post_type and post_type not in VALID_POST_TYPES:
            raise ValidationError("type must be 'request' or 'offer'.")

        posts = self.store.list_posts(status=status_filter)

        if post_type:
            posts = [p for p in posts if p.get("type") == post_type]
        if user_id:
            posts = [
                p
                for p in posts
                if p.get("createdBy") == user_id or p.get("claimedBy") == user_id
            ]

        creator_ids = {p["createdBy"] for p in posts if p.get("createdBy")}
        cups_map = self.store.list_users_cups(creator_ids)

        if status_filter == "open":
            posts = sort_posts_by_priority(posts, cups_map)
        else:
            for p in posts:
                cups = cups_map.get(p.get("createdBy", ""), int(p.get("creatorCups", 0)))
                p["creatorCups"] = cups
                p["priorityReason"] = compute_priority_reason(bool(p.get("urgent", False)), cups)
            posts.sort(key=lambda p: p.get("createdAt", ""), reverse=True)

        return {"posts": posts}

    def claim_post(self, post_id: str, user_id: str) -> dict[str, Any]:
        if not user_id:
            raise ValidationError("userId is required to claim a post.")

        user = self.store.get_user(user_id)
        if not user:
            raise NotFoundError(f"User '{user_id}' not found. Please log in first.")

        post = self.store.get_post(post_id)
        if not post:
            raise NotFoundError(f"Post '{post_id}' not found.")

        if post.get("createdBy") == user_id:
            raise ForbiddenError("You cannot claim your own post.")

        if post.get("status") == "expired":
            raise ConflictError("expired", "This food offer has expired.")

        if post.get("expiresAt") and post.get("status") == "open":
            if parse_iso(post["expiresAt"]) <= utc_now():
                self.store.mark_post_expired(post_id)
                raise ConflictError("expired", "This food offer has expired.")

        claimed_at = to_iso(utc_now())
        updated = self.store.claim_post(post_id, user, claimed_at)
        return {"post": updated}

    def confirm_post(self, post_id: str, user_id: str) -> dict[str, Any]:
        if not user_id:
            raise ValidationError("userId is required to confirm handover.")

        post = self.store.get_post(post_id)
        if not post:
            raise NotFoundError(f"Post '{post_id}' not found.")

        if post.get("status") != "claimed":
            raise ConflictError(
                "invalid state",
                f"Post cannot be confirmed while status is '{post.get('status')}'.",
            )

        # Receiver confirms receipt, helper receives +1 cup.
        if post.get("type") == "offer":
            receiver_id = post.get("claimedBy")
            helper_id = post.get("createdBy")
        else:
            receiver_id = post.get("createdBy")
            helper_id = post.get("claimedBy")

        if user_id != receiver_id:
            raise ForbiddenError("Only the receiver can confirm handover.")

        if not helper_id:
            raise ConflictError("invalid state", "No helper found on this post.")

        completed_at = to_iso(utc_now())
        updated_post = self.store.confirm_post(post_id, completed_at)
        updated_helper = self.store.adjust_user_cups(helper_id, 1)
        self.store.add_cup_log(
            {
                "logId": new_id("log"),
                "userId": helper_id,
                "postId": post_id,
                "change": 1,
                "reason": f"Helped neighbour with {post.get('item')}",
                "time": completed_at,
            }
        )

        return {
            "post": updated_post,
            "helperId": helper_id,
            "helperCups": int(updated_helper["cups"]),
        }

    def expire_overdue_offers(self) -> dict[str, Any]:
        now = utc_now()
        open_posts = self.store.list_posts(status="open")
        expired_ids: list[str] = []
        for post in open_posts:
            expires_at = post.get("expiresAt")
            if post.get("type") == "offer" and expires_at:
                if parse_iso(expires_at) <= now:
                    if self.store.mark_post_expired(post["postId"]):
                        expired_ids.append(post["postId"])
        return {"expiredCount": len(expired_ids), "expiredPostIds": expired_ids}
