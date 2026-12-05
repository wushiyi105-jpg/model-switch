import unittest
from app import domain


class ModelSwitchTest(unittest.TestCase):
    def test_cheapest_capable_model(self):
        result = domain.create({"task_type": "vision", "budget": "0.02", "latency_sla": "3000", "models": "fast | general,vision | 0.001 | 800\nsmart | vision | 0.01 | 1500"})
        self.assertEqual(result["selected"], "fast")

    def test_no_candidate_rejected(self):
        with self.assertRaises(ValueError):
            domain.create({"task_type": "vision", "budget": "0.001", "latency_sla": "3000", "models": "smart | vision | 0.01 | 1500"})
