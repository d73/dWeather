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
                self.assertEqual((project / "config.json").read_text(), "old config")
                self.assertEqual((root / "logs" / "dweather.log").read_text(), "old log")
                self.assertFalse((project / "dweather.log").exists())
                self.assertTrue((root / "cache" / "entry.json").exists())
                self.assertNotIn("KEY=fixture", "\n".join(log.output))
                self.assertNotIn("current config", "\n".join(log.output))

                # Removing a new file later must not silently revive its legacy copy.
                (config / "config.json").unlink()
                paths.prepare_data(root)
                self.assertFalse((config / "config.json").exists())
                self.assertEqual((project / "config.json").read_text(), "old config")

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
