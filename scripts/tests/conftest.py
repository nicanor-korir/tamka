"""Pytest setup for scripts/: make scripts/ importable and build fixture trees."""

from __future__ import annotations

import shutil
import sys
from pathlib import Path

import pytest

SCRIPTS_DIR = Path(__file__).resolve().parents[1]
REPO_ROOT = SCRIPTS_DIR.parent
REAL_CONTENT = REPO_ROOT / "content"
VALID_FIXTURE = Path(__file__).resolve().parent / "fixtures" / "valid"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))


@pytest.fixture
def content_tree(tmp_path: Path) -> Path:
    """A minimal valid content tree in tmp_path, using the real content/schema."""
    root = tmp_path / "content"
    shutil.copytree(VALID_FIXTURE, root)
    shutil.copytree(REAL_CONTENT / "schema", root / "schema")
    return root
