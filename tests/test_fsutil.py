from pathlib import Path
from unittest.mock import patch

import pytest

from dweather.fsutil import atomic_write


def test_atomic_write_replaces_with_utf8_and_cleans_up(tmp_path: Path):
    path = tmp_path / "target"
    path.write_text("before", encoding="utf-8")
    atomic_write(path, "Zürich\n")
    assert path.read_text(encoding="utf-8") == "Zürich\n"
    assert list(tmp_path.iterdir()) == [path]


def test_atomic_write_leaves_target_and_cleans_up_when_replace_fails(tmp_path: Path):
    path = tmp_path / "target"
    path.write_text("before", encoding="utf-8")
    with (
        patch("dweather.fsutil.os.replace", side_effect=PermissionError("replace failed")),
        pytest.raises(PermissionError, match="replace failed"),
    ):
        atomic_write(path, "after")
    assert path.read_text(encoding="utf-8") == "before"
    assert list(tmp_path.iterdir()) == [path]
