import unittest

from app.traffic import TrafficCounters


class TestAuditBatch4(unittest.TestCase):
    def test_odd_status_buckets_do_not_crash(self):
        c = TrafficCounters()
        for status in (0, 99, 100, 101, 200, 404, 599, 700):
            c.record("/tasks", status, 10, 10)
        snap = c.snapshot()
        row = snap["routes"]["/tasks"] if "routes" in snap else None
        self.assertIsNotNone(row)
        total = sum(row[f"status_{n}xx"] for n in (2, 3, 4, 5))
        self.assertEqual(total, 8)


if __name__ == "__main__":
    unittest.main()
