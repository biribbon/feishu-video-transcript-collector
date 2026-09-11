import unittest

from src import bot_handler


class BotDedupTests(unittest.TestCase):
    def setUp(self):
        bot_handler._seen_messages.clear()

    def test_same_message_is_only_accepted_once(self):
        self.assertTrue(bot_handler._mark_message_seen("msg-1", now=100))
        self.assertFalse(bot_handler._mark_message_seen("msg-1", now=101))

    def test_expired_message_id_can_be_accepted_again(self):
        self.assertTrue(bot_handler._mark_message_seen("msg-1", now=100))
        later = 100 + bot_handler._SEEN_TTL_SECONDS + 1
        self.assertTrue(bot_handler._mark_message_seen("msg-1", now=later))


if __name__ == "__main__":
    unittest.main()
