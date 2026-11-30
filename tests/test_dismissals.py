import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from dweather.dismissals import read_dismissals, update_dismissals


class DismissalTests(unittest.TestCase):
    def test_dismissals_survive_new_readers_and_can_be_restored(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dismissals.json"
            update_dismissals(path, "dismiss", "alert", "city", "alert-id")
            update_dismissals(path, "dismiss", "notice", "", "notice-id")
            self.assertEqual(read_dismissals(path)["alerts"]["city"], ["alert-id"])
            self.assertEqual(read_dismissals(path)["notices"], ["notice-id"])
            update_dismissals(path, "restore", "alert", "city", "")
            update_dismissals(path, "restore", "notice", "", "notice-id")
            self.assertEqual(
                read_dismissals(path),
                {"version": 1, "alerts": {}, "notices": [], "notice_expiries": {}, "alert_expiries": {}},
            )

    def test_notice_restore_expires_without_revealing_suppressed_notice(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dismissals.json"
            state = update_dismissals(path, "dismiss", "notice", "", "upgrade", 30, now=100)
            self.assertEqual(state["notice_expiries"]["upgrade"], 130)
            with self.assertRaisesRegex(ValueError, "expired"):
                update_dismissals(path, "restore", "notice", "", "upgrade", 30, now=130)
            self.assertIn("upgrade", read_dismissals(path, 30, now=500)["notices"])
            # Changing the setting later cannot resurrect the expired restore option.
            with self.assertRaisesRegex(ValueError, "expired"):
                update_dismissals(path, "restore", "notice", "", "upgrade", 0, now=500)

    def test_legacy_notices_get_one_restore_window_and_zero_never_expires(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dismissals.json"
            path.write_text('{"version":1,"alerts":{},"notices":["legacy"]}', encoding="utf-8")
            self.assertEqual(read_dismissals(path, 20, now=100)["notice_expiries"]["legacy"], 120)
            self.assertEqual(read_dismissals(path, 20, now=200)["notice_expiries"]["legacy"], 120)
            update_dismissals(path, "dismiss", "notice", "", "indefinite", 0, now=100)
            state = update_dismissals(path, "restore", "notice", "", "indefinite", 0, now=999999)
            self.assertNotIn("indefinite", state["notices"])

    def test_restart_expiry_and_advisory_end_are_independent(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dismissals.json"
            active = '["Active",null,null,"1970-01-01T00:03:20Z"]'
            ended = '["Ended",null,null,"1970-01-01T00:01:40Z"]'
            unknown = '["Unknown",null,null,null]'
            for key in (active, ended, unknown):
                update_dismissals(path, "dismiss", "alert", "city", key, now=50)
            update_dismissals(path, "dismiss", "notice", "", "upgrade", 0, now=50)
            state = read_dismissals(path, 0, now=100, restart=True)
            self.assertEqual(state["notice_expiries"]["upgrade"], 100)
            self.assertIn("upgrade", state["notices"])
            self.assertEqual(state["alerts"]["city"], [active, unknown])
            state = read_dismissals(path, 0, now=200)
            self.assertEqual(state["alerts"]["city"], [unknown])

    def test_positive_notice_window_survives_refresh_and_zero_expires_on_refresh(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dismissals.json"
            update_dismissals(path, "dismiss", "notice", "", "timed", 30, now=100)
            self.assertEqual(read_dismissals(path, 30, now=110, restart=True)["notice_expiries"]["timed"], 130)
            self.assertEqual(read_dismissals(path, 0, now=110, restart=True)["notice_expiries"]["timed"], 110)
            self.assertIn("timed", read_dismissals(path, now=111)["notices"])

    def test_advisory_epoch_prunes_naive_end_after_restart(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dismissals.json"
            key = '["Flood",null,null,"1970-01-01T00:01:40"]'
            update_dismissals(path, "dismiss", "alert", "city", key, now=50, end_epoch=100)
            self.assertIn(key, read_dismissals(path, now=99)["alerts"]["city"])
            state = read_dismissals(path, now=100, restart=True)
            self.assertNotIn("city", state["alerts"])
            self.assertNotIn("city", state["alert_expiries"])

    def test_future_or_corrupt_state_is_not_overwritten(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dismissals.json"
            for original in ('{"version":2,"alerts":{},"notices":[]}', "{invalid"):
                path.write_text(original, encoding="utf-8")
                with self.assertRaises(ValueError):
                    update_dismissals(path, "dismiss", "notice", "", "notice-id")
                self.assertEqual(path.read_text(encoding="utf-8"), original)

    def test_invalid_operation_does_not_write(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "dismissals.json"
            with self.assertRaises(ValueError):
                update_dismissals(path, "delete", "alert", "city", "id")
            self.assertFalse(path.exists())


if __name__ == "__main__":
    unittest.main()
