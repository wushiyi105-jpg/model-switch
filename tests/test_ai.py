import json
import unittest

from app import ai


class AITest(unittest.TestCase):
    def test_parse_judge_and_code_fence(self):
        value = ai.parse_output(
            "judge",
            '```json\n{"verdict":"usable","risk":"low","selected":"fast","fallback":"slow","escalation":"slow",'
            '"rationale":"成本最低且满足约束","confidence":0.82,"findings":[{"qid":"fast","finding":"ok"}],'
            '"missing":[],"next_action":"采用"}\n```',
        )
        self.assertEqual(value["verdict"], "usable")
        self.assertEqual(value["selected"], "fast")
        self.assertEqual(value["fallback"], "slow")
        self.assertEqual(value["confidence"], 0.82)
        self.assertEqual(value["findings"][0]["qid"], "fast")

    def test_parse_judge_rejects_bad_enum_and_findings(self):
        with self.assertRaisesRegex(ai.AIError, "verdict"):
            ai.parse_output("judge", '{"verdict":"yes","risk":"low","selected":"fast"}')
        with self.assertRaisesRegex(ai.AIError, "risk"):
            ai.parse_output("judge", '{"verdict":"usable","risk":"none","selected":"fast"}')
        with self.assertRaisesRegex(ai.AIError, "findings"):
            ai.parse_output("judge", '{"verdict":"usable","risk":"low","selected":"fast","findings":{}}')
        with self.assertRaisesRegex(ai.AIError, "selected"):
            ai.parse_output("judge", '{"verdict":"usable","risk":"low","findings":[]}')

    def test_parse_explain_and_generate_bounds(self):
        explain = ai.parse_output(
            "explain",
            '{"title":"t","body":"b","citations":["a","b"],"uncertainties":["u"]}',
        )
        self.assertEqual(explain["citations"], ["a", "b"])
        generated = ai.parse_output(
            "generate",
            '{"title":"t","body":"b","suggestions":[{"qid":"a","suggestion":"s"},{"bad":1}],"editable":true}',
        )
        self.assertEqual(generated["suggestions"], [{"qid": "a", "suggestion": "s"}])
        with self.assertRaisesRegex(ai.AIError, "suggestions"):
            ai.parse_output("generate", '{"suggestions":{}}')

    def test_parse_observe_only_registered_tools(self):
        value = ai.parse_output("observe", '{"action":"cost_compare","args":{},"reason":"比价"}')
        self.assertEqual(value["action"], "cost_compare")
        with self.assertRaisesRegex(ai.AIError, "未登记工具"):
            ai.parse_output("observe", '{"action":"shell","args":{}}')
        with self.assertRaisesRegex(ai.AIError, "args"):
            ai.parse_output("observe", '{"action":"finish","args":[]}')

    def test_invalid_json_and_unknown_capability(self):
        with self.assertRaisesRegex(ai.AIError, "JSON"):
            ai.parse_output("judge", "not json")
        with self.assertRaisesRegex(ai.AIError, "未知"):
            ai.parse_output("unknown", "{}")

    def test_messages_include_policy_context_and_tools(self):
        item = {
            "id": "a" * 12,
            "result": {
                "topic": "t",
                "task_type": "vision",
                "budget": 0.1,
                "latency_sla": 100,
                "context_tokens": 1000,
                "quality_floor": 50,
                "selected": "fast",
                "fallback": "slow",
                "escalation": "smart",
                "status": "routed",
                "candidates": [],
                "excluded": [],
                "checks": [],
            },
        }
        messages = ai._messages("observe", item, {}, [])
        self.assertEqual(messages[0]["role"], "system")
        payload = json.loads(messages[1]["content"])
        self.assertEqual(payload["task"], "选择下一步路由检查动作")
        self.assertEqual([tool["name"] for tool in payload["tools"]], ["list_excluded", "model_detail", "cost_compare", "finish"])
        self.assertIn("policies", payload["context"])
        self.assertEqual(payload["user_input"], {})

        branched = ai._messages("observe", item, {"branch": "cost"}, [])
        self.assertEqual(json.loads(branched[1]["content"])["user_input"], {"branch": "cost"})


if __name__ == "__main__":
    unittest.main()
