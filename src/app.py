"""The application: a WSGI app serving its pages (gunicorn serves `app:app` in production)."""

from __future__ import annotations

import html
import re
from collections.abc import Callable, Iterable
from urllib.parse import parse_qs

import store

StartResponse = Callable[[str, list[tuple[str, str]]], object]

_HAS_LETTER = re.compile(r"[A-Za-z]")
_MAX_NAME_LENGTH = 30

_STYLE = """
<style>
  body { font-family: sans-serif; margin: 1rem; }
  .plant { border: 1px solid #ccc; border-radius: 6px; padding: 1rem; margin-bottom: 1rem; }
  .plant h2 { margin-top: 0; }
  .history { margin: 0.5rem 0; padding-left: 1.5rem; }
  .error { color: #b00020; font-weight: bold; }
  label { display: block; margin-top: 0.5rem; }
  input[type="text"] { font-size: 1rem; padding: 0.4rem; min-height: 44px; box-sizing: border-box; }
  button { font-size: 1rem; min-width: 44px; min-height: 44px; margin-top: 0.5rem; cursor: pointer; }
</style>
"""


def page(title: str, body: str) -> bytes:
    """A whole HTML page around `body` (already escaped)."""
    return (f"<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>{html.escape(title)}"
            f"</title>{_STYLE}</head><body>{body}</body></html>").encode()


def _validate_name(raw: str) -> tuple[str | None, str | None]:
    """Trim and check a typed name; returns `(clean_name, None)` or `(None, error_message)`."""
    name = raw.strip()
    if not name:
        return None, "A first name is needed."
    if not _HAS_LETTER.search(name):
        return None, "Name must contain a letter."
    if len(name) > _MAX_NAME_LENGTH:
        return None, "Name must be at most 30 characters."
    return name, None


def _render_plant(plant: dict, error: tuple[str, str] | None) -> str:
    """The HTML for one plant: its current state, recent history, and its watering form."""
    plant_id = plant["id"]
    history = plant["history"]
    latest = history[-1]
    error_html = ""
    if error is not None and error[0] == plant_id:
        error_html = f'<p class="error">{html.escape(error[1])}</p>'
    recent = list(reversed(history[-store.MAX_HISTORY:]))
    history_html = "".join(
        f"<li>{html.escape(entry['date'])} — {html.escape(entry['name'])}</li>" for entry in recent
    )
    input_id = f"name-{html.escape(plant_id)}"
    return (
        f'<li class="plant">'
        f'<h2>{html.escape(plant["name"])}</h2>'
        f'<p>Floor {html.escape(str(plant["floor"]))}</p>'
        f'<p>Last watered {html.escape(latest["date"])} by {html.escape(latest["name"])}</p>'
        f'<ol class="history">{history_html}</ol>'
        f'{error_html}'
        f'<form method="post" action="/water/{html.escape(plant_id)}">'
        f'<label for="{input_id}">First name</label>'
        f'<input id="{input_id}" name="name" type="text" maxlength="30">'
        f'<button type="submit">Mark watered today</button>'
        f'</form>'
        f'</li>'
    )


def _render_board(plants: list[dict], error: tuple[str, str] | None) -> str:
    """The HTML for the whole board: all plants, each with its form and history."""
    rows = "".join(_render_plant(plant, error) for plant in plants)
    return f'<h1>Plant Care Board</h1><ul class="plants">{rows}</ul>'


def _respond(start_response: StartResponse, status: str, content_type: str,
             body: bytes, extra_headers: list[tuple[str, str]] | None = None) -> Iterable[bytes]:
    """Send one response: a status line, a `Content-Type` (plus any extra headers), and a body."""
    headers = [("Content-Type", content_type), *(extra_headers or [])]
    start_response(status, headers)
    return [body]


def _not_found(start_response: StartResponse) -> Iterable[bytes]:
    """Answer 404 for an unmatched route or an unknown plant id."""
    return _respond(start_response, "404 Not Found", "text/plain; charset=utf-8", b"not found")


def _service_unavailable(start_response: StartResponse, message: str) -> Iterable[bytes]:
    """Answer 503 with a plain message a person can act on; never a stack trace."""
    return _respond(start_response, "503 Service Unavailable", "text/plain; charset=utf-8", message.encode())


def _board_page(start_response: StartResponse, error: tuple[str, str] | None = None) -> Iterable[bytes]:
    """Render the board (optionally with one plant's validation error) or answer 503 if unreadable."""
    try:
        plants = store.load_plants()
    except ValueError:
        return _service_unavailable(start_response, "board data is unreadable, contact an admin")
    body = _render_board(plants, error)
    return _respond(start_response, "200 OK", "text/html; charset=utf-8", page("Plant Care Board", body))


def _form_name(environ: dict) -> str:
    """The `name` field from a POSTed form body, or an empty string if it wasn't sent."""
    raw_length = environ.get("CONTENT_LENGTH") or ""
    length = int(raw_length) if raw_length.isdigit() else 0
    body = environ["wsgi.input"].read(length) if length else b""
    fields = parse_qs(body.decode())
    return fields.get("name", [""])[0]


def _water(start_response: StartResponse, environ: dict, plant_id: str) -> Iterable[bytes]:
    """Validate and record a watering for `plant_id`, or answer with the reason it was refused."""
    name, message = _validate_name(_form_name(environ))
    if message is not None:
        return _board_page(start_response, error=(plant_id, message))
    try:
        store.add_watering(plant_id, name)
    except store.UnknownPlant:
        return _not_found(start_response)
    except ValueError:
        return _service_unavailable(start_response, "board data is unreadable, contact an admin")
    except OSError:
        return _service_unavailable(start_response, "could not record that watering, please try again")
    start_response("303 See Other", [("Location", "/")])
    return [b""]


def app(environ: dict, start_response: StartResponse) -> Iterable[bytes]:
    """Answer one request: the board, a watering submission, a health check, or 404."""
    method = environ.get("REQUEST_METHOD", "GET")
    path = environ.get("PATH_INFO", "/")
    if method == "GET" and path == "/health":
        return _respond(start_response, "200 OK", "text/plain; charset=utf-8", b"ok")
    if method == "GET" and path == "/":
        return _board_page(start_response)
    if method == "POST" and path.startswith("/water/") and len(path) > len("/water/"):
        return _water(start_response, environ, path[len("/water/"):])
    return _not_found(start_response)


if __name__ == "__main__":
    from wsgiref.simple_server import make_server

    with make_server("", 8000, app) as server:
        server.serve_forever()
