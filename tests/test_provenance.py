import tempfile
import unittest
from pathlib import Path

from app import domain, model, routing
from app.store import Store

PAYLOAD = {
    "topic": "商品图质检",
    "task_type": "vision",
    "budget": "0.02",
    "latency_sla": "3000",
    "context_tokens": "8192",
    "quality_floor": "70",
    "models": (
        "fast-vision | general,vision | 0.001 | 800 | 8192 | 72\n"
        "smart-vision | vision | 0.010 | 1500 | 32768 | 88"
    ),
}


class Gateway:
    def __init__(self, response_model="served-model", error=None):
        self.response_model = response_model
        self.error = error

    def complete(self, **kwargs):
        if self.error:
            raise model.ModelError(self.error)
        return model.ModelResult(
            content="合成成功",
            input_tokens=5,
            output_tokens=2,
            latency_ms=7,
            requested_model=str(kwargs["model"]),
            response_model=self.response_model,
        )


class ProvenanceTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name) / "app.db")
        self.store.save_settings(
            {
                "mode": "byok",
                "base_url": "http://127.0.0.1:9/v1",
                "model_name": "synthetic-model",
                "timeout_seconds": "5",
                "max_output_tokens": "200",
                "daily_limit": "10",
            },
            api_key="sk-test",
        )

    def tearDown(self):
        self.tmp.cleanup()

    def approved(self):
        result = domain.apply_model_decision(
            domain.create(PAYLOAD),
            {
                "verdict": "usable",
                "risk": "low",
                "selected": "fast-vision",
                "fallback": "smart-vision",
                "escalation": "smart-vision",
                "rationale": "满足约束",
                "confidence": 0.9,
            },
            decided_by_model="synthetic-model",
        )
        approved = domain.act({"result": result, "payload": PAYLOAD}, "approve", {"note": "罗总"})
        return self.store.save(domain.KIND, PAYLOAD, approved)

    def run_route(self, gateway):
        item = self.approved()
        pending = routing.preview(self.store, item, {"input_text": "合成路由输入"})["pending"]
        return routing.confirm(self.store, pending["id"], item, gateway)["run"]

    def test_response_model_differs_from_request_is_recorded_and_export_ready(self):
        run = self.run_route(Gateway("served-model"))
        self.assertEqual(run["requested_model"], "fast-vision")
        self.assertEqual(run["response_model"], "served-model")
        self.assertEqual(run["model"], "served-model")
        self.assertEqual(run["output"]["actual_model"], "served-model")
        self.assertEqual(run["output"]["actual_model_source"], "response")

    def test_missing_response_model_is_unknown_and_never_echoes_request(self):
        run = self.run_route(Gateway(None))
        self.assertEqual(run["requested_model"], "fast-vision")
        self.assertEqual(run["response_model"], "")
        self.assertEqual(run["model"], "unknown")
        self.assertEqual(run["output"]["actual_model"], "unknown")
        self.assertEqual(run["output"]["actual_model_source"], "unavailable")

    def test_http_failure_records_unknown_actual_model(self):
        run = self.run_route(Gateway(error="合成 HTTP 失败"))
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["requested_model"], "fast-vision")
        self.assertEqual(run["model"], "unknown")
        self.assertEqual(run["output"]["actual_model"], "unknown")
        self.assertFalse(run["used_fallback"])


if __name__ == "__main__":
    unittest.main()
