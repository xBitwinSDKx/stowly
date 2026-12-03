"""Kurzbeschreibung und Übersicht auf Docker Hub (scripts/dockerhub_description.py, docs/dockerhub.md).

Ohne Netz: Den Ablauf prüft ein Stellvertreter für die Aufrufe bei Docker Hub, den echten Aufruf ein kleiner
Server unter 127.0.0.1. Geprüft wird die Quelle im Repository (Aufbau, Grenzen von Docker Hub, die
Compose-Datei zum Kopieren), der Ablauf beim Setzen und dass der Token in keiner Ausgabe erscheint.
"""

import http.server
import importlib.util
import json
import re
import threading
import urllib.request
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from stowly import config as stowly_config

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "scripts" / "dockerhub_description.py"
USERNAME = "beispiel"
SECRET = "GEHEIM-nur-im-Test-0123456789"
ACCESS = "zugang-nur-im-test.abc.def"
REPOSITORY = "beispiel/stowly"


def load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("dockerhub_description", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


hub = load()


@pytest.fixture(autouse=True)
def only_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    """Kein Test dieser Datei erreicht je Docker Hub: Der echte Aufruf geht nur an 127.0.0.1."""
    real_open = hub._opener.open

    def guarded(request: urllib.request.Request, *args: Any, **kwargs: Any) -> Any:
        if request.host.split(":")[0] != "127.0.0.1":
            pytest.fail(f"Ein Test wollte wirklich ins Netz: {request.get_method()} {request.full_url}")
        return real_open(request, *args, **kwargs)

    monkeypatch.setattr(hub._opener, "open", guarded)


def source(short: str = "Kurz", body: str = "# Stowly\n\nText.\n") -> str:
    return f"---\nshort_description: {short}\n---\n\n{body}"


# --- Die Quelle im Repository -------------------------------------------------------------------


def test_the_source_in_the_repository_fits_docker_hub() -> None:
    short, full = hub.read_source()
    assert 0 < len(short.encode("utf-8")) <= 100
    assert 0 < len(full.encode("utf-8")) <= 25_000
    assert "\n" not in short and '"' not in short
    assert full.startswith("# Stowly\n")
    assert hub.main(["--check"]) == 0


def compose_block(full: str) -> str:
    blocks = re.findall(r"```yaml\n(.*?)```", full, flags=re.DOTALL)
    assert len(blocks) == 1, "genau eine Compose-Datei zum Kopieren"
    return blocks[0]


def test_the_overview_offers_a_compose_file_with_the_published_image() -> None:
    _short, full = hub.read_source()
    compose = compose_block(full)
    images = re.findall(r"^\s*image:\s*(\S+)\s*$", compose, flags=re.MULTILINE)
    assert len(images) == 1 and images[0].endswith("/stowly:latest"), images
    assert "build:" not in compose and "env_file" not in compose
    # Dieselben Ports, die das Image anbietet, und der Datenordner des Images.
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    exposed = re.search(r"^EXPOSE (.+)$", dockerfile, flags=re.MULTILINE)
    assert exposed is not None
    published = re.findall(r'^\s*- "(\d+):(\d+)"', compose, flags=re.MULTILINE)
    assert sorted(inner for _outer, inner in published) == sorted(exposed.group(1).split())
    assert 'VOLUME ["/data"]' in dockerfile
    assert re.search(r"^\s*- stowly-data:/data\s*$", compose, flags=re.MULTILINE)


def test_the_overview_names_exactly_the_variables_the_server_reads() -> None:
    """Die Übersicht nennt genau die Namen, die der Server aus der Umgebung liest (``config.ENVIRONMENT``),
    keinen gestrichenen und keinen erfundenen, und erklärt jeden in einer Zeile ihrer Tabelle. Was die
    Compose-Datei setzt, ist einer davon."""
    _short, full = hub.read_source()
    names = set(re.findall(r"STOWLY_[A-Za-z0-9_]+", full))
    assert names == set(stowly_config.ENVIRONMENT), (
        f"nur in der Übersicht: {sorted(names - set(stowly_config.ENVIRONMENT))}; "
        f"nur im Server: {sorted(set(stowly_config.ENVIRONMENT) - names)}"
    )
    for name in stowly_config.ENVIRONMENT:
        assert f"| `{name}` |" in full, f"keine Zeile der Tabelle für {name}"
    setting = re.findall(r"^\s*- (STOWLY_[A-Za-z0-9_]+)=", compose_block(full), flags=re.MULTILINE)
    assert setting and set(setting) <= set(stowly_config.ENVIRONMENT)


# --- Aufbau und Grenzen -------------------------------------------------------------------------


def test_parse_splits_head_and_overview() -> None:
    short, full = hub.parse(source("Lager für Lebensmittel", "# Stowly\r\n\r\nText.\r\n\r\n"))
    assert short == "Lager für Lebensmittel"
    assert full == "# Stowly\n\nText.\n"


def test_parse_reads_a_source_with_windows_line_ends_and_a_byte_order_mark() -> None:
    text = "﻿" + source("Lager").replace("\n", "\r\n")
    assert hub.parse(text) == ("Lager", "# Stowly\n\nText.\n")


def test_a_quoted_short_description_keeps_the_head_valid_yaml() -> None:
    """Mit „: “ im Text wäre der Kopf ohne Anführungszeichen kein YAML; gesendet wird der Text ohne sie."""
    assert hub.parse(source('"Lager: Etiketten, Scan"'))[0] == "Lager: Etiketten, Scan"
    for wrong in ('"Lager "klein""', '"Lager \\n"'):
        with pytest.raises(hub.Problem, match="Anführungszeichen"):
            hub.parse(source(wrong))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("# Stowly\n", "Kopf"),
        ("---\nshort_description Kurz\n---\n# Stowly\n", "name: wert"),
        ("---\nshort_description: Kurz\ntitle: Stowly\n---\n# Stowly\n", "genau eine Zeile"),
        ("---\ntitle: Stowly\n---\n# Stowly\n", "genau eine Zeile"),
        ("---\nshort_description: Eins\nshort_description: Zwei\n---\n# Stowly\n", "steht doppelt da"),
        (source(short=""), "Kurzbeschreibung ist leer"),
        (source(body="\n \n"), "Übersicht ist leer"),
    ],
)
def test_parse_rejects_a_wrong_source(text: str, expected: str) -> None:
    with pytest.raises(hub.Problem, match=expected):
        hub.parse(text)


