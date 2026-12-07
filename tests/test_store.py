import json
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app import ai, domain, routing, security
from app.model import ModelError, ModelResult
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


def decision(selected="fast-vision", fallback="smart-vision", escalation="smart-vision"):
    return {
        "verdict": "usable",
        "risk": "low",
        "selected": selected,
        "fallback": fallback,
        "escalation": escalation,
        "rationale": "满足硬约束，按成本与质量取舍。",
        "confidence": 0.9,
        "findings": [],
        "missing": [],
        "next_action": "采用",
    }


def routed(payload_value=None):
    value = payload_value or payload()
    return domain.apply_model_decision(domain.create(value), decision(), decided_by_model="synthetic-model")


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


class RouteGateway:
    def __init__(self, failures=()):
        self.calls = []
        self.failures = set(failures)

    def complete(self, *, base_url, api_key, model, messages, max_tokens, timeout):
        self.calls.append({"base_url": base_url, "model": model, "messages": messages})
        if model in self.failures:
            raise ModelError("合成路由端点失败")
        return ModelResult(content=f"{model} 已处理：{messages[-1]['content']}", input_tokens=13, output_tokens=5, latency_ms=9)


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
                self.assertEqual(conn.execute("SELECT MAX(version) FROM schema_migrations").fetchone()[0], 5)
                pending_columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_pending)")}
                self.assertIn("context_digest", pending_columns)
                run_columns = {row[1] for row in conn.execute("PRAGMA table_info(ai_runs)")}
                self.assertIn("status", run_columns)
                self.assertIn("used_fallback", run_columns)
                self.assertIn("response_model", run_columns)

    def test_record_versions_and_optimistic_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            routed_result = domain.apply_model_decision(item["result"], decision(), decided_by_model="synthetic-model")
            updated = store.update_result(item["id"], routed_result, expected_version=0)
            self.assertEqual(updated["version"], 1)
            self.assertEqual(updated["result"]["decision_source"], "model")
            approved = store.update_result(item["id"], domain.act(updated, "approve", {"note": "罗总"}), expected_version=1)
            self.assertEqual(approved["result"]["approved_by"], "罗总")
            with self.assertRaisesRegex(ValueError, "发生变化"):
                store.update_result(item["id"], approved["result"], expected_version=0)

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
            gateway = FakeGateway([decision()])
            run = ai.confirm(store, pending["id"], item, gateway)["run"]
            self.assertEqual(run["output"]["verdict"], "usable")
            self.assertEqual(run["output"]["applied_selected"], "fast-vision")
            self.assertEqual(store.get(item["id"])["result"]["decision_source"], "model")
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
            first = ai.preview(store, item, "explain")["pending"]
            second = ai.preview(store, item, "judge")["pending"]
            gateway = FakeGateway([{"title": "x", "body": "y", "citations": [], "uncertainties": []}])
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

    def test_route_execution_binds_selected_model_and_records_failure_without_auto_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            approved = domain.act({"result": routed(), "payload": payload()}, "approve", {"note": "罗总"})
            item = store.save(domain.KIND, payload(), approved)
            gateway = RouteGateway(failures={"smart-vision"})

            preview = routing.preview(store, item, {"input_text": "把这张图分成前景和背景"})
            self.assertEqual(preview["pending"]["capability"], "route")
            self.assertEqual(preview["pending"]["model"], "fast-vision")
            run = routing.confirm(store, preview["pending"]["id"], item, gateway)["run"]
            self.assertEqual(run["capability"], "route")
            self.assertEqual(run["status"], "succeeded")
            self.assertEqual(run["requested_model"], "fast-vision")
            self.assertEqual(run["model"], "unknown")
            self.assertEqual(run["response_model"], "")
            self.assertFalse(run["used_fallback"])
            self.assertIn("fast-vision 已处理", run["output"]["content"])

            fallback_preview = routing.preview(
                store, item, {"input_text": "备选演练", "model_name": "smart-vision"}
            )
            failed = routing.confirm(store, fallback_preview["pending"]["id"], item, gateway)["run"]
            self.assertEqual(failed["status"], "failed")
            self.assertEqual(failed["requested_model"], "smart-vision")
            self.assertEqual(failed["model"], "unknown")
            self.assertTrue(failed["used_fallback"])
            self.assertIn("合成路由端点失败", failed["error"])
            self.assertEqual(len(gateway.calls), 2)
            self.assertEqual(store.get_pending(fallback_preview["pending"]["id"])["status"], "failed")
            self.assertEqual(sorted(row["status"] for row in store.list_runs(item["id"])), ["failed", "succeeded"])
            with self.assertRaisesRegex(ValueError, "已处理"):
                routing.confirm(store, fallback_preview["pending"]["id"], item, gateway)

    def test_route_execution_requires_approved_policy_and_byok(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            approved = domain.act({"result": routed(), "payload": payload()}, "approve", {"note": "罗总"})
            item = store.save(domain.KIND, payload(), approved)
            with self.assertRaisesRegex(ValueError, "BYOK"):
                routing.preview(store, item, {"input_text": "hello"})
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
            with self.assertRaisesRegex(ValueError, "主选或备选"):
                routing.preview(store, item, {"input_text": "hello", "model_name": "premium-vision"})

    def test_observation_branches_feed_real_tool_results_into_next_request(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = make_store(Path(tmp))
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            branches = {
                "list_excluded": [
                    {"action": "list_excluded", "args": {}, "reason": "先看淘汰"},
                    {"action": "finish", "args": {}, "reason": "收口"},
                ],
                "cost_compare": [
                    {"action": "cost_compare", "args": {}, "reason": "先比成本"},
                    {"action": "finish", "args": {}, "reason": "收口"},
                ],
            }
            for first_action, responses in branches.items():
                with self.subTest(first_action=first_action):
                    gateway = FakeGateway(responses)
                    pending = ai.preview(store, item, "observe")["pending"]
                    outcome = ai.confirm(store, pending["id"], item, gateway)
                    self.assertEqual(outcome["kind"], "pending")
                    self.assertEqual(outcome["tool"], first_action)
                    second_prompt = json.loads(outcome["pending"]["messages"][1]["content"])
                    self.assertEqual(second_prompt["history"][0]["tool"], first_action)
                    self.assertIn("result", second_prompt["history"][0])
                    if first_action == "list_excluded":
                        self.assertIn("premium-vision", json.dumps(second_prompt["history"][0], ensure_ascii=False))
                    else:
                        self.assertIn("gap_to_cheapest", json.dumps(second_prompt["history"][0], ensure_ascii=False))
                    final = ai.confirm(store, outcome["pending"]["id"], item, gateway)
                    self.assertEqual(final["kind"], "run")
                    self.assertEqual(final["run"]["output"]["steps"][0]["tool"], first_action)

    def test_context_digest_changes_after_record_update(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            before = store.context_digest()
            store.update_result(item["id"], domain.act({**item, "result": routed()}, "approve", {}), expected_version=0)
            self.assertNotEqual(before, store.context_digest())

    def test_local_mode_saves_three_supplementary_runs_and_rejects_judge(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "app.db")
            item = store.save(domain.KIND, payload(), domain.create(payload()))
            with self.assertRaisesRegex(ValueError, "模型路由判断不可用"):
                ai.preview(store, item, "judge")
            for capability in ("explain", "generate", "observe"):
                result = ai.preview(store, item, capability)
                self.assertEqual(result["kind"], "run")
            self.assertEqual(store.run_counts()["local"], 3)
            self.assertEqual(len(store.context_digest()), 64)


if __name__ == "__main__":
    unittest.main()
