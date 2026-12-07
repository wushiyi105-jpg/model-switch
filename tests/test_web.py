import http.client
import json
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlencode

from app import domain, server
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


class WebTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "app.db")
        server.STORE = self.store
        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.Handler)
        self.port = self.httpd.server_address[1]
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)
        server.STORE = None
        self.tmp.cleanup()

    def request(self, method, path, form=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        body = urlencode(form or {}).encode("utf-8") if form is not None else None
        headers = {"Content-Type": "application/x-www-form-urlencoded"} if body else {}
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        data = response.read().decode("utf-8")
        status = response.status
        location = response.getheader("Location")
        conn.close()
        return status, location, data

    def create_policy(self):
        status, location, _ = self.request("POST", "/app/policies/create", payload())
        self.assertEqual(status, 303)
        return location.rsplit("/", 1)[-1]

    def route_policy(self):
        policy_id = self.create_policy()
        item = self.store.get(policy_id)
        routed = domain.apply_model_decision(
            item["result"],
            {
                "verdict": "usable",
                "risk": "low",
                "selected": "fast-vision",
                "fallback": "smart-vision",
                "escalation": "smart-vision",
                "rationale": "满足硬约束，成本最低。",
                "confidence": 0.9,
                "findings": [],
                "missing": [],
                "next_action": "采用",
            },
            decided_by_model="synthetic-model",
        )
        self.store.update_result(policy_id, routed, expected_version=int(item["version"]))
        return policy_id

    def test_public_pages_and_health(self):
        for path, needle in (
            ("/", "不是模型越贵"),
            ("/app", "今天该把请求"),
            ("/app/policies", "路由策略"),
            ("/app/policies/new", "新建路由策略"),
            ("/app/ai", "AI 运行记录"),
            ("/app/settings/ai", "模型设置"),
            ("/help", "怎么用"),
        ):
            with self.subTest(path=path):
                status, _, body = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertIn(needle, body)
        status, _, body = self.request("GET", "/api/health")
        self.assertEqual(status, 200)
        self.assertEqual(json.loads(body)["version"], "0.2.3")

    def test_create_detail_and_export_without_key(self):
        policy_id = self.create_policy()
        status, _, body = self.request("GET", f"/app/policies/{policy_id}")
        self.assertEqual(status, 200)
        self.assertIn("fast-vision", body)
        self.assertIn("草稿建议", body)
        self.assertIn("premium-vision", body)
        self.assertIn("成本 $0.030000 超过上限", body)
        status, _, body = self.request("GET", f"/app/policies/{policy_id}/export")
        data = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual(data["record"]["result"]["selected"], "fast-vision")
        self.assertFalse(data["boundary"]["key_material_included"])
        self.assertFalse(data["boundary"]["real_model_sent"])
        self.assertTrue(data["model_provenance"]["requested_never_substituted"])
        self.assertTrue(data["model_provenance"]["unknown_when_absent"])
        self.assertNotIn("sk-test-secret", body)

    def test_invalid_create_and_missing_page(self):
        status, _, body = self.request("POST", "/app/policies/create", {**payload(), "models": "bad"})
        self.assertEqual(status, 400)
        self.assertIn("第 1 行模型格式", body)
        status, _, _ = self.request("GET", "/app/policies/ffffffffffff")
        self.assertEqual(status, 404)

    def test_settings_and_pending_confirmation_drift_returns_409(self):
        policy_id = self.create_policy()
        form = {
            "mode": "byok",
            "base_url": "http://127.0.0.1:9/v1",
            "model_name": "synthetic-model",
            "timeout_seconds": "5",
            "max_output_tokens": "600",
            "daily_limit": "20",
            "api_key": "sk-test-secret",
        }
        status, location, _ = self.request("POST", "/app/settings/ai", form)
        self.assertEqual(status, 303)
        self.assertEqual(location, "/app/settings/ai?saved=1")
        status, _, body = self.request("GET", "/app/settings/ai")
        self.assertNotIn("sk-test-secret", body)
        self.assertIn("已保存，指纹", body)

        status, location, _ = self.request("POST", f"/app/policies/{policy_id}/ai/explain", {"note": "解释一下"})
        self.assertEqual(status, 303)
        self.assertIn("/app/ai/pending/", location)
        pending_id = location.rsplit("/", 1)[-1]
        status, _, body = self.request("GET", f"/app/ai/pending/{pending_id}")
        self.assertEqual(status, 200)
        self.assertIn("确认后再外发", body)
        self.assertIn("/v1/chat/completions", body)
        self.assertNotIn("sk-test-secret", body)

        changed = {**form, "model_name": "changed-model", "api_key": ""}
        self.request("POST", "/app/settings/ai", changed)
        status, _, body = self.request(
            "POST", f"/app/ai/pending/{pending_id}/confirm", {"record_id": policy_id}
        )
        self.assertEqual(status, 409)
        self.assertIn("已变化", body)
        self.assertNotIn("确认并发送", body)
        self.assertEqual(self.store.get_pending(pending_id)["status"], "stale")

    def test_local_ai_creates_run_and_audit_page(self):
        policy_id = self.create_policy()
        status, _, body = self.request("POST", f"/app/policies/{policy_id}/ai/judge", {})
        self.assertEqual(status, 400)
        self.assertIn("模型路由判断不可用", body)
        status, location, _ = self.request("POST", f"/app/policies/{policy_id}/ai/explain", {})
        self.assertEqual(status, 303)
        self.assertIn("/app/ai/runs/", location)
        run_id = location.rsplit("/", 1)[-1]
        status, _, body = self.request("GET", f"/app/ai/runs/{run_id}")
        self.assertEqual(status, 200)
        self.assertIn("路由解释", body)
        status, _, body = self.request("GET", "/app/ai")
        self.assertEqual(status, 200)
        self.assertIn(run_id, body)

    def test_route_execution_preview_and_recorded_failure_without_auto_fallback(self):
        policy_id = self.route_policy()
        self.request("POST", f"/app/policies/{policy_id}/act", {"action": "approve", "note": "罗总"})
        status, _, body = self.request("GET", f"/app/policies/{policy_id}")
        self.assertEqual(status, 200)
        self.assertIn("执行路由请求", body)
        self.assertIn("预览路由请求", body)
        self.request(
            "POST",
            "/app/settings/ai",
            {
                "mode": "byok",
                "base_url": "http://127.0.0.1:9/v1",
                "model_name": "synthetic-model",
                "timeout_seconds": "2",
                "max_output_tokens": "600",
                "daily_limit": "20",
                "api_key": "sk-test-secret",
            },
        )
        status, location, _ = self.request(
            "POST", f"/app/policies/{policy_id}/route/preview", {"input_text": "合成路由输入"}
        )
        self.assertEqual(status, 303)
        pending_id = location.rsplit("/", 1)[-1]
        status, _, body = self.request("GET", f"/app/ai/pending/{pending_id}")
        self.assertEqual(status, 200)
        self.assertIn("路由执行请求", body)
        self.assertIn("fast-vision", body)
        self.assertNotIn("sk-test-secret", body)
        status, location, _ = self.request(
            "POST", f"/app/ai/pending/{pending_id}/confirm", {"record_id": policy_id}
        )
        self.assertEqual(status, 303)
        self.assertIn("/app/ai/runs/", location)
        run_id = location.rsplit("/", 1)[-1]
        status, _, body = self.request("GET", f"/app/ai/runs/{run_id}")
        self.assertEqual(status, 200)
        self.assertIn("路由执行失败", body)
        self.assertIn("实际模型 未知", body)
        self.assertIn("没有自动切换", body)
        self.assertIn("fast-vision", body)

    def test_actions_and_cancel(self):
        policy_id = self.route_policy()
        status, location, _ = self.request(
            "POST", f"/app/policies/{policy_id}/act", {"action": "approve", "note": "罗总"}
        )
        self.assertEqual(status, 303)
        self.assertIn("msg=", location)
        status, _, body = self.request("GET", f"/app/policies/{policy_id}")
        self.assertEqual(status, 200)
        self.assertIn("已采用", body)
        status, _, body = self.request("POST", f"/app/policies/{policy_id}/act", {"action": "archive"})
        self.assertEqual(status, 303)
        self.assertIn("已归档", self.request("GET", f"/app/policies/{policy_id}")[2])


if __name__ == "__main__":
    unittest.main()

