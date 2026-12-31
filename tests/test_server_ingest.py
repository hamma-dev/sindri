"""Test that the server only re-reads units whose data files changed."""

# Standard library imports
import os
from pathlib import Path
import sys
import types

# Third party imports
import pandas as pd
import pytest


CONFIG_ATTRS = {
    "CALCULATED_COLUMNS": (),
    "DATA_DIR_CLIENT": Path("client"),
    "DATA_DIR_SERVER": Path("server"),
    "DATA_SUBDIR_SERVER": Path("daily"),
    "DATETIME_COLNAME": "time",
    "DATETIME_FORMAT": "%Y-%m-%d %H:%M:%S.%f",
    "GLOB_PATTERN_CLIENT": "*.csv",
    "GLOB_PATTERN_SERVER": "*_????-??-??.csv",
    "UNIT_DIRS_SERVER": [],
    }
UNIT_DIRS = [Path("unit1"), Path("unit2")]


@pytest.fixture()
def process(monkeypatch):
    """Import sindri.process with a stub in place of the system's config."""
    config = types.ModuleType("sindri.config.website")
    vars(config).update(CONFIG_ATTRS)
    monkeypatch.setitem(sys.modules, "sindri.config.website", config)
    monkeypatch.delitem(sys.modules, "sindri.process", raising=False)
    import sindri.process
    yield sindri.process
    sys.modules.pop("sindri.process", None)


@pytest.fixture()
def reads(process, monkeypatch):
    """Record the name of every file read."""
    files_read = []
    read_csv = pd.read_csv

    def _read_csv(path, **kwargs):
        files_read.append(path.name)
        return read_csv(path, **kwargs)

    monkeypatch.setattr(process.pd, "read_csv", _read_csv)
    return files_read


def write_day(data_dir, unit, day, values):
    path = data_dir / unit / "daily" / f"{unit}_2026-12-{day:02}.csv"
    path.parent.mkdir(parents=True, exist_ok=True)
    rows = [f"2026-12-{day:02} 00:{idx:02}:00.000000,{value}"
            for idx, value in enumerate(values)]
    path.write_text("\n".join(["time,value", *rows]) + "\n", encoding="utf-8")
    return path


@pytest.fixture()
def data_dir(tmp_path):
    for unit in ("unit1", "unit2"):
        for day in (1, 2, 3):
            write_day(tmp_path, unit, day, [day])
    return tmp_path


def ingest(process, data_dir, n_days=2):
    data = process.ingest_status_data_server(
        n_days=n_days, data_dir=data_dir, unit_dirs=UNIT_DIRS)
    return {unit: list(unit_data["value"]) for unit, unit_data in data.items()}


def test_unchanged_files_not_reread(process, reads, data_dir):
    first = ingest(process, data_dir)
    assert first == {"unit1": [2, 3], "unit2": [2, 3]}
    assert len(reads) == 4
    assert ingest(process, data_dir) == first
    assert len(reads) == 4


def test_only_changed_unit_reread(process, reads, data_dir):
    ingest(process, data_dir)
    reads.clear()
    write_day(data_dir, "unit1", 3, [3, 4])
    assert ingest(process, data_dir) == {"unit1": [2, 3, 4], "unit2": [2, 3]}
    assert reads == ["unit1_2026-12-02.csv", "unit1_2026-12-03.csv"]


def test_same_size_change_reread(process, data_dir):
    ingest(process, data_dir)
    path = write_day(data_dir, "unit1", 3, [9])
    os.utime(path, ns=(1, 1))
    assert ingest(process, data_dir)["unit1"] == [2, 9]


def test_new_day_replaces_oldest(process, data_dir):
    ingest(process, data_dir)
    write_day(data_dir, "unit1", 4, [4])
    assert ingest(process, data_dir)["unit1"] == [3, 4]


def test_n_days_change_reread(process, data_dir):
    ingest(process, data_dir)
    assert ingest(process, data_dir, n_days=1)["unit1"] == [3]


def test_unit_without_data_skipped_until_it_appears(process, data_dir):
    for path in (data_dir / "unit2" / "daily").iterdir():
        path.unlink()
    assert ingest(process, data_dir) == {"unit1": [2, 3]}
    write_day(data_dir, "unit2", 5, [5])
    assert ingest(process, data_dir)["unit2"] == [5]
