"""Data access for the plant board: the only module that reads or writes `DATA_DIR`.

Keeps one JSON file (`plants.json`) plus a lock file used only as an `fcntl.flock` handle. Writes are
serialized by that lock and land via a temp-file-then-`os.replace()` so a crash never leaves the data
file partially written.
"""

from __future__ import annotations

import fcntl
import json
import os
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

from seed_data import SEEDED_PLANTS

PLANTS_FILENAME = "plants.json"
LOCK_FILENAME = "plants.json.lock"
TEMP_FILENAME = "plants.json.tmp"
MAX_HISTORY = 5


class UnknownPlant(Exception):
    """Raised when a watering is requested for a plant id that isn't in the stored list."""


def data_dir() -> Path:
    """Where the app keeps its data: `DATA_DIR`, else `./data`."""
    return Path(os.environ.get("DATA_DIR", "data"))


def today_iso() -> str:
    """Today's date as an ISO string, the same way a watering is dated."""
    return datetime.now(tz=UTC).date().isoformat()


def _plants_path() -> Path:
    """The path to the stored plant list."""
    return data_dir() / PLANTS_FILENAME


@contextmanager
def _locked() -> Iterator[None]:
    """Hold an exclusive lock across a whole read-modify-write sequence, released even on failure."""
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    with open(directory / LOCK_FILENAME, "w") as lock_file:
        fcntl.flock(lock_file, fcntl.LOCK_EX)
        try:
            yield
        finally:
            fcntl.flock(lock_file, fcntl.LOCK_UN)


def _ensure_seeded() -> None:
    """Write the seeded plant list if no data file exists yet; never reseed over an existing one."""
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    if not _plants_path().exists():
        _write_plants(SEEDED_PLANTS)


def load_plants() -> list[dict]:
    """The current plant list, seeding it first on a true first launch.

    Raises `ValueError` (via `json.JSONDecodeError`) if the data file exists but isn't valid JSON.
    """
    _ensure_seeded()
    return json.loads(_plants_path().read_text())


def _write_plants(plants: list[dict]) -> None:
    """Write `plants` to the data file atomically: a temp file, then a single `os.replace()`."""
    directory = data_dir()
    directory.mkdir(parents=True, exist_ok=True)
    temp_path = directory / TEMP_FILENAME
    temp_path.write_text(json.dumps(plants))
    os.replace(temp_path, directory / PLANTS_FILENAME)


def add_watering(plant_id: str, name: str) -> None:
    """Append today's watering by `name` to `plant_id`, trimmed to the 5 most recent, under lock.

    Raises `UnknownPlant` if `plant_id` isn't in the stored list, `ValueError` if the data file is
    corrupt, or `OSError` if the write itself fails; in every case the lock is still released.
    """
    with _locked():
        plants = load_plants()
        plant = next((p for p in plants if p["id"] == plant_id), None)
        if plant is None:
            raise UnknownPlant(plant_id)
        plant["history"].append({"date": today_iso(), "name": name})
        plant["history"] = plant["history"][-MAX_HISTORY:]
        _write_plants(plants)
