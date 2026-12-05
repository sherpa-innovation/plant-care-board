from __future__ import annotations

import importlib
import json
import os
import re
from datetime import datetime, timezone
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from urllib.parse import urlencode

import pytest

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


class _FormElements(HTMLParser):
    """Collects every input's `id` and every label's `for`, to check each input is labelled."""

    def __init__(self) -> None:
        super().__init__()
        self.input_ids: list[str] = []
        self.label_fors: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record form-relevant attributes as the parser walks the page."""
        values = dict(attrs)
        if tag == "input" and values.get("type", "text") != "submit" and "id" in values:
            self.input_ids.append(values["id"])
        if tag == "label" and "for" in values:
            self.label_fors.append(values["for"])


@pytest.fixture(autouse=True)
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    return tmp_path


def test_the_home_page_answers() -> None:
    status, headers, body = call("/")
    assert status == "200 OK" and headers["Content-Type"].startswith("text/html") and "<h1>" in body


def test_health_answers_ok() -> None:
    assert call("/health")[0] == "200 OK"


def test_an_unknown_path_is_not_found() -> None:
    assert call("/nope")[0] == "404 Not Found"


def test_board_lists_all_seeded_plants(tmp_path: Path) -> None:
    """Checks AC-1 and EC-9."""
    status, _, body = call("/")
    assert status == "200 OK"
    plants = read_plants(tmp_path)
    assert 10 <= len(plants) <= 14
    floors = set()
    for plant in plants:
        assert plant["floor"] in (1, 2)
        floors.add(plant["floor"])
        assert plant["history"], "a seeded plant must already have an initial watering"
        latest = plant["history"][-1]
        assert plant["name"] in body
        assert latest["date"] in body
        assert latest["name"] in body
    assert floors == {1, 2}


def test_mark_watered_updates_date_and_name(tmp_path: Path) -> None:
    """Checks AC-2."""
    call("/")
    plant_id = read_plants(tmp_path)[0]["id"]
    status, headers, _ = post(f"/water/{plant_id}", {"name": "Priya"})
    assert status == "303 See Other"
    assert headers["Location"] == "/"
    updated = next(p for p in read_plants(tmp_path) if p["id"] == plant_id)
    assert updated["history"][-1] == {"date": today_iso(), "name": "Priya"}


def test_update_visible_on_refresh(tmp_path: Path) -> None:
    """Checks AC-3."""
    call("/")
    plant_id = read_plants(tmp_path)[0]["id"]
    post(f"/water/{plant_id}", {"name": "Omar"})
    _, _, body = call("/")
    assert today_iso() in body
    assert "Omar" in body


def test_no_add_remove_route_exists() -> None:
    """Checks AC-7."""
    call("/")
    for path in ("/plants", "/plants/new", "/add", "/add-plant", "/remove", "/delete", "/plants/delete"):
        status, _, _ = post(path, {"name": "Whatever"})
        assert status == "404 Not Found"
    _, _, body = call("/")
    lowered = body.lower()
    assert "add plant" not in lowered
    assert "remove plant" not in lowered
    assert "delete plant" not in lowered


def test_blank_name_rejected(tmp_path: Path) -> None:
    """Checks AC-9 and EC-1."""
    call("/")
    plant_id = read_plants(tmp_path)[0]["id"]
    before = read_plants(tmp_path)
    for blank in ("", "   "):
        status, _, body = post(f"/water/{plant_id}", {"name": blank})
        assert status == "200 OK"
        assert "a first name is needed" in body.lower()
        assert read_plants(tmp_path) == before


def test_name_without_letters_rejected(tmp_path: Path) -> None:
    """Checks AC-10 and EC-2."""
    call("/")
    plant_id = read_plants(tmp_path)[0]["id"]
    before = read_plants(tmp_path)
    status, _, body = post(f"/water/{plant_id}", {"name": "12345"})
    assert status == "200 OK"
    assert "name must contain a letter" in body.lower()
    assert read_plants(tmp_path) == before


def test_name_too_long_rejected(tmp_path: Path) -> None:
    """Checks AC-10 and EC-3."""
    call("/")
    plant_id = read_plants(tmp_path)[0]["id"]
    before = read_plants(tmp_path)
    status, _, body = post(f"/water/{plant_id}", {"name": "A" * 31})
    assert status == "200 OK"
    assert "name must be at most 30 characters" in body.lower()
    assert read_plants(tmp_path) == before


def test_name_trimmed_when_valid(tmp_path: Path) -> None:
    """Checks AC-10 and EC-4."""
    call("/")
    plant_id = read_plants(tmp_path)[0]["id"]
    status, _, _ = post(f"/water/{plant_id}", {"name": "  Sam  "})
    assert status == "303 See Other"
    updated = next(p for p in read_plants(tmp_path) if p["id"] == plant_id)
    assert updated["history"][-1]["name"] == "Sam"


def test_inputs_have_labels_and_button_size() -> None:
    """Checks AC-11 and EC-13."""
    _, _, body = call("/")
    parser = _FormElements()
    parser.feed(body)
    assert parser.input_ids, "expected at least one labelled name field on the board"
    for input_id in parser.input_ids:
        assert input_id in parser.label_fors
    assert re.search(r"min-height:\s*44px", body)
    assert re.search(r"min-width:\s*44px", body)


def test_no_script_tags_or_custom_widgets() -> None:
    """Checks EC-13."""
    _, _, body = call("/")
    lowered = body.lower()
    assert "<script" not in lowered
    assert 'tabindex="-1"' not in lowered


def test_history_shown_newest_first_and_capped_at_five(tmp_path: Path) -> None:
    """Checks AC-12."""
    call("/")
    plants = read_plants(tmp_path)
    plants[0]["history"] = [
        {"date": "2024-01-01", "name": "Anna"},
        {"date": "2024-01-02", "name": "Beth"},
        {"date": "2024-01-03", "name": "Cara"},
        {"date": "2024-01-04", "name": "Dana"},
        {"date": "2024-01-05", "name": "Elle"},
        {"date": "2024-01-06", "name": "Fran"},
    ]
    write_plants(tmp_path, plants)
    _, _, body = call("/")
    assert "Anna" not in body
    positions = [body.index(name) for name in ("Fran", "Elle", "Dana", "Cara", "Beth")]
    assert positions == sorted(positions)


def test_corrupt_data_file_returns_503(tmp_path: Path) -> None:
    """Checks EC-10."""
    call("/")
    (tmp_path / "plants.json").write_text("{not valid json")
    status, _, body = call("/")
    assert status == "503 Service Unavailable"
    assert "board data is unreadable" in body.lower()
    status, _, _ = post("/water/anything", {"name": "Priya"})
    assert status == "503 Service Unavailable"
    assert (tmp_path / "plants.json").read_text() == "{not valid json"


def test_unknown_plant_id_returns_404() -> None:
    """Checks EC-11."""
    call("/")
    status, _, _ = post("/water/does-not-exist", {"name": "Priya"})
    assert status == "404 Not Found"


def test_unmatched_route_returns_404() -> None:
    """Checks EC-12."""
    assert call("/definitely-not-a-route")[0] == "404 Not Found"
    assert post("/also-not-a-route", {"name": "Priya"})[0] == "404 Not Found"


def test_write_failure_returns_503_and_recovers(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Checks EC-8b."""
    call("/")
    plant_id = read_plants(tmp_path)[0]["id"]
    real_replace = os.replace
    calls = {"count": 0}

    def flaky_replace(*args: object, **kwargs: object) -> None:
        calls["count"] += 1
        if calls["count"] == 1:
            raise OSError("simulated disk failure")
        real_replace(*args, **kwargs)

    monkeypatch.setattr(os, "replace", flaky_replace)
    status, _, _ = post(f"/water/{plant_id}", {"name": "Priya"})
    assert status == "503 Service Unavailable"

    monkeypatch.setattr(os, "replace", real_replace)
    status, _, _ = post(f"/water/{plant_id}", {"name": "Priya"})
    assert status == "303 See Other"
    updated = next(p for p in read_plants(tmp_path) if p["id"] == plant_id)
    assert updated["history"][-1] == {"date": today_iso(), "name": "Priya"}


def test_data_survives_restart(tmp_path: Path) -> None:
    """Checks AC-8 and EC-7."""
    call("/")
    plant_id = read_plants(tmp_path)[0]["id"]
    post(f"/water/{plant_id}", {"name": "Priya"})
    before = read_plants(tmp_path)

    import store

    importlib.reload(store)

    assert read_plants(tmp_path) == before
    status, _, body = call("/")
    assert status == "200 OK"
    assert "Priya" in body
