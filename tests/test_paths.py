import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from dweather import paths


class DataPathTests(unittest.TestCase):
    def test_configured_port_defaults_and_validates_range(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(paths.configured_port(), 8766)
        for port in ("1", "65535"):
            with self.subTest(port=port), patch.dict(os.environ, {"DWEATHER_PORT": port}):
                self.assertEqual(paths.configured_port(), int(port))
        for port in ("0", "65536"):
            with (
                self.subTest(port=port),
                patch.dict(os.environ, {"DWEATHER_PORT": port}),
                self.assertRaisesRegex(ValueError, "DWEATHER_PORT must be between 1 and 65535"),
            ):
                paths.configured_port()
        with (
            patch.dict(os.environ, {"DWEATHER_PORT": "invalid"}),
            self.assertRaisesRegex(ValueError, "invalid literal for int"),
        ):
            paths.configured_port()

    def test_moves_legacy_files_once_and_prefers_current_data(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            root = project / "data"
            root.mkdir()
            (root / ".legacy-imported").touch()
            (root / "config.json").write_text("current config", encoding="utf-8")
            (root / "config.json.premigration").write_text("backup", encoding="utf-8")
            (project / "config.json").write_text("old config", encoding="utf-8")
            (project / ".env").write_text("KEY=fixture\n", encoding="utf-8")
            (project / "dweather.log").write_text("old log", encoding="utf-8")
            (project / "cache").mkdir()
            (project / "cache" / "entry.json").write_text("{}", encoding="utf-8")
            with patch.object(paths, "PROJECT_ROOT", project), patch.dict(os.environ, {}, clear=True):
                config = paths.config_root(root)
                with self.assertLogs("dweather", level="INFO") as log:
                    paths.prepare_data(root)
                self.assertEqual((config / "config.json").read_text(), "current config")
                self.assertEqual((config / "config.json.premigration").read_text(), "backup")
                self.assertEqual((config / ".env").read_text(), "KEY=fixture\n")
                self.assertFalse((project / ".env").exists())
                self.assertFalse((root / "config.json").exists())
                self.assertFalse((project / "config.json").exists())
                self.assertEqual((root / "legacy-root" / "config.json").read_text(), "old config")
                self.assertEqual((root / "logs" / "dweather.log").read_text(), "old log")
                self.assertFalse((project / "dweather.log").exists())
                self.assertTrue((root / "cache" / "entry.json").exists())
                self.assertNotIn("KEY=fixture", "\n".join(log.output))
                self.assertNotIn("current config", "\n".join(log.output))

                # Removing a new file later must not silently revive its legacy copy.
                (config / "config.json").unlink()
                paths.prepare_data(root)
                self.assertFalse((config / "config.json").exists())
                self.assertFalse((project / "config.json").exists())
                self.assertEqual((root / "legacy-root" / "config.json").read_text(), "old config")

    def test_keeps_both_on_destination_collision(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            root = project / "data"
            config = project / "config"
            config.mkdir()
            (root / "cache").mkdir(parents=True)
            (project / "cache").mkdir()
            (project / "cache" / "old.json").touch()
            (config / ".env").write_text("NEW=fixture")
            (root / ".env").write_text("OLD=fixture")
            with patch.object(paths, "PROJECT_ROOT", project), patch.dict(os.environ, {}, clear=True):
                paths.prepare_data(root)
            self.assertEqual((root / ".env").read_text(), "OLD=fixture")
            self.assertEqual((config / ".env").read_text(), "NEW=fixture")
            self.assertTrue((project / "cache" / "old.json").is_file())
            self.assertFalse((root / "cache" / "old.json").exists())

    def test_identical_root_copy_is_removed_and_differs_are_archived_without_overwrite(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            root = project / "data"
            archive = root / "legacy-root"
            archive.mkdir(parents=True)
            (archive / "config.json").write_bytes(b"previous archive")
            (project / ".env").write_bytes(b"KEY=fixture")
            (root / ".env").write_bytes(b"KEY=fixture")
            (project / "config.json").write_bytes(b"older config")
            (root / "config.json").write_bytes(b"current config")
            with (
                patch.object(paths, "PROJECT_ROOT", project),
                patch.dict(os.environ, {}, clear=True),
                self.assertLogs("dweather", level="INFO") as log,
            ):
                paths.prepare_data(root)
            self.assertFalse((project / ".env").exists())
            self.assertFalse((archive / ".env").exists())
            self.assertEqual((project / "config" / ".env").read_bytes(), b"KEY=fixture")
            self.assertFalse((project / "config.json").exists())
            self.assertEqual((archive / "config.json").read_bytes(), b"previous archive")
            self.assertEqual((archive / "config.json.1").read_bytes(), b"older config")
            self.assertEqual((project / "config" / "config.json").read_bytes(), b"current config")
            self.assertNotIn("KEY=fixture", "\n".join(log.output))
            self.assertNotIn("older config", "\n".join(log.output))

    def test_locked_current_copy_is_retried_without_importing_stale_root_copy(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            root = project / "data"
            root.mkdir()
            current = root / "config.json"
            current.write_text("current config")
            (project / "config.json").write_text("older config")
            (project / ".env").write_text("KEY=fixture")
            move = paths._move_file

            def move_except_locked(source, target):
                if source == current:
                    raise PermissionError("private fixture details")
                return move(source, target)

            with patch.object(paths, "PROJECT_ROOT", project), patch.dict(os.environ, {}, clear=True):
                target = paths.config_root(root)
                with (
                    patch.object(paths, "_move_file", side_effect=move_except_locked),
                    self.assertLogs("dweather", level="WARNING") as log,
                ):
                    paths.prepare_data(root)
                self.assertFalse((root / paths.MIGRATION_MARKER).exists())
                self.assertFalse((target / "config.json").exists())
                self.assertTrue(paths.settings_migration_pending(root, target / "config.json"))
                self.assertTrue((target / ".env").is_file())
                self.assertTrue(current.is_file())
                self.assertTrue((project / "config.json").is_file())
                self.assertNotIn("private fixture details", "\n".join(log.output))
                paths.prepare_data(root)
                self.assertFalse(paths.settings_migration_pending(root, target / "config.json"))
            self.assertTrue((root / paths.MIGRATION_MARKER).is_file())
            self.assertEqual((target / "config.json").read_text(), "current config")
            self.assertEqual((root / "legacy-root" / "config.json").read_text(), "older config")

    def test_defers_locked_server_log_and_preserves_it_if_server_creates_new_log(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "dweather.log"
            old.write_text("old output")
            with (
                patch.object(paths, "_move_file", side_effect=PermissionError),
                self.assertLogs("dweather", level="WARNING"),
            ):
                paths.prepare_data(root)
            self.assertFalse((root / paths.MIGRATION_MARKER).exists())
            logs = paths.logs_root(root)
            (logs / "dweather.log").write_text("new output")
            paths.prepare_data(root)
            self.assertFalse(old.exists())
            self.assertEqual((logs / "dweather.log").read_text(), "new output")
            self.assertEqual((logs / "legacy" / "dweather.log").read_text(), "old output")
            self.assertTrue((root / paths.MIGRATION_MARKER).is_file())

    def test_locked_usage_log_can_stay_in_use_until_the_next_start(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "usage.log"
            old.write_text("old usage")
            with (
                patch.object(paths, "_move_file", side_effect=PermissionError),
                self.assertLogs("dweather", level="WARNING"),
            ):
                self.assertEqual(paths.prepare_usage_log(root), (old, None))
            paths.prepare_data(root)
            self.assertFalse((root / paths.MIGRATION_MARKER).exists())
            target, moved = paths.prepare_usage_log(root)
            paths.prepare_data(root)
            self.assertEqual(moved, old)
            self.assertEqual(target.read_text(), "old usage")
            self.assertTrue((root / paths.MIGRATION_MARKER).is_file())

    def test_neither_source_nor_destination_does_not_create_data_files(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            with patch.object(paths, "PROJECT_ROOT", project), patch.dict(os.environ, {}, clear=True):
                root = paths.data_root()
                paths.prepare_data(root)
                self.assertEqual(list(paths.config_root(root).iterdir()), [])
                self.assertEqual(list(paths.logs_root(root).iterdir()), [])
                self.assertTrue((root / paths.MIGRATION_MARKER).is_file())

    def test_usage_log_moves_before_the_launcher_opens_it(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            old = root / "usage.log"
            old.write_text("old usage")
            target, moved = paths.prepare_usage_log(root)
            self.assertEqual(moved, old)
            self.assertEqual(target, root / "logs" / "usage.log")
            self.assertEqual(target.read_text(), "old usage")
            self.assertFalse(old.exists())

    def test_override_does_not_import_legacy_data(self):
        with TemporaryDirectory() as directory:
            project = Path(directory) / "project"
            project.mkdir()
            (project / ".env").write_text("KEY=test\n", encoding="utf-8")
            target = Path(directory) / "isolated"
            with (
                patch.object(paths, "PROJECT_ROOT", project),
                patch.dict(os.environ, {"DWEATHER_DATA_DIR": str(target)}),
            ):
                paths.prepare_data(paths.data_root())
            self.assertTrue(target.is_dir())
            self.assertFalse((target / ".env").exists())


if __name__ == "__main__":
    unittest.main()
