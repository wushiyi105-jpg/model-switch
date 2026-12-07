import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import ai, domain, security
from app.model import ModelResult
from app.store import Store


def payload():
    return {
        "topic": "商品图质检",
        "task_type": "vision",
        "budget": "0.02",
        "latency_sla": "3000",
        "context_tokens": "8192",
        "quality_floor": "70",
        "models": (
            "fast-vision | general,vision | 0.001 | 800 | 8192 | 72\n"
            "smart-vision | vision | 0.010 | 1500 | 32768 | 88\n"
            "premium-vision | vision | 0.030 | 900 | 65536 | 95"
        ),
    }


def make_store(root: Path) -> Store:
    store = Store(root / "app.db")
    store.save_settings(
        {
            "mode": "byok",
            "base_url": "http://127.0.0.1:9/v1",
            "model_name": "synthetic-model",
            "timeout_seconds": "5",
            "max_output_tokens": "600",
            "daily_limit": "20",
        },
        api_key="sk-test-secret",
    )
    return store


class FakeGateway:
    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def complete(self, *, base_url, api_key, model, messages, max_tokens, timeout):
        self.calls.append(
            {"base_url": base_url, "model": model, "messages": messages, "max_tokens": max_tokens, "timeout": timeout}
        )
        response = self.responses.pop(0)
        return ModelResult(content=json.dumps(response, ensure_ascii=False), input_tokens=11, output_tokens=7, latency_ms=3)


class StoreTest(unittest.TestCase):
    def test_migrates_bootstrap_database_and_keeps_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "old.db"
            with sqlite3.connect(path) as conn:
                conn.execute(
                    "CREATE TABLE records (id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL, "
                    "result TEXT NOT NULL, created_at TEXT NOT NULL)"
                )
                conn.execute(
                    "INSERT INTO records VALUES (?, 'route_policy', '{}', '{}', '2026-12-07T00:00:00+00:00')",
                    ("a" * 12,),
                )
            store = Store(path)
            self.assertEqual(store.get("a" * 12)["version"], 0)
            self.assertEqual(store.dashboard()["total"], 1)
            with sqlite3.connect(path) as conn:
                self.assertEqual(conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 3)
                columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_pending)")}
                self.assertIn("context_digest", columns)

    def test_record_versions_and_optimistic_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            updated = store.update_result(item["id"], domain.act(item, "approve", {"note": "罗总"}), expected_version=0)
            self.assertEqual(updated["version"], 1)
            self.assertEqual(updated["result"]["approved_by"], "罗总")
            with self.assertRaisesRegex(ValueError, "发生变化"):
                store.update_result(item["id"], updated["result"], expected_version=0)

    def test_encrypted_key_never_plaintext(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            settings = store.get_settings()
            self.assertTrue(settings["api_key_saved"])
            self.assertEqual(store.get_api_key(), "sk-test-secret")
            with sqlite3.connect(store.path) as conn:
                raw = " ".join(row[0] for row in conn.execute("SELECT value FROM settings"))
            self.assertNotIn("sk-test-secret", raw)
            ciphertext = security.encrypt_secret("sk-test-secret", store.key_path)
            self.assertEqual(security.decrypt_secret(ciphertext, store.key_path), "sk-test-secret")
            self.assertNotEqual(ciphertext, security.encrypt_secret("sk-test-secret", store.key_path))

    def test_confirmation_is_idempotent_and_never_returns_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            pending = ai.preview(store, item, "judge")["pending"]
            gateway = FakeGateway(
                [{"verdict": "usable", "risk": "low", "confidence": 0.8, "findings": [], "missing": [], "next_action": "采用"}]
            )
            run = ai.confirm(store, pending["id"], item, gateway)["run"]
            self.assertEqual(run["output"]["verdict"], "usable")
            self.assertEqual(len(gateway.calls), 1)
            again = ai.confirm(store, pending["id"], item, gateway)["run"]
            self.assertEqual(again["id"], run["id"])
            self.assertEqual(len(gateway.calls), 1)
            self.assertNotIn("sk-test-secret", json.dumps(run, ensure_ascii=False))

    def test_config_drift_invalidates_pending_without_calling_model(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            pending = ai.preview(store, item, "explain")["pending"]
            store.save_settings(
                {
                    "mode": "byok",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model_name": "changed-model",
                    "timeout_seconds": "5",
                    "max_output_tokens": "600",
                    "daily_limit": "20",
                }
            )
            gateway = FakeGateway([{"title": "x", "body": "y", "citations": [], "uncertainties": []}])
            with self.assertRaisesRegex(ValueError, "已变化"):
                ai.confirm(store, pending["id"], item, gateway)
            self.assertEqual(gateway.calls, [])
            self.assertEqual(store.get_pending(pending["id"])["status"], "stale")

    def test_daily_budget_is_atomic_and_second_pending_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            store.save_settings(
                {
                    "mode": "byok",
                    "base_url": "http://127.0.0.1:9/v1",
                    "model_name": "synthetic-model",
                    "timeout_seconds": "5",
                    "max_output_tokens": "600",
                    "daily_limit": "1",
                }
            )
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            first = ai.preview(store, item, "judge")["pending"]
            second = ai.preview(store, item, "explain")["pending"]
            gateway = FakeGateway(
                [
                    {"verdict": "usable", "risk": "low", "confidence": 0.8, "findings": [], "missing": [], "next_action": "采用"},
                ]
            )
            ai.confirm(store, first["id"], item, gateway)
            with self.assertRaisesRegex(ValueError, "上限"):
                ai.confirm(store, second["id"], item, gateway)
            self.assertEqual(store.remote_attempts_today(), 1)

    def test_observation_uses_only_registered_tools_and_finishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            pending = ai.preview(store, item, "observe")["pending"]
            gateway = FakeGateway(
                [
                    {"action": "list_excluded", "args": {}, "reason": "先看淘汰"},
                    {"action": "cost_compare", "args": {}, "reason": "再比成本"},
                    {"action": "finish", "args": {}, "reason": "可以收口"},
                ]
            )
            steps = []
            outcome = ai.confirm(store, pending["id"], item, gateway)
            steps.append(outcome)
            self.assertEqual(outcome["kind"], "pending")
            outcome = ai.confirm(store, outcome["pending"]["id"], item, gateway)
            steps.append(outcome)
            self.assertEqual(outcome["kind"], "pending")
            outcome = ai.confirm(store, outcome["pending"]["id"], item, gateway)
            self.assertEqual(outcome["kind"], "run")
            self.assertEqual([step["tool"] for step in steps if step["kind"] == "pending"], ["list_excluded", "cost_compare"])
            self.assertEqual(outcome["run"]["output"]["steps"][-1]["tool"], "finish")
            with self.assertRaisesRegex(ValueError, "未登记工具"):
                ai.parse_output("observe", '{"action":"shell","args":{}}')

    def test_context_digest_changes_after_record_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            before = store.context_digest()
            store.update_result(item["id"], domain.act(item, "approve", {}), expected_version=0)
            self.assertNotEqual(before, store.context_digest())

    def test_local_mode_saves_four_capability_runs(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            for capability in ("judge", "explain", "generate", "observe"):
                result = ai.preview(store, item, capability)
                self.assertEqual(result["kind"], "run")
            self.assertEqual(store.run_counts()["local"], 4)
            self.assertEqual(len(store.context_digest()), 64)


if __name__ == "__main__":
    unittest.main()
