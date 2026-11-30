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

    def test_legacy_copy_is_once_only_and_preserves_originals(self):
        with TemporaryDirectory() as directory:
            project = Path(directory)
            (project / "config.json").write_text('{"theme":"dark"}', encoding="utf-8")
            (project / ".env").write_text("KEY=test\n", encoding="utf-8")
            (project / "cache").mkdir()
            (project / "cache" / "entry.json").write_text("{}", encoding="utf-8")
            with patch.object(paths, "PROJECT_ROOT", project), patch.dict(os.environ, {}, clear=True):
                root = paths.data_root()
                paths.prepare_data(root)
                self.assertEqual((root / "config.json").read_text(), '{"theme":"dark"}')
                self.assertTrue((root / "cache" / "entry.json").exists())
                self.assertTrue((project / ".env").exists())
                (root / "config.json").write_text('{"theme":"light"}', encoding="utf-8")
                paths.prepare_data(root)
                self.assertEqual((root / "config.json").read_text(), '{"theme":"light"}')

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
