import unittest

from app import domain


def payload(**overrides):
    data = {
        "topic": "商品图质检",
        "task_type": "vision",
        "budget": "0.02",
        "latency_sla": "3000",
        "context_tokens": "8192",
        "quality_floor": "70",
        "models": (
            "fast-vision | general,vision | 0.001 | 800 | 8192 | 72\n"
            "smart-vision | vision | 0.010 | 1500 | 32768 | 88\n"
            "premium-vision | vision | 0.030 | 900 | 65536 | 95\n"
            "tiny-text | text | 0.0005 | 300 | 4096 | 60"
        ),
    }
    data.update(overrides)
    return data


class DomainTest(unittest.TestCase):
    def test_cheapest_capable_model_and_roles(self):
        result = domain.create(payload())
        self.assertEqual(result["selected"], "fast-vision")
        self.assertEqual(result["fallback"], "smart-vision")
        self.assertEqual(result["escalation"], "smart-vision")
        self.assertEqual(result["status"], "routed")
        self.assertEqual(len(result["candidates"]), 2)
        self.assertEqual(len(result["excluded"]), 2)
        reasons = {item["name"]: item["reasons"] for item in result["excluded"]}
        self.assertIn("成本", " ".join(reasons["premium-vision"]))
        self.assertIn("vision", " ".join(reasons["tiny-text"]))
        self.assertTrue(all(check["ok"] for check in result["checks"]))

    def test_blocked_policy_is_saved_without_candidate(self):
        result = domain.create(payload(budget="0.0001"))
        self.assertEqual(result["selected"], "")
        self.assertEqual(result["status"], "blocked")
        self.assertEqual(len(result["candidates"]), 0)
        self.assertFalse(next(check for check in result["checks"] if check["id"] == "candidate")["ok"])

    def test_legacy_four_part_model_line(self):
        result = domain.create(payload(models="legacy | vision | 0.001 | 500"))
        self.assertEqual(result["selected"], "legacy")
        self.assertEqual(result["models"][0]["context"], 8192)
        self.assertEqual(result["models"][0]["quality"], 70)

    def test_invalid_model_lines(self):
        cases = [
            ("bad | vision | 0.1", "6 段"),
            ("same | vision | 0.1 | 100 | 8192 | 70\nsame | vision | 0.1 | 100 | 8192 | 70", "重复"),
            ("bad |  | 0.1 | 100 | 8192 | 70", "能力"),
            ("bad | vision | -1 | 100 | 8192 | 70", "成本"),
            ("", "至少"),
        ]
        for raw, expected in cases:
            with self.subTest(raw=raw):
                with self.assertRaisesRegex(ValueError, expected):
                    domain.create(payload(models=raw))

    def test_approve_archive_and_reroute_history(self):
        created = domain.create(payload())
        approved = domain.act({"result": created, "payload": payload()}, "approve", {"note": "罗总"})
        self.assertEqual(approved["status"], "approved")
        self.assertEqual(approved["approved_by"], "罗总")
        rerouted = domain.act({"result": approved, "payload": payload()}, "reroute", {})
        self.assertEqual(rerouted["status"], "routed")
        self.assertEqual(rerouted["history"][0]["selected"], "fast-vision")
        archived = domain.act({"result": approved, "payload": payload()}, "archive", {})
        self.assertEqual(archived["status"], "archived")

    def test_blocked_cannot_be_approved(self):
        created = domain.create(payload(budget="0.0001"))
        with self.assertRaisesRegex(ValueError, "不能采用"):
            domain.act({"result": created, "payload": payload(budget="0.0001")}, "approve", {})

    def test_local_capabilities_and_tools(self):
        result = domain.create(payload())
        item = {"id": "a" * 12, "result": result, "version": 0}
        judge = domain.local_output("judge", item)
        self.assertEqual(judge["verdict"], "needs_tuning")
        explain = domain.local_output("explain", item)
        self.assertIn("fast-vision", explain["body"])
        generated = domain.local_output("generate", item)
        self.assertTrue(generated["editable"])
        observe = domain.local_output("observe", item)
        self.assertEqual(observe["steps"][-1]["tool"], "finish")
        excluded = domain.run_tool(item, "list_excluded")
        self.assertEqual(len(excluded["excluded"]), 2)
        detail = domain.run_tool(item, "model_detail", {"name": "smart-vision"})
        self.assertEqual(detail["model"]["quality"], 88)
        compare = domain.run_tool(item, "cost_compare")
        self.assertEqual(compare["candidates"][0]["name"], "fast-vision")
        with self.assertRaisesRegex(ValueError, "不存在"):
            domain.run_tool(item, "model_detail", {"name": "missing"})

    def test_non_finite_numbers_are_rejected(self):
        cases = [
            ("budget", "nan", "有限数字"),
            ("budget", "inf", "有限数字"),
            ("latency_sla", "1e309", "有限数字"),
            ("context_tokens", "-inf", "有限数字"),
            ("quality_floor", "NaN", "有限数字"),
            ("models", "fast | vision | nan | 100 | 8192 | 70", "有限数字"),
            ("models", "fast | vision | 0.1 | inf | 8192 | 70", "有限数字"),
        ]
        for field, value, expected in cases:
            with self.subTest(field=field, value=value):
                with self.assertRaisesRegex(ValueError, expected):
                    domain.create(payload(**{field: value}))

    def test_scientific_notation_is_accepted(self):
        result = domain.create(payload(budget="2e-2", models="fast | vision | 1e-3 | 8e2 | 8192 | 70"))
        self.assertEqual(result["selected"], "fast")
        self.assertAlmostEqual(result["budget"], 0.02)
        self.assertAlmostEqual(result["models"][0]["cost"], 0.001)

    def test_context_and_snapshot_digest_are_stable(self):
        result = domain.create(payload())
        item = {"id": "a" * 12, "result": result, "version": 0}
        self.assertEqual(domain.snapshot(result)["selected"], "fast-vision")
        self.assertEqual(domain.context_digest([item]), domain.context_digest([item]))
        changed = {**item, "version": 1}
        self.assertNotEqual(domain.context_digest([item]), domain.context_digest([changed]))


if __name__ == "__main__":
    unittest.main()
