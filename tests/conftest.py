"""Shared fixtures: a seeded database and an output folder per test."""

from __future__ import annotations

from pathlib import Path

import pytest

from weekly_report import store


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """A database with the bundled sample data."""
    path = tmp_path / "data" / "workshop.db"
    conn = store.connect(path)
    try:
        store.load_sample_data(conn)
    finally:
        conn.close()
    return path


@pytest.fixture
def empty_db(tmp_path: Path) -> Path:
    path = tmp_path / "empty" / "workshop.db"
    store.connect(path).close()
    return path


@pytest.fixture
def out_dir(tmp_path: Path) -> Path:
    return tmp_path / "out"
