from __future__ import annotations

import json
import sys
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

SRC_DIR = str(Path(__file__).resolve().parent.parent / "src")
if SRC_DIR not in sys.path:
    sys.path.insert(0, SRC_DIR)

from handlers.api import dispatch_request, lambda_handler  # noqa: E402
from local_server import make_handler  # noqa: E402
from shared.models import to_iso, utc_now  # noqa: E402
from shared.service import OruCupService  # noqa: E402
from shared.store import InMemoryStore  # noqa: E402


class OruCupBackendTests(unittest.TestCase):
    def setUp(self) -> None:
        self.store = InMemoryStore()
        self.service = OruCupService(self.store)

    def _req(self, method: str, path: str, body: dict | None = None, query: dict | None = None, headers: dict | None = None):
        res = dispatch_request(
            method=method,
            path=path,
            query_params=query or {},
            headers=headers or {},
            body=body or {},
            service=self.service,
        )
        return res["statusCode"], json.loads(res["body"])

    def test_login_starts_with_3_cups_and_preserves_cups_on_relogin(self) -> None:
        code, data = self._req("POST", "/users/login", {"phone": "+919900000001", "name": "Paati", "flat": "A-101"})
        self.assertEqual(code, 201)
        self.assertEqual(data["user"]["cups"], 3)

        self.store.adjust_user_cups("+919900000001", 2)
        code2, data2 = self._req("POST", "/users/login", {"phone": "+919900000001", "name": "Lakshmi Paati"})
        self.assertEqual(code2, 200)
        self.assertEqual(data2["user"]["cups"], 5)
        self.assertEqual(data2["user"]["name"], "Lakshmi Paati")

        prof_code, prof = self._req("GET", "/users/%2B919900000001")
        self.assertEqual(prof_code, 200)
        self.assertEqual(len(prof["cupHistory"]), 1)
        self.assertEqual(prof["cupHistory"][0]["change"], 3)

    def test_cup_rules_for_normal_urgent_zero_cup_and_offer(self) -> None:
        self._req("POST", "/users/login", {"phone": "u1", "name": "User 1", "flat": "A-1"})

        # Normal request costs 1 cup (3 -> 2)
        c1, d1 = self._req("POST", "/posts", {"userId": "u1", "type": "request", "item": "Eggs", "quantity": "2"})
        self.assertEqual(c1, 201)
        self.assertEqual(d1["userCups"], 2)
        self.assertEqual(d1["post"]["priorityReason"], "2 cups")

        # Urgent request is free (2 -> 2)
        c2, d2 = self._req(
            "POST", "/posts", {"userId": "u1", "type": "request", "item": "Baby food", "quantity": "1", "urgent": True}
        )
        self.assertEqual(c2, 201)
        self.assertEqual(d2["userCups"], 2)
        self.assertEqual(d2["post"]["priorityReason"], "Urgent")

        # Drain remaining 2 cups, then post at 0 cups (still allowed)
        self._req("POST", "/posts", {"userId": "u1", "type": "request", "item": "Salt", "quantity": "1"})
        self._req("POST", "/posts", {"userId": "u1", "type": "request", "item": "Sugar", "quantity": "1"})
        c3, d3 = self._req("POST", "/posts", {"userId": "u1", "type": "request", "item": "Milk", "quantity": "1"})
        self.assertEqual(c3, 201)
        self.assertEqual(d3["userCups"], 0)
        self.assertEqual(d3["post"]["priorityReason"], "0 cups (standard)")

        # Offer is free and includes safety note + expiry
        c4, d4 = self._req("POST", "/posts", {"userId": "u1", "type": "offer", "item": "Sweet Pongal", "quantity": "6"})
        self.assertEqual(c4, 201)
        self.assertEqual(d4["post"]["safetyNote"], "Shared at donor's own risk")
        self.assertIsNotNone(d4["post"]["cookedAt"])
        self.assertIsNotNone(d4["post"]["expiresAt"])

    def test_priority_sorting(self) -> None:
        self._req("POST", "/users/login", {"phone": "low", "name": "Low", "flat": "A-1"})
        self._req("POST", "/users/login", {"phone": "high", "name": "High", "flat": "A-2"})
        self._req("POST", "/users/login", {"phone": "urgent_user", "name": "Urg", "flat": "A-3"})

        self.store.adjust_user_cups("high", 4)  # 7 cups
        self.store.adjust_user_cups("low", -2)  # 1 cup
        self.store.adjust_user_cups("urgent_user", -3)  # 0 cups

        self._req("POST", "/posts", {"userId": "low", "type": "request", "item": "Low Item", "quantity": "1"})
        self._req("POST", "/posts", {"userId": "high", "type": "request", "item": "High Item", "quantity": "1"})
        self._req(
            "POST",
            "/posts",
            {"userId": "urgent_user", "type": "request", "item": "Urgent Item", "quantity": "1", "urgent": True},
        )

        code, listed = self._req("GET", "/posts", query={"type": "request", "status": "open"})
        self.assertEqual(code, 200)
        items = [p["item"] for p in listed["posts"]]
        self.assertEqual(items, ["Urgent Item", "High Item", "Low Item"])
        self.assertEqual(listed["posts"][0]["priorityReason"], "Urgent")
        self.assertEqual(listed["posts"][1]["priorityReason"], "6 cups")
        self.assertEqual(listed["posts"][2]["priorityReason"], "0 cups (standard)")

    def test_claim_lock_and_confirm_award_cups(self) -> None:
        self._req("POST", "/users/login", {"phone": "paati", "name": "Paati", "flat": "A-102"})
        self._req("POST", "/users/login", {"phone": "helper1", "name": "Karthik", "flat": "B-204"})
        self._req("POST", "/users/login", {"phone": "helper2", "name": "Meena", "flat": "C-301"})

        _, created = self._req("POST", "/posts", {"userId": "paati", "type": "request", "item": "Eggs", "quantity": "2"})
        post_id = created["post"]["postId"]

        # Creator cannot claim own post
        own_code, _ = self._req("POST", f"/posts/{post_id}/claim", {"userId": "paati"})
        self.assertEqual(own_code, 403)

        # First claim succeeds
        c1, d1 = self._req("POST", f"/posts/{post_id}/claim", {"userId": "helper1"})
        self.assertEqual(c1, 200)
        self.assertEqual(d1["post"]["status"], "claimed")
        self.assertEqual(d1["post"]["claimedBy"], "helper1")

        # Second claim is blocked
        c2, d2 = self._req("POST", f"/posts/{post_id}/claim", {"userId": "helper2"})
        self.assertEqual(c2, 409)
        self.assertEqual(d2["error"], "already claimed")

        # Non-receiver cannot confirm
        wrong_confirm, _ = self._req("POST", f"/posts/{post_id}/confirm", {"userId": "helper1"})
        self.assertEqual(wrong_confirm, 403)

        # Receiver confirms -> helper1 gets +1 cup (3 -> 4)
        conf_code, conf_data = self._req("POST", f"/posts/{post_id}/confirm", {"userId": "paati"})
        self.assertEqual(conf_code, 200)
        self.assertEqual(conf_data["post"]["status"], "completed")
        self.assertEqual(conf_data["helperId"], "helper1")
        self.assertEqual(conf_data["helperCups"], 4)

        # Second confirm is blocked
        dup_code, _ = self._req("POST", f"/posts/{post_id}/confirm", {"userId": "paati"})
        self.assertEqual(dup_code, 409)

    def test_offer_confirm_awards_creator(self) -> None:
        self._req("POST", "/users/login", {"phone": "donor", "name": "Donor", "flat": "D-1"})
        self._req("POST", "/users/login", {"phone": "taker", "name": "Taker", "flat": "D-2"})

        _, created = self._req("POST", "/posts", {"userId": "donor", "type": "offer", "item": "Pongal", "quantity": "2"})
        post_id = created["post"]["postId"]

        self._req("POST", f"/posts/{post_id}/claim", {"userId": "taker"})
        code, data = self._req("POST", f"/posts/{post_id}/confirm", {"userId": "taker"})
        self.assertEqual(code, 200)
        self.assertEqual(data["helperId"], "donor")
        self.assertEqual(data["helperCups"], 4)

    def test_concurrent_claims_only_one_wins(self) -> None:
        self._req("POST", "/users/login", {"phone": "owner", "name": "Owner", "flat": "A-1"})
        for i in range(8):
            self._req("POST", "/users/login", {"phone": f"n{i}", "name": f"N{i}", "flat": f"B-{i}"})

        _, created = self._req("POST", "/posts", {"userId": "owner", "type": "request", "item": "Rice", "quantity": "1 cup"})
        post_id = created["post"]["postId"]

        def attempt_claim(uid: str) -> int:
            code, _ = self._req("POST", f"/posts/{post_id}/claim", {"userId": uid})
            return code

        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt_claim, [f"n{i}" for i in range(8)]))

        self.assertEqual(results.count(200), 1)
        self.assertEqual(results.count(409), 7)

    def test_offer_expiry(self) -> None:
        self._req("POST", "/users/login", {"phone": "donor", "name": "Donor", "flat": "A-1"})
        self._req("POST", "/users/login", {"phone": "taker", "name": "Taker", "flat": "A-2"})

        past = to_iso(utc_now() - timedelta(minutes=10))
        cooked = to_iso(utc_now() - timedelta(hours=5))
        _, created = self._req(
            "POST",
            "/posts",
            {"userId": "donor", "type": "offer", "item": "Old Payasam", "quantity": "2", "cookedAt": cooked, "expiresAt": past},
        )
        post_id = created["post"]["postId"]

        # Listing open posts expires overdue offer automatically
        _, open_list = self._req("GET", "/posts", query={"status": "open"})
        self.assertEqual(len(open_list["posts"]), 0)

        # Claiming expired offer fails with 409
        claim_code, claim_data = self._req("POST", f"/posts/{post_id}/claim", {"userId": "taker"})
        self.assertEqual(claim_code, 409)
        self.assertEqual(claim_data["error"], "expired")

    def test_lambda_handler_and_local_http_server(self) -> None:
        # API Gateway v2 event shape
        event = {
            "requestContext": {"http": {"method": "GET"}},
            "rawPath": "/health",
        }
        res = lambda_handler(event, None)
        self.assertEqual(res["statusCode"], 200)
        self.assertEqual(json.loads(res["body"])["status"], "ok")

        # Live local ThreadingHTTPServer smoke test
        server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(self.service))
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            with urlopen(f"http://127.0.0.1:{port}/health") as resp:
                self.assertEqual(resp.status, 200)
                self.assertEqual(json.loads(resp.read().decode("utf-8"))["status"], "ok")

            login_req = Request(
                f"http://127.0.0.1:{port}/users/login",
                data=json.dumps({"phone": "+919000000099", "name": "HTTP Test", "flat": "E-5"}).encode("utf-8"),
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urlopen(login_req) as resp:
                self.assertEqual(resp.status, 201)
        except HTTPError as exc:
            self.fail(f"Unexpected HTTP error: {exc}")
        finally:
            server.shutdown()
            server.server_close()


    def test_voice_parse_endpoint(self) -> None:
        code, data = self._req("POST", "/voice/parse", {"transcript": "Two eggs venum"})
        self.assertEqual(code, 200)
        draft = data["draft"]
        self.assertEqual(draft["type"], "request")
        self.assertEqual(draft["quantity"], "2")
        self.assertEqual(draft["item"], "Eggs")
        self.assertFalse(draft["urgent"])
        self.assertIn("Shall I post this?", draft["readBackText"])

        code2, data2 = self._req("POST", "/voice/parse", {"transcript": "Urgent baby milk powder"})
        self.assertEqual(code2, 200)
        self.assertTrue(data2["draft"]["urgent"])

        code3, data3 = self._req("POST", "/voice/parse", {"transcript": "We made too much sweet pongal 6 portions free"})
        self.assertEqual(code3, 200)
        self.assertEqual(data3["draft"]["type"], "offer")
        self.assertEqual(data3["draft"]["quantity"], "6 portions")

    def test_cuplog_records_real_post_id_and_root_route(self) -> None:
        root_code, root_data = self._req("GET", "/")
        self.assertEqual(root_code, 200)
        self.assertIn("endpoints", root_data)

        self._req("POST", "/users/login", {"phone": "log_user", "name": "Log User", "flat": "F-1"})
        c, created = self._req("POST", "/posts", {"userId": "log_user", "type": "request", "item": "Salt", "quantity": "1"})
        self.assertEqual(c, 201)
        post_id = created["post"]["postId"]

        _, prof = self._req("GET", "/users/log_user")
        deduct_logs = [entry for entry in prof["cupHistory"] if entry["change"] == -1]
        self.assertEqual(len(deduct_logs), 1)
        self.assertEqual(deduct_logs[0]["postId"], post_id)

    def test_dynamodb_update_user_profile_omits_empty_expression_attribute_names(self) -> None:
        from shared.store import DynamoDBStore

        captured_kwargs: list[dict] = []

        class FakeUsersTable:
            def update_item(self, **kwargs):
                captured_kwargs.append(kwargs)
                return {"Attributes": {"userId": "u1", "flat": "B-202"}}

        fake_store = DynamoDBStore.__new__(DynamoDBStore)
        fake_store._ClientError = Exception
        fake_store.users_table = FakeUsersTable()

        updated = fake_store.update_user_profile("u1", None, "B-202")
        self.assertEqual(updated["flat"], "B-202")
        self.assertNotIn("ExpressionAttributeNames", captured_kwargs[0])

    def test_urgent_string_parsing_and_base64_lambda_body(self) -> None:
        import base64

        self._req("POST", "/users/login", {"phone": "bool_u", "name": "Bool User", "flat": "G-1"})
        c1, d1 = self._req(
            "POST",
            "/posts",
            {"userId": "bool_u", "type": "request", "item": "Milk", "quantity": "1", "urgent": "false"},
        )
        self.assertEqual(c1, 201)
        self.assertFalse(d1["post"]["urgent"])
        self.assertEqual(d1["userCups"], 2)

        bad_c, _ = self._req(
            "POST",
            "/posts",
            {"userId": "bool_u", "type": "request", "item": "Milk", "quantity": "1", "urgent": "maybe"},
        )
        self.assertEqual(bad_c, 400)

        root_c, root_d = self._req("GET", "/")
        self.assertEqual(root_c, 200)
        self.assertIn("POST /voice/parse", root_d["endpoints"])

        encoded = base64.b64encode(json.dumps({"transcript": "Two eggs venum"}).encode("utf-8")).decode("utf-8")
        res = lambda_handler(
            {
                "requestContext": {"http": {"method": "POST"}},
                "rawPath": "/voice/parse",
                "isBase64Encoded": True,
                "body": encoded,
            },
            None,
        )
        self.assertEqual(res["statusCode"], 200)
        self.assertEqual(json.loads(res["body"])["draft"]["item"], "Eggs")

    def test_dynamodb_list_users_cups_batches_with_unprocessed_keys(self) -> None:
        from shared.store import DynamoDBStore

        calls = {"count": 0}

        class FakeTable:
            name = "UsersTable"

        class FakeDdb:
            def batch_get_item(self, RequestItems):
                calls["count"] += 1
                if calls["count"] == 1:
                    return {
                        "Responses": {"UsersTable": [{"userId": "u1", "cups": 5}]},
                        "UnprocessedKeys": {"UsersTable": {"Keys": [{"userId": "u2"}]}},
                    }
                return {
                    "Responses": {"UsersTable": [{"userId": "u2", "cups": 1}]},
                    "UnprocessedKeys": {},
                }

        fake_store = DynamoDBStore.__new__(DynamoDBStore)
        fake_store._ddb = FakeDdb()
        fake_store.users_table = FakeTable()

        cups_map = fake_store.list_users_cups({"u1", "u2"})
        self.assertEqual(cups_map, {"u1": 5, "u2": 1})
        self.assertEqual(calls["count"], 2)

    def test_null_fields_from_frontend_and_voice_agent(self) -> None:
        code, login_data = self._req(
            "POST",
            "/users/login",
            {"phone": "null_u", "name": None, "flat": None},
        )
        self.assertEqual(code, 201)
        self.assertEqual(login_data["user"]["name"], "Resident")
        self.assertEqual(login_data["user"]["flat"], "")

        c, created = self._req(
            "POST",
            "/posts",
            {
                "userId": "null_u",
                "type": "request",
                "item": "Eggs",
                "quantity": None,
                "urgent": False,
                "notes": None,
            },
        )
        self.assertEqual(c, 201)
        self.assertEqual(created["post"]["quantity"], "1")
        self.assertIsNone(created["post"]["notes"])


if __name__ == "__main__":
    unittest.main()