def test_the_limits_count_bytes_not_characters() -> None:
    assert hub.parse(source(short="a" * 100))[0] == "a" * 100
    with pytest.raises(hub.Problem, match="101 Bytes"):
        hub.parse(source(short="a" * 101))
    # 51 Umlaute sind 51 Zeichen, aber 102 Bytes.
    with pytest.raises(hub.Problem, match="102 Bytes"):
        hub.parse(source(short="ä" * 51))
    with pytest.raises(hub.Problem, match="höchstens 25000"):
        hub.parse(source(body="# Stowly\n" + "x" * 25_000))


# --- Setzen: der Ablauf, mit einem Stellvertreter für die Aufrufe ------------------------------


class Hub:
    """Docker Hub im Test: nimmt die Aufrufe an und antwortet wie eingestellt."""

    def __init__(
        self,
        *,
        login: int = 200,
        patch: tuple[int, ...] = (200,),
        echo: bool = True,
        get: int = 200,
        keeps: bool = True,
        detail: str = "nicht\nerlaubt",
    ) -> None:
        self.login, self.patch, self.echo, self.get, self.keeps = login, list(patch), echo, get, keeps
        self.detail = detail
        self.calls: list[tuple[str, str, dict[str, str] | None, str | None]] = []
        self.stored: dict[str, str] = {}

    def __call__(
        self, method: str, url: str, body: dict[str, str] | None = None, token: str | None = None
    ) -> tuple[int, Any]:
        self.calls.append((method, url, body, token))
        if method == "POST":
            assert url == "https://hub.docker.com/v2/auth/token"
            assert body == {"identifier": USERNAME, "secret": SECRET}
            return (200, {"access_token": ACCESS}) if self.login == 200 else (self.login, {"detail": "nein"})
        if method == "PATCH":
            assert token == ACCESS and body is not None
            status = self.patch.pop(0)
            if not 200 <= status < 300:
                return status, {"detail": self.detail}
            self.stored = dict(body) if self.keeps else {name: "anders" for name in body}
            return status, (dict(self.stored) if self.echo else None)
        assert method == "GET" and token is None
        return self.get, (dict(self.stored) if self.get == 200 else None)

    def patched(self) -> list[str]:
        return [url for method, url, *_rest in self.calls if method == "PATCH"]


