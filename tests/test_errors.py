import json
import unittest
from pathlib import Path

from dweather.errors import CATALOG, error_message, error_response


class ErrorCatalogTests(unittest.TestCase):
    def test_codes_have_messages_actions_and_readme_entries(self):
        readme = (Path(__file__).resolve().parents[1] / "README.md").read_text(encoding="utf-8")
        for code, (status, message, action) in CATALOG.items():
            with self.subTest(code=code):
                self.assertTrue(400 <= status <= 599)
                self.assertTrue(message and action)
                self.assertIn(code, readme)

    def test_path_messages_use_actual_data_directory(self):
        root = (Path(__file__).resolve().parent / "example-data").resolve()
        self.assertIn(str(root / "config.json"), error_message("E_CONFIG_NEWER", root=root))
        self.assertIn(str(root / "config.json"), error_message("E_CONFIG_CORRUPT", root=root))
        self.assertIn(str(root / "logs" / "dweather.log"), error_message("E_GENERAL", root=root))
        self.assertIn(str(root), json.loads(error_response("E_STORAGE", root=root).body)["action"])
        project = Path(__file__).resolve().parents[1]
        for path in (project / "dweather").rglob("*"):
            if path.suffix in {".py", ".js"}:
                self.assertNotIn("the app data folder", path.read_text(encoding="utf-8").lower())


if __name__ == "__main__":
    unittest.main()
