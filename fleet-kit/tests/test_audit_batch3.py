import time
import unittest
from unittest import mock

from app import group_chats


class TestAuditBatch3(unittest.TestCase):
    def setUp(self):
        group_chats._list_cache.clear()
        group_chats._list_key_locks.clear()

    def test_expired_cache_entry_dropped_on_sight(self):
        key = ("t1", None)
        group_chats._list_cache[key] = (
            time.monotonic() - group_chats._LIST_CACHE_TTL - 1, [])
        self.assertIsNone(group_chats._list_cache_hit(key))
        self.assertNotIn(key, group_chats._list_cache)

    def test_key_lock_removed_when_idle(self):
        with mock.patch.object(group_chats, "_list_chats_uncached",
                               return_value=[]):
            self.assertEqual(group_chats.list_chats("t1"), [])
        self.assertNotIn(("t1", None), group_chats._list_key_locks)


if __name__ == "__main__":
    unittest.main()
