import unittest
from unittest.mock import Mock, patch
from playwright.sync_api import TimeoutError
from robo import jlsoft

class NavigationRetry(unittest.TestCase):
    def test_timeout_then_success(self):
        page = Mock()
        page.goto.side_effect = [TimeoutError('navigation timeout'), Mock(status=200)]
        with patch.object(jlsoft.time, 'sleep'):
            jlsoft.checked_goto(page, jlsoft.PORTAL)
        self.assertEqual(page.goto.call_count, 2)

    def test_persistent_timeout_is_rejected(self):
        page = Mock()
        page.goto.side_effect = TimeoutError('navigation timeout')
        with patch.object(jlsoft.time, 'sleep'):
            with self.assertRaises(TimeoutError):
                jlsoft.checked_goto(page, jlsoft.PORTAL)
        self.assertEqual(page.goto.call_count, 3)

    def test_transient_503_then_success(self):
        page = Mock()
        page.goto.side_effect = [Mock(status=503), Mock(status=200)]
        with patch.object(jlsoft.time, 'sleep'):
            jlsoft.checked_goto(page, jlsoft.PORTAL)
        self.assertEqual(page.goto.call_count, 2)

    def test_403_is_not_retried(self):
        page = Mock()
        page.goto.return_value = Mock(status=403)
        with patch.object(jlsoft.time, 'sleep'):
            with self.assertRaises(RuntimeError):
                jlsoft.checked_goto(page, jlsoft.PORTAL)
        self.assertEqual(page.goto.call_count, 1)