@pytest.fixture
def credentials(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DOCKERHUB_USERNAME", f" {USERNAME}\n")
    monkeypatch.setenv("DOCKERHUB_TOKEN", f" {SECRET}\n")
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)


def use(monkeypatch: pytest.MonkeyPatch, fake: Hub) -> Hub:
    monkeypatch.setattr(hub, "call", fake)
    return fake


ADDRESS = f"https://hub.docker.com/v2/repositories/{REPOSITORY}"


def test_it_logs_in_sets_both_texts_and_checks_the_answer(
    credentials: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = use(monkeypatch, Hub())
    assert hub.main([REPOSITORY]) == 0
    short, full = hub.read_source()
    assert fake.stored == {"description": short, "full_description": full}
    assert [(method, url) for method, url, _body, _token in fake.calls] == [
        ("POST", "https://hub.docker.com/v2/auth/token"),
        ("PATCH", ADDRESS),
    ]
    out = capsys.readouterr()
    assert "gesetzt und nachgeprüft" in out.out
    assert SECRET not in out.out + out.err and ACCESS not in out.out + out.err


@pytest.mark.parametrize("fake", [Hub(echo=False), Hub(patch=(204,), echo=False)])
def test_it_reads_back_when_the_answer_does_not_show_the_texts(
    fake: Hub, credentials: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(monkeypatch, fake)
    assert hub.main([REPOSITORY]) == 0
    assert [(method, url) for method, url, *_rest in fake.calls][1:] == [("PATCH", ADDRESS), ("GET", ADDRESS)]


@pytest.mark.parametrize(
    ("fake", "expected"),
    [
        (Hub(keeps=False), "zeigt aber nicht die gesendeten Texte"),
        (Hub(echo=False, keeps=False), "zeigt aber nicht die gesendeten Texte"),
        (Hub(echo=False, get=429), "nachprüfen ließ sie sich aber nicht (Abruf mit Status 429)"),
    ],
)
def test_an_accepted_change_that_does_not_show_is_a_failure(
    fake: Hub,
    expected: str,
    credentials: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    use(monkeypatch, fake)
    assert hub.main([REPOSITORY]) == 1
    assert expected in capsys.readouterr().err


def test_line_ends_and_outer_blanks_do_not_count_when_comparing() -> None:
    wanted = {"description": "Kurz", "full_description": "# Stowly\n\nText.\n"}
    assert hub._matches({"description": "Kurz ", "full_description": "# Stowly\r\n\r\nText."}, wanted)
    assert not hub._matches({"description": "Kurz", "full_description": "# Stowly\n\nAnders.\n"}, wanted)
    assert not hub._matches({"description": "Kurz"}, wanted)
    assert not hub._matches(None, wanted)


@pytest.mark.parametrize("first", [301, 308, 404, 405, 500])
def test_it_tries_the_address_with_the_trailing_slash_second(
    first: int, credentials: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = use(monkeypatch, Hub(patch=(first, 200)))
    assert hub.main([REPOSITORY]) == 0
    assert fake.patched() == [ADDRESS, f"{ADDRESS}/"]


@pytest.mark.parametrize(
    ("fake", "expected"),
    [
        (
            Hub(patch=(403, 403)),
            'Status 403: nicht erlaubt). Meist fehlt dem Token das Recht "Read, Write, Delete"',
        ),
        (Hub(patch=(401, 401)), "Read, Write, Delete"),
        (Hub(login=401), "lehnt die Anmeldung ab (Status 401: nein)"),
        (Hub(login=500), "Anmeldung ist gescheitert (Status 500: nein)"),
        (Hub(patch=(404, 404)), "kennt das Repository"),
        (Hub(patch=(500, 500)), "Status 500: nicht erlaubt"),
    ],
)
def test_a_refusal_ends_with_one_sentence_and_never_shows_the_token(
    fake: Hub,
    expected: str,
    credentials: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    use(monkeypatch, fake)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert hub.main([REPOSITORY]) == 1
    out = capsys.readouterr()
    assert expected in out.err
    # In GitHub Actions steht derselbe Satz als Annotation in einer Zeile da.
    annotations = [line for line in out.out.splitlines() if line.startswith("::error title=Docker Hub::")]
    assert len(annotations) == 1 and expected in annotations[0]
    assert SECRET not in out.out + out.err and ACCESS not in out.out + out.err


def test_text_from_docker_hub_cannot_leak_the_access_or_pose_as_a_command(
    credentials: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    quoted = f"token {ACCESS} is invalid\n::warning::x \x1b[31m ##[error]y " + "z" * 500
    use(monkeypatch, Hub(patch=(400, 400), detail=quoted))
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert hub.main([REPOSITORY]) == 1
    out = capsys.readouterr()
    text = out.out + out.err
    assert ACCESS not in text and "token *** is invalid" in text
    assert "::warning::" not in text and "##[" not in text and "\x1b" not in text
    assert all(len(line) < 400 for line in text.splitlines())
    assert [line for line in out.out.splitlines() if line.startswith("::")] == [
        line for line in out.out.splitlines() if line.startswith("::error title=Docker Hub::")
    ]


def test_field_errors_of_docker_hub_are_shown() -> None:
    assert hub._detail({"description": ["Zu lang."]}) == ": description: Zu lang."
    assert hub._detail({"message": "  kaputt  "}) == ": kaputt"
    assert hub._detail({"detail": 5}) == "" and hub._detail("<html>") == "" and hub._detail(None) == ""


def test_an_unexpected_error_shows_only_its_kind(
    credentials: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def broken(*_args: Any, **_kwargs: Any) -> tuple[int, Any]:
        raise ValueError(f"Invalid header value b'Bearer {ACCESS}'")

    monkeypatch.setattr(hub, "call", broken)
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert hub.main([REPOSITORY]) == 1
    out = capsys.readouterr()
    assert "Unerwarteter Fehler (ValueError)." in out.err
    assert "::error title=Docker Hub::Unerwarteter Fehler (ValueError)." in out.out
    assert ACCESS not in out.out + out.err


def test_success_is_a_notice_in_github_actions(
    credentials: None, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    use(monkeypatch, Hub())
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    assert hub.main([REPOSITORY]) == 0
    assert (
        f"::notice title=Docker Hub::Docker Hub {REPOSITORY}: gesetzt und nachgeprüft"
        in capsys.readouterr().out
    )


def test_workflow_commands_mask_percent_and_line_ends() -> None:
    assert hub._command_text("100%\r\nfertig") == "100%25%0D%0Afertig"


@pytest.mark.parametrize(
    "repository", [None, "stowly", "Beispiel/stowly", "beispiel/stowly/x", "beispiel/ stowly"]
)
def test_it_wants_a_repository_like_account_name(
    repository: str | None,
    credentials: None,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = use(monkeypatch, Hub())
    assert hub.main([] if repository is None else [repository]) == 1
    assert "<konto>/<name>" in capsys.readouterr().err
    assert fake.calls == []


def test_without_credentials_nothing_is_sent(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = use(monkeypatch, Hub())
    monkeypatch.delenv("DOCKERHUB_USERNAME", raising=False)
    monkeypatch.setenv("DOCKERHUB_TOKEN", "")
    assert hub.main([REPOSITORY]) == 1
    assert "DOCKERHUB_USERNAME und DOCKERHUB_TOKEN fehlen" in capsys.readouterr().err
    assert fake.calls == []


def test_a_wrong_source_is_never_sent(
    credentials: None, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    fake = use(monkeypatch, Hub())
    wrong = tmp_path / "dockerhub.md"
    wrong.write_bytes(source(short="ä" * 51).encode("utf-8"))
    assert hub.main(["--file", str(wrong), REPOSITORY]) == 1
    assert "102 Bytes" in capsys.readouterr().err
    assert fake.calls == []


# --- Der echte Aufruf, gegen einen Server unter 127.0.0.1 --------------------------------------


class Local(http.server.BaseHTTPRequestHandler):
    """Antwortet, was ``server.answer`` zu Methode und Pfad liefert, und merkt sich jede Anfrage."""

    protocol_version = "HTTP/1.1"

    def handle_any(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        self.server.seen.append((self.command, self.path, dict(self.headers.items()), body))  # type: ignore[attr-defined]
        status, headers, payload = self.server.answer(self.command, self.path)  # type: ignore[attr-defined]
        self.send_response(status)
        for name, value in headers.items():
            self.send_header(name, value)
        if "Content-Length" not in headers:
            self.send_header("Content-Length", str(len(payload)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(payload)

    do_GET = do_POST = do_PATCH = handle_any

    def log_message(self, *_args: Any) -> None:
        return None


@pytest.fixture
def local() -> Iterator[http.server.ThreadingHTTPServer]:
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Local)
    server.seen = []  # type: ignore[attr-defined]
    server.answer = lambda _method, _path: (200, {"Content-Type": "application/json"}, b"{}")  # type: ignore[attr-defined]
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def base(server: http.server.ThreadingHTTPServer) -> str:
    return f"http://127.0.0.1:{server.server_address[1]}"


def test_the_real_call_sends_what_docker_hub_expects(local: http.server.ThreadingHTTPServer) -> None:
    local.answer = lambda _method, _path: (  # type: ignore[attr-defined]
        200,
        {"Content-Type": "application/json"},
        json.dumps({"description": "Kurz"}).encode(),
    )
    sent = {"description": "Kurz", "full_description": "Übersicht\n"}
    assert hub.call("PATCH", f"{base(local)}/v2/repositories/{REPOSITORY}", sent, ACCESS) == (
        200,
        {"description": "Kurz"},
    )
    method, path, headers, body = local.seen[0]  # type: ignore[attr-defined]
    assert (method, path) == ("PATCH", f"/v2/repositories/{REPOSITORY}")
    assert headers["Authorization"] == f"Bearer {ACCESS}"
    assert headers["Content-Type"] == "application/json" and headers["Accept"] == "application/json"
    assert json.loads(body.decode("utf-8")) == sent
    # Ohne Zugang und ohne Rumpf: der Abruf zum Nachprüfen.
    hub.call("GET", f"{base(local)}/v2/repositories/{REPOSITORY}")
    method, _path, headers, body = local.seen[1]  # type: ignore[attr-defined]
    assert method == "GET" and "Authorization" not in headers and body == b""


@pytest.mark.parametrize(
    ("status", "headers", "payload", "expected"),
    [
        (403, {"Content-Type": "application/json"}, b'{"detail": "nein"}', (403, {"detail": "nein"})),
        (500, {"Content-Type": "text/html"}, b"<html>kaputt</html>", (500, None)),
        (204, {}, b"", (204, None)),
        (200, {"Content-Type": "application/json"}, b"\xff\xfe", (200, None)),
    ],
)
def test_the_real_call_returns_status_and_json_or_nothing(
    status: int,
    headers: dict[str, str],
    payload: bytes,
    expected: tuple[int, Any],
    local: http.server.ThreadingHTTPServer,
) -> None:
    local.answer = lambda _method, _path: (status, headers, payload)  # type: ignore[attr-defined]
    assert hub.call("PATCH", f"{base(local)}/x", {"a": "b"}, ACCESS) == expected


@pytest.mark.parametrize("method", ["GET", "POST", "PATCH"])
def test_the_real_call_follows_no_redirect(method: str, local: http.server.ThreadingHTTPServer) -> None:
    """Anmeldung und Zugang gingen sonst an die Adresse, die eine Weiterleitung nennt."""
    local.answer = lambda _method, path: (  # type: ignore[attr-defined]
        (302, {"Location": f"{base(local)}/anderswo"}, b"") if path == "/hier" else (200, {}, b"{}")
    )
    body = None if method == "GET" else {"a": "b"}
    assert hub.call(method, f"{base(local)}/hier", body, ACCESS)[0] == 302
    assert [path for _method, path, *_rest in local.seen] == ["/hier"]  # type: ignore[attr-defined]


def test_a_broken_or_missing_answer_is_one_sentence(local: http.server.ThreadingHTTPServer) -> None:
    # Angekündigt sind 100 Bytes, es kommen 5: bei einer guten Antwort und bei einem Fehler.
    for status in (200, 500):
        local.answer = lambda _method, _path, status=status: (status, {"Content-Length": "100"}, b"kurz!")  # type: ignore[attr-defined]
        with pytest.raises(hub.Problem, match=r"antwortet unbrauchbar \(IncompleteRead\)"):
            hub.call("GET", f"{base(local)}/x")
    address = base(local)
    local.shutdown()
    local.server_close()
    with pytest.raises(hub.Problem, match="nicht erreichbar oder antwortet unbrauchbar"):
        hub.call("GET", f"{address}/x")


def test_the_whole_run_against_a_local_docker_hub(
    credentials: None,
    monkeypatch: pytest.MonkeyPatch,
    local: http.server.ThreadingHTTPServer,
    capsys: pytest.CaptureFixture[str],
) -> None:
    stored: dict[str, str] = {}

    def answer(method: str, path: str) -> tuple[int, dict[str, str], bytes]:
        if (method, path) == ("POST", "/v2/auth/token"):
            return 200, {"Content-Type": "application/json"}, json.dumps({"access_token": ACCESS}).encode()
        if path == f"/v2/repositories/{REPOSITORY}" and method == "PATCH":
            stored.update(json.loads(local.seen[-1][3].decode("utf-8")))  # type: ignore[attr-defined]
            return 200, {"Content-Type": "application/json"}, json.dumps({"name": "stowly"}).encode()
        if path == f"/v2/repositories/{REPOSITORY}" and method == "GET":
            return 200, {"Content-Type": "application/json"}, json.dumps(stored).encode()
        return 404, {}, b""

    local.answer = answer  # type: ignore[attr-defined]
    monkeypatch.setattr(hub, "API", base(local))
    assert hub.main([REPOSITORY]) == 0
    short, full = hub.read_source()
    assert stored == {"description": short, "full_description": full}
    seen = local.seen  # type: ignore[attr-defined]
    assert [(method, path) for method, path, *_rest in seen] == [
        ("POST", "/v2/auth/token"),
        ("PATCH", f"/v2/repositories/{REPOSITORY}"),
        ("GET", f"/v2/repositories/{REPOSITORY}"),
    ]
    assert json.loads(seen[0][3].decode("utf-8")) == {"identifier": USERNAME, "secret": SECRET}
    assert "Authorization" not in seen[0][2] and seen[1][2]["Authorization"] == f"Bearer {ACCESS}"
    out = capsys.readouterr()
    assert SECRET not in out.out + out.err and ACCESS not in out.out + out.err


def test_the_guard_of_this_file_refuses_any_other_host() -> None:
    with pytest.raises(pytest.fail.Exception, match="wirklich ins Netz"):
        hub.call("GET", "https://hub.docker.com/v2/repositories/beispiel/stowly")
