from __future__ import annotations

import os
import threading
import uuid
from abc import ABC, abstractmethod
from typing import Any

from shared.models import DEFAULT_STARTING_CUPS, to_iso, utc_now


class NotFoundError(Exception):
    pass


class ConflictError(Exception):
    def __init__(self, error: str, message: str) -> None:
        super().__init__(message)
        self.error = error
        self.message = message


class ForbiddenError(Exception):
    pass


class ValidationError(Exception):
    pass


class OruCupStore(ABC):
    @abstractmethod
    def get_user(self, user_id: str) -> dict[str, Any] | None:
        raise NotImplementedError

    @abstractmethod
    def create_user(self, user: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def update_user_profile(self, user_id: str, name: str | None, flat: str | None) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def adjust_user_cups(self, user_id: str, delta: int) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def list_users_cups(self, user_ids: set[str]) -> dict[str, int]:
        raise NotImplementedError

    @abstractmethod
    def create_post(self, post: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def get_post(self, post_id: str) -> dict[str, Any] | None:
        raise NotImplementedError

    @abstractmethod
    def list_posts(self, status: str | None = "open") -> list[dict[str, Any]]:
        raise NotImplementedError

    @abstractmethod
    def claim_post(self, post_id: str, user: dict[str, Any], claimed_at: str) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def confirm_post(self, post_id: str, completed_at: str) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def mark_post_expired(self, post_id: str) -> bool:
        raise NotImplementedError

    @abstractmethod
    def add_cup_log(self, entry: dict[str, Any]) -> dict[str, Any]:
        raise NotImplementedError

    @abstractmethod
    def list_cup_logs(self, user_id: str) -> list[dict[str, Any]]:
        raise NotImplementedError


class InMemoryStore(OruCupStore):
    """Thread-safe in-memory store mirroring DynamoDB conditional write semantics."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.users: dict[str, dict[str, Any]] = {}
        self.posts: dict[str, dict[str, Any]] = {}
        self.cup_logs: list[dict[str, Any]] = []

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        with self._lock:
            u = self.users.get(user_id)
            return dict(u) if u else None

    def create_user(self, user: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            if user["userId"] in self.users:
                return dict(self.users[user["userId"]])
            self.users[user["userId"]] = dict(user)
            return dict(user)

    def update_user_profile(self, user_id: str, name: str | None, flat: str | None) -> dict[str, Any]:
        with self._lock:
            if user_id not in self.users:
                raise NotFoundError(f"User {user_id} not found")
            if name:
                self.users[user_id]["name"] = name
            if flat:
                self.users[user_id]["flat"] = flat
            return dict(self.users[user_id])

    def adjust_user_cups(self, user_id: str, delta: int) -> dict[str, Any]:
        with self._lock:
            user = self.users.get(user_id)
            if not user:
                raise NotFoundError(f"User {user_id} not found")
            next_cups = int(user["cups"]) + delta
            if delta < 0 and next_cups < 0:
                raise ConflictError("insufficient cups", "Not enough cups for this operation.")
            user["cups"] = next_cups
            return dict(user)

    def list_users_cups(self, user_ids: set[str]) -> dict[str, int]:
        with self._lock:
            return {
                uid: int(self.users[uid]["cups"])
                for uid in user_ids
                if uid in self.users
            }

    def create_post(self, post: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.posts[post["postId"]] = dict(post)
            return dict(post)

    def get_post(self, post_id: str) -> dict[str, Any] | None:
        with self._lock:
            p = self.posts.get(post_id)
            return dict(p) if p else None

    def list_posts(self, status: str | None = "open") -> list[dict[str, Any]]:
        with self._lock:
            if status and status != "all":
                return [dict(p) for p in self.posts.values() if p.get("status") == status]
            return [dict(p) for p in self.posts.values()]

    def claim_post(self, post_id: str, user: dict[str, Any], claimed_at: str) -> dict[str, Any]:
        with self._lock:
            post = self.posts.get(post_id)
            if not post:
                raise NotFoundError(f"Post {post_id} not found")
            if post["status"] != "open":
                raise ConflictError(
                    "already claimed",
                    "This post has already been claimed or is no longer open.",
                )
            post["status"] = "claimed"
            post["claimedBy"] = user["userId"]
            post["claimedByName"] = user.get("name", "")
            post["claimedByFlat"] = user.get("flat", "")
            post["claimedAt"] = claimed_at
            return dict(post)

    def confirm_post(self, post_id: str, completed_at: str) -> dict[str, Any]:
        with self._lock:
            post = self.posts.get(post_id)
            if not post:
                raise NotFoundError(f"Post {post_id} not found")
            if post["status"] != "claimed":
                raise ConflictError(
                    "invalid state",
                    f"Post cannot be confirmed while status is '{post['status']}'.",
                )
            post["status"] = "completed"
            post["completedAt"] = completed_at
            return dict(post)

    def mark_post_expired(self, post_id: str) -> bool:
        with self._lock:
            post = self.posts.get(post_id)
            if not post or post["status"] != "open":
                return False
            post["status"] = "expired"
            return True

    def add_cup_log(self, entry: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.cup_logs.append(dict(entry))
            return dict(entry)

    def list_cup_logs(self, user_id: str) -> list[dict[str, Any]]:
        with self._lock:
            logs = [dict(x) for x in self.cup_logs if x.get("userId") == user_id]
            logs.sort(key=lambda x: x.get("time", ""), reverse=True)
            return logs


class DynamoDBStore(OruCupStore):
    """AWS DynamoDB adapter using boto3 conditional writes and GSIs."""

    def __init__(self) -> None:
        import boto3
        from botocore.exceptions import ClientError

        self._ClientError = ClientError
        self._ddb = boto3.resource("dynamodb")
        self.users_table = self._ddb.Table(os.environ["USERS_TABLE"])
        self.posts_table = self._ddb.Table(os.environ["POSTS_TABLE"])
        self.cuplog_table = self._ddb.Table(os.environ["CUPLOG_TABLE"])

    def get_user(self, user_id: str) -> dict[str, Any] | None:
        resp = self.users_table.get_item(Key={"userId": user_id})
        return resp.get("Item")

    def create_user(self, user: dict[str, Any]) -> dict[str, Any]:
        try:
            self.users_table.put_item(
                Item=user,
                ConditionExpression="attribute_not_exists(userId)",
            )
            return user
        except self._ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                existing = self.get_user(user["userId"])
                if existing:
                    return existing
            raise

    def update_user_profile(self, user_id: str, name: str | None, flat: str | None) -> dict[str, Any]:
        updates: list[str] = []
        names: dict[str, str] = {}
        values: dict[str, Any] = {}
        if name:
            updates.append("#nm = :nm")
            names["#nm"] = "name"
            values[":nm"] = name
        if flat:
            updates.append("flat = :fl")
            values[":fl"] = flat
        if not updates:
            user = self.get_user(user_id)
            if not user:
                raise NotFoundError(f"User {user_id} not found")
            return user
        try:
            kwargs: dict[str, Any] = {
                "Key": {"userId": user_id},
                "UpdateExpression": "SET " + ", ".join(updates),
                "ConditionExpression": "attribute_exists(userId)",
                "ExpressionAttributeValues": values,
                "ReturnValues": "ALL_NEW",
            }
            if names:
                kwargs["ExpressionAttributeNames"] = names
            resp = self.users_table.update_item(**kwargs)
            return resp["Attributes"]
        except self._ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise NotFoundError(f"User {user_id} not found") from exc
            raise

    def adjust_user_cups(self, user_id: str, delta: int) -> dict[str, Any]:
        kwargs: dict[str, Any] = {
            "Key": {"userId": user_id},
            "UpdateExpression": "ADD cups :delta",
            "ExpressionAttributeValues": {":delta": delta},
            "ReturnValues": "ALL_NEW",
        }
        if delta < 0:
            kwargs["ConditionExpression"] = "attribute_exists(userId) AND cups >= :min_cups"
            kwargs["ExpressionAttributeValues"][":min_cups"] = abs(delta)
        else:
            kwargs["ConditionExpression"] = "attribute_exists(userId)"

        try:
            resp = self.users_table.update_item(**kwargs)
            return resp["Attributes"]
        except self._ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                if not self.get_user(user_id):
                    raise NotFoundError(f"User {user_id} not found") from exc
                raise ConflictError("insufficient cups", "Not enough cups for this operation.") from exc
            raise

    def list_users_cups(self, user_ids: set[str]) -> dict[str, int]:
        if not user_ids:
            return {}
        result: dict[str, int] = {}
        table_name = self.users_table.name
        id_list = list(user_ids)
        for i in range(0, len(id_list), 100):
            chunk = id_list[i : i + 100]
            request_items = {
                table_name: {
                    "Keys": [{"userId": uid} for uid in chunk],
                    "ProjectionExpression": "userId, cups",
                }
            }
            while request_items:
                resp = self._ddb.batch_get_item(RequestItems=request_items)
                for item in resp.get("Responses", {}).get(table_name, []):
                    result[item["userId"]] = int(item.get("cups", DEFAULT_STARTING_CUPS))
                unprocessed = resp.get("UnprocessedKeys", {})
                request_items = unprocessed if unprocessed.get(table_name, {}).get("Keys") else {}
        return result

    def create_post(self, post: dict[str, Any]) -> dict[str, Any]:
        self.posts_table.put_item(Item=post)
        return post

    def get_post(self, post_id: str) -> dict[str, Any] | None:
        resp = self.posts_table.get_item(Key={"postId": post_id})
        return resp.get("Item")

    def list_posts(self, status: str | None = "open") -> list[dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        if status and status != "all":
            items: list[dict[str, Any]] = []
            resp = self.posts_table.query(
                IndexName="StatusCreatedAtIndex",
                KeyConditionExpression=Key("status").eq(status),
            )
            items.extend(resp.get("Items", []))
            while "LastEvaluatedKey" in resp:
                resp = self.posts_table.query(
                    IndexName="StatusCreatedAtIndex",
                    KeyConditionExpression=Key("status").eq(status),
                    ExclusiveStartKey=resp["LastEvaluatedKey"],
                )
                items.extend(resp.get("Items", []))
            return items

        items = []
        resp = self.posts_table.scan()
        items.extend(resp.get("Items", []))
        while "LastEvaluatedKey" in resp:
            resp = self.posts_table.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
            items.extend(resp.get("Items", []))
        return items

    def claim_post(self, post_id: str, user: dict[str, Any], claimed_at: str) -> dict[str, Any]:
        try:
            resp = self.posts_table.update_item(
                Key={"postId": post_id},
                UpdateExpression=(
                    "SET #st = :claimed, claimedBy = :uid, "
                    "claimedByName = :uname, claimedByFlat = :uflat, claimedAt = :cat"
                ),
                ConditionExpression="attribute_exists(postId) AND #st = :open",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":open": "open",
                    ":claimed": "claimed",
                    ":uid": user["userId"],
                    ":uname": user.get("name", ""),
                    ":uflat": user.get("flat", ""),
                    ":cat": claimed_at,
                },
                ReturnValues="ALL_NEW",
            )
            return resp["Attributes"]
        except self._ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                if not self.get_post(post_id):
                    raise NotFoundError(f"Post {post_id} not found") from exc
                raise ConflictError(
                    "already claimed",
                    "This post has already been claimed or is no longer open.",
                ) from exc
            raise

    def confirm_post(self, post_id: str, completed_at: str) -> dict[str, Any]:
        try:
            resp = self.posts_table.update_item(
                Key={"postId": post_id},
                UpdateExpression="SET #st = :completed, completedAt = :cat",
                ConditionExpression="attribute_exists(postId) AND #st = :claimed",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":claimed": "claimed",
                    ":completed": "completed",
                    ":cat": completed_at,
                },
                ReturnValues="ALL_NEW",
            )
            return resp["Attributes"]
        except self._ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                existing = self.get_post(post_id)
                if not existing:
                    raise NotFoundError(f"Post {post_id} not found") from exc
                raise ConflictError(
                    "invalid state",
                    f"Post cannot be confirmed while status is '{existing.get('status')}'.",
                ) from exc
            raise

    def mark_post_expired(self, post_id: str) -> bool:
        try:
            self.posts_table.update_item(
                Key={"postId": post_id},
                UpdateExpression="SET #st = :expired",
                ConditionExpression="#st = :open",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={":open": "open", ":expired": "expired"},
            )
            return True
        except self._ClientError as exc:
            if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def add_cup_log(self, entry: dict[str, Any]) -> dict[str, Any]:
        self.cuplog_table.put_item(Item=entry)
        return entry

    def list_cup_logs(self, user_id: str) -> list[dict[str, Any]]:
        from boto3.dynamodb.conditions import Key

        resp = self.cuplog_table.query(
            IndexName="UserIdTimeIndex",
            KeyConditionExpression=Key("userId").eq(user_id),
            ScanIndexForward=False,
        )
        return resp.get("Items", [])


_default_store: OruCupStore | None = None


def get_store() -> OruCupStore:
    global _default_store
    if _default_store is None:
        backend = os.environ.get("STORAGE_BACKEND", "memory").lower()
        if backend == "dynamodb":
            _default_store = DynamoDBStore()
        else:
            _default_store = InMemoryStore()
    return _default_store


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:8]}"


def make_welcome_log(user_id: str, now_iso: str | None = None) -> dict[str, Any]:
    return {
        "logId": new_id("log"),
        "userId": user_id,
        "postId": "welcome",
        "change": DEFAULT_STARTING_CUPS,
        "reason": "Welcome bonus",
        "time": now_iso or to_iso(utc_now()),
    }
