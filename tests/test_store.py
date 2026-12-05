from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode

import pytest
import store

from app import app


def today_iso() -> str:
    """Today's date as an ISO string, the same way the app records a watering."""
    return datetime.now(tz=timezone.utc).date().isoformat()


def call(path: str) -> tuple[str, dict[str, str], str]:
    """The app's answer to a GET of `path`: status, headers, body."""
    said: dict = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        said["status"], said["headers"] = status, dict(headers)

    body = b"".join(app({"REQUEST_METHOD": "GET", "PATH_INFO": path}, start_response)).decode()
    return said["status"], said["headers"], body


def post(path: str, fields: dict[str, str]) -> tuple[str, dict[str, str], str]:
    """The app's answer to a form POST of `path` with `fields`: status, headers, body."""
    said: dict = {}

    def start_response(status: str, headers: list[tuple[str, str]]) -> None:
        said["status"], said["headers"] = status, dict(headers)

    encoded = urlencode(fields).encode()
    environ = {
        "REQUEST_METHOD": "POST",
        "PATH_INFO": path,
        "CONTENT_TYPE": "application/x-www-form-urlencoded",
        "CONTENT_LENGTH": str(len(encoded)),
        "wsgi.input": BytesIO(encoded),
    }
    body = b"".join(app(environ, start_response)).decode()
    return said["status"], said["headers"], body


def read_plants(dir_path: Path) -> list[dict]:
    """The plant list currently stored as JSON under `dir_path`."""
    return json.loads((dir_path / "plants.json").read_text())


def write_plants(dir_path: Path, plants: list[dict]) -> None:
    """Replace the stored plant list under `dir_path` with `plants`."""
    (dir_path / "plants.json").write_text(json.dumps(plants))


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def test_two_concurrent_waterings_both_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Checks AC-4 and EC-5."""
    call("/")  # seeds plants.json so there is a real plant id to water
    plant_id = read_plants(tmp_path)[0]["id"]
    before_len = len(read_plants(tmp_path)[0]["history"])

    real_load, real_loads = json.load, json.loads
    # Deterministic interleaving, no sleeps: Alice's read (taken while she holds the lock) pauses on
    # `continue_reading` until the test has started Bob's thread. Bob's own `add_watering()` call then
    # blocks on the real `fcntl.flock` (held by Alice) rather than on any wall-clock delay, so the
    # ordering is guaranteed by the lock itself, not by timing.
    reading_started = threading.Event()
    continue_reading = threading.Event()
    paused_once = threading.Event()

    def pause_once() -> None:
        if not paused_once.is_set():
            paused_once.set()
            reading_started.set()
            continue_reading.wait(timeout=5)

    def slow_load(*args: object, **kwargs: object) -> object:
        result = real_load(*args, **kwargs)
        pause_once()
        return result

    def slow_loads(*args: object, **kwargs: object) -> object:
        result = real_loads(*args, **kwargs)
        pause_once()
        return result

    monkeypatch.setattr(json, "load", slow_load)
    monkeypatch.setattr(json, "loads", slow_loads)

    results: dict[str, str] = {}

    def submit(name: str) -> None:
        results[name] = post(f"/water/{plant_id}", {"name": name})[0]

    first = threading.Thread(target=submit, args=("Alice",))
    first.start()
    assert reading_started.wait(timeout=5), "Alice never reached the lock-held read"

    second = threading.Thread(target=submit, args=("Bob",))
    second.start()
    continue_reading.set()  # let Alice finish; Bob stays blocked on the lock until she releases it

    first.join()
    second.join()

    assert results["Alice"] == "303 See Other"
    assert results["Bob"] == "303 See Other"

    plant = next(p for p in read_plants(tmp_path) if p["id"] == plant_id)
    assert len(plant["history"]) == before_len + 2
    assert plant["history"][-2]["name"] == "Alice"
    assert plant["history"][-1]["name"] == "Bob"


def test_watering_added_to_history_alongside_existing(tmp_path: Path) -> None:
    """Checks AC-5."""
    write_plants(tmp_path, [{
        "id": "fig-1",
        "name": "Fig",
        "floor": 1,
        "history": [
            {"date": "2024-01-01", "name": "Nora"},
            {"date": "2024-02-01", "name": "Omar"},
        ],
    }])
    store.add_watering("fig-1", "Priya")
    plant = read_plants(tmp_path)[0]
    assert plant["history"] == [
        {"date": "2024-01-01", "name": "Nora"},
        {"date": "2024-02-01", "name": "Omar"},
        {"date": today_iso(), "name": "Priya"},
    ]


def test_sixth_watering_drops_oldest(tmp_path: Path) -> None:
    """Checks AC-6 and EC-6."""
    history = [{"date": f"2024-01-0{i}", "name": f"Person{i}"} for i in range(1, 6)]
    write_plants(tmp_path, [{"id": "fig-1", "name": "Fig", "floor": 1, "history": history}])
    store.add_watering("fig-1", "NewestPerson")
    plant = read_plants(tmp_path)[0]
    assert len(plant["history"]) == 5
    assert {"date": "2024-01-01", "name": "Person1"} not in plant["history"]
    assert plant["history"][0] == {"date": "2024-01-02", "name": "Person2"}
    assert plant["history"][-1] == {"date": today_iso(), "name": "NewestPerson"}


def test_crash_during_write_leaves_old_file_intact(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Checks EC-8."""
    write_plants(tmp_path, [{
        "id": "fig-1", "name": "Fig", "floor": 1,
        "history": [{"date": "2024-01-01", "name": "Nora"}],
    }])
    before = (tmp_path / "plants.json").read_text()

    def raising_replace(*args: object, **kwargs: object) -> None:
        raise OSError("simulated disk full")

    monkeypatch.setattr(os, "replace", raising_replace)
    with pytest.raises(OSError):
        store.add_watering("fig-1", "Priya")
    assert (tmp_path / "plants.json").read_text() == before


def test_write_exception_releases_lock_for_next_call(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Checks EC-8b and NT-1."""
    write_plants(tmp_path, [{
        "id": "fig-1", "name": "Fig", "floor": 1,
        "history": [{"date": "2024-01-01", "name": "Nora"}],
    }])
    real_replace = os.replace

    def raising_replace(*args: object, **kwargs: object) -> None:
        raise OSError("simulated disk full")

    monkeypatch.setattr(os, "replace", raising_replace)
    with pytest.raises(OSError):
        store.add_watering("fig-1", "Priya")

    monkeypatch.setattr(os, "replace", real_replace)
    store.add_watering("fig-1", "Priya")  # must succeed promptly: the failed call must not hold the lock
    plant = read_plants(tmp_path)[0]
    assert plant["history"][-1] == {"date": today_iso(), "name": "Priya"}
