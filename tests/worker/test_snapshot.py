"""Snapshot worker tests. Recorded fixtures and httpx.MockTransport only."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from voice_ai.naviguide.longitude import wrap_lon
from voice_ai.naviguide.spoken_guard import expand_spoken_units
from voice_ai.worker import (
    SNAPSHOT_NAMES,
    USER_AGENT,
    assert_read_only,
    gfs_cycle_id,
    main,
    read_snapshot,
    read_snapshots,
    run_snapshot,
)
from voice_ai.worker.snapshot import (
    FILM_PATH,
    GRIB_PATH,
    POSITION_PATH,
    TIMEOUT,
    ReadOnlyViolation,
)

WORKER_FIXTURES = Path(__file__).resolve().parent / "fixtures"
FILM_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "naviguide"

NOW = datetime(2026, 12, 2, 7, 30, tzinfo=UTC)
CYCLE = "2026-12-02T06:00:00Z"
FETCHED_AT = "2026-12-02T07:30:00Z"
BASE = "http://naviguide.test"
REQUIRED_KEYS = {"source", "fetched_at", "naviguide_cycle", "stale", "payload"}


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


WRITTEN = _load(FILM_FIXTURES / "film_integral_written_2026-10-29.json")
RAW_FILM = _load(FILM_FIXTURES / "film_150_raw_2026-10-29.json")
POSITION = _load(WORKER_FIXTURES / "position_at.json")
WAVE = _load(WORKER_FIXTURES / "wave.json")
CURRENT = _load(WORKER_FIXTURES / "current.json")
GRIB = _load(WORKER_FIXTURES / "grib.json")
FILM_EN_RAW = _load(WORKER_FIXTURES / "film_en_raw.json")


def _route(request: httpx.Request, mode: str) -> httpx.Response:
    path = request.url.path
    if path == FILM_PATH:
        return _film_response(request, mode)
    if path == POSITION_PATH:
        if mode == "fail":
            return _denied()
        return httpx.Response(200, json=POSITION)
    if path == GRIB_PATH:
        if mode == "fail":
            return _denied()
        return httpx.Response(200, json=GRIB)
    if path == "/wave":
        if mode == "fail":
            return _denied()
        return httpx.Response(200, json=WAVE)
    if path == "/current":
        if mode == "fail":
            return _denied()
        return httpx.Response(200, json=CURRENT)
    raise AssertionError(f"unexpected {request.method} {path}")


def _denied() -> httpx.Response:
    return httpx.Response(503, json={"token": "supersecret", "password": "hunter2"})


def _film_response(request: httpx.Request, mode: str) -> httpx.Response:
    lang = request.url.params["lang"]
    style = request.url.params["style"]
    if mode == "fail":
        if lang == "fr" and style == "raw":
            raise httpx.ConnectError("upstream password=hunter2 failed")
        return _denied()
    if mode == "fallback":
        if style == "written":
            if lang == "en":
                return httpx.Response(200, json={"chapters": [], "status": "preparing"})
            return _denied()
        if lang == "en":
            return httpx.Response(200, json=FILM_EN_RAW)
        return httpx.Response(200, json=RAW_FILM)
    if style != "written":
        return httpx.Response(500, json={"error": "raw style was not expected"})
    return httpx.Response(
        200,
        json={
            "chapters": WRITTEN[lang]["chapters"],
            "style": "written",
            "targetSeconds": 150,
            "status": "ready",
        },
    )


def _client(mode: str = "ok") -> tuple[httpx.Client, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _route(request, mode)

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def _assert_read_only_traffic(requests: list[httpx.Request]) -> None:
    assert requests, "expected the run to call NAVIGUIDE"
    for request in requests:
        assert_read_only(request.method, request.url.path)
        assert request.headers["user-agent"] == USER_AGENT
        assert "admin" not in request.url.path.lower()
        assert not (request.method == "POST" and request.url.path.rstrip("/") == FILM_PATH)


def _assert_no_secrets(directory: Path) -> None:
    for path in directory.iterdir():
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        assert "supersecret" not in text
        assert "hunter2" not in text


def _chapters_match(stored: list[dict], expected: list[dict], lang: str) -> None:
    assert stored, "film snapshot must keep chapters"
    assert len(stored) == len(expected)
    for got, src in zip(stored, expected, strict=True):
        assert {"id", "tA", "tB", "text"} <= set(got)
        assert "anchors" not in got
        assert got["id"] == src["id"]
        assert got["tA"] == src["tA"]
        assert got["tB"] == src["tB"]
        assert got["text"] == expand_spoken_units(src["text"], lang)


def test_read_only_guard_refuses_film_write_and_admin() -> None:
    assert_read_only("GET", "/voyage/official/film")
    assert_read_only("GET", "/voyage/official/grib")
    assert_read_only("GET", "/voyage/official/at")
    assert_read_only("POST", "/wave")
    assert_read_only("POST", "/current")
    with pytest.raises(ReadOnlyViolation):
        assert_read_only("POST", "/voyage/official/film")
    with pytest.raises(ReadOnlyViolation):
        assert_read_only("POST", "/voyage/official/grib")
    with pytest.raises(ReadOnlyViolation):
        assert_read_only("GET", "/admin/voyage")
    with pytest.raises(ReadOnlyViolation):
        assert_read_only("DELETE", "/wave")


def test_timeouts_are_explicit() -> None:
    assert TIMEOUT.connect == 5.0
    assert TIMEOUT.read == 30.0
    assert TIMEOUT.write == 10.0
    assert TIMEOUT.pool == 5.0


@pytest.mark.parametrize(
    ("stamp", "cycle"),
    [
        ("2026-12-02T00:00:00+00:00", "2026-12-02T00:00:00Z"),
        ("2026-12-02T05:59:59+00:00", "2026-12-02T00:00:00Z"),
        ("2026-12-02T06:00:00+00:00", "2026-12-02T06:00:00Z"),
        ("2026-12-02T11:59:59+00:00", "2026-12-02T06:00:00Z"),
        ("2026-12-02T12:00:00+00:00", "2026-12-02T12:00:00Z"),
        ("2026-12-02T18:00:00+00:00", "2026-12-02T18:00:00Z"),
        ("2026-12-02T23:59:59+00:00", "2026-12-02T18:00:00Z"),
        ("2026-12-03T00:00:00+00:00", "2026-12-03T00:00:00Z"),
    ],
)
def test_gfs_cycle_boundaries(stamp: str, cycle: str) -> None:
    moment = datetime.fromisoformat(stamp)
    assert gfs_cycle_id(moment) == cycle


def test_gfs_cycle_is_computed_in_utc() -> None:
    local = datetime(2026, 12, 2, 2, 30, tzinfo=timezone(timedelta(hours=-5)))
    assert gfs_cycle_id(local) == CYCLE


def test_film_fixture_contract(tmp_path: Path) -> None:
    client, seen = _client("ok")
    result = run_snapshot(snapshot_dir=tmp_path, base_url=BASE, client=client, now=NOW)
    assert result.status == "fetched"
    assert result.naviguide_cycle == CYCLE
    _assert_read_only_traffic(seen)

    film_calls = [
        (request.url.params["lang"], request.url.params["style"])
        for request in seen
        if request.url.path == FILM_PATH
    ]
    assert film_calls == [("en", "written"), ("fr", "written")]
    film_requests = [request for request in seen if request.url.path == FILM_PATH]
    assert all(request.url.params["seconds"] == "150" for request in film_requests)
    assert not any(request.method == "POST" and "film" in request.url.path for request in seen)

    for lang, name in (("en", "film_chapters.en.json"), ("fr", "film_chapters.fr.json")):
        document = read_snapshot(tmp_path, name)
        assert REQUIRED_KEYS <= set(document)
        assert "error" not in document
        assert document["stale"] is False
        assert document["fetched_at"] == FETCHED_AT
        assert document["naviguide_cycle"] == CYCLE
        assert f"lang={lang}" in document["source"]
        assert "style=written" in document["source"]
        assert document["payload"]["style"] == "written"
        assert document["payload"]["seconds"] == 150
        _chapters_match(document["payload"]["chapters"], WRITTEN[lang]["chapters"], lang)


def test_written_falls_back_to_raw_on_error_or_empty(tmp_path: Path) -> None:
    client, seen = _client("fallback")
    result = run_snapshot(snapshot_dir=tmp_path, base_url=BASE, client=client, now=NOW)
    assert result.status == "fetched"
    _assert_read_only_traffic(seen)

    styles = [
        (request.url.params["lang"], request.url.params["style"])
        for request in seen
        if request.url.path == FILM_PATH
    ]
    assert styles == [("en", "written"), ("en", "raw"), ("fr", "written"), ("fr", "raw")]

    english = read_snapshot(tmp_path, "film_chapters.en.json")
    assert english["stale"] is False
    assert "style=raw" in english["source"]
    assert english["payload"]["chapters"][0]["text"] == "12 nautical miles to the next stop."
    assert FILM_EN_RAW["chapters"][0]["text"] == "12 nm to the next stop."

    french = read_snapshot(tmp_path, "film_chapters.fr.json")
    assert french["stale"] is False
    assert "style=raw" in french["source"]
    _chapters_match(french["payload"]["chapters"], RAW_FILM["chapters"], "fr")
    _assert_no_secrets(tmp_path)


def test_longitude_wrap_and_spoken_units(tmp_path: Path) -> None:
    client, seen = _client("ok")
    run_snapshot(snapshot_dir=tmp_path, base_url=BASE, client=client, now=NOW)
    _assert_read_only_traffic(seen)

    wrapped = wrap_lon(float(POSITION["lon"]))
    assert wrapped == pytest.approx(-170.0)
    assert float(POSITION["lon"]) == pytest.approx(190.0)

    position_calls = [request for request in seen if request.url.path == POSITION_PATH]
    assert len(position_calls) == 1
    assert position_calls[0].method == "GET"
    assert position_calls[0].url.params["t"] == FETCHED_AT

    grib = next(request for request in seen if request.url.path == GRIB_PATH)
    assert grib.method == "GET"
    assert float(grib.url.params["lon"]) == pytest.approx(wrapped)
    assert float(grib.url.params["lat"]) == pytest.approx(14.6)
    assert grib.url.params["t"] == FETCHED_AT

    for path in ("/wave", "/current"):
        request = next(item for item in seen if item.url.path == path)
        assert request.method == "POST"
        body = json.loads(request.content)
        assert set(body) == {"latitude", "longitude"}
        assert body["latitude"] == pytest.approx(14.6)
        assert body["longitude"] == pytest.approx(wrapped)

    sea = read_snapshot(tmp_path, "sea_state.json")
    assert sea["payload"]["position"]["longitude"] == pytest.approx(wrapped)
    assert sea["payload"]["wave"]["note"] == "Swell fetch 12 nautical miles."
    assert sea["payload"]["current"]["note"] == "Drift 3 nautical miles in an hour."
    assert "12 milles nautiques" in sea["payload"]["spoken"]["fr"]
    assert "12 nautical miles" in sea["payload"]["spoken"]["en"]

    grib_doc = read_snapshot(tmp_path, "grib_summary.json")
    assert grib_doc["payload"]["position"]["longitude"] == pytest.approx(wrapped)
    assert grib_doc["payload"]["wind"]["summary"] == "14 knots, fetch 12 nautical miles"
    assert "gridDump" not in grib_doc["payload"]["wind"]
    assert grib_doc["payload"]["products"] == [{"model": "GFS", "status": "ready"}]
    assert "12 milles nautiques" in grib_doc["payload"]["spoken"]["fr"]

    explicit_dir = tmp_path / "explicit"
    explicit_client, explicit_seen = _client("ok")
    run_snapshot(
        snapshot_dir=explicit_dir,
        base_url=BASE,
        client=explicit_client,
        now=NOW,
        latitude=48.1,
        longitude=181.0,
    )
    assert not any(request.url.path == POSITION_PATH for request in explicit_seen)
    wave = next(request for request in explicit_seen if request.url.path == "/wave")
    posted = json.loads(wave.content)
    assert posted["longitude"] == pytest.approx(wrap_lon(181.0))
    assert posted["longitude"] == pytest.approx(-179.0)


def test_post_film_and_admin_are_never_called(tmp_path: Path) -> None:
    client, seen = _client("ok")
    run_snapshot(snapshot_dir=tmp_path, base_url=BASE, client=client, now=NOW)
    _assert_read_only_traffic(seen)
    methods = {(request.method, request.url.path) for request in seen}
    assert ("POST", FILM_PATH) not in methods
    assert ("POST", GRIB_PATH) not in methods
    assert methods == {
        ("GET", FILM_PATH),
        ("GET", POSITION_PATH),
        ("GET", GRIB_PATH),
        ("POST", "/wave"),
        ("POST", "/current"),
    }


def test_stale_on_failure_preserves_payload(tmp_path: Path) -> None:
    markers = {
        "film_chapters.en.json": {"marker": "keep-en"},
        "film_chapters.fr.json": {"marker": "keep-fr"},
        "sea_state.json": {"marker": "keep-sea"},
        "grib_summary.json": {"marker": "keep-grib"},
    }
    for name, payload in markers.items():
        previous = {
            "source": "https://naviguide.fr/previous",
            "fetched_at": "2026-12-02T00:10:00Z",
            "naviguide_cycle": "2026-12-02T00:00:00Z",
            "stale": False,
            "payload": payload,
        }
        (tmp_path / name).write_text(json.dumps(previous), encoding="utf-8")

    client, seen = _client("fail")
    result = run_snapshot(
        snapshot_dir=tmp_path,
        base_url=BASE,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=190.0,
    )
    assert result.status == "fetched"
    assert result.files
    assert all(item.stale for item in result.files)
    _assert_read_only_traffic(seen)

    grib = next(request for request in seen if request.url.path == GRIB_PATH)
    assert float(grib.url.params["lon"]) == pytest.approx(wrap_lon(190.0))

    for name, payload in markers.items():
        document = read_snapshot(tmp_path, name)
        assert document["payload"] == payload
        assert document["stale"] is True
        assert document["fetched_at"] == FETCHED_AT
        assert document["naviguide_cycle"] == CYCLE
        assert document["error"]["previous_fetched_at"] == "2026-12-02T00:10:00Z"
        assert document["error"]["message"]
    _assert_no_secrets(tmp_path)

    calls_before_skip = len(seen)
    skipped = run_snapshot(
        snapshot_dir=tmp_path,
        base_url=BASE,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=190.0,
    )
    assert skipped.status == "skipped"
    assert skipped.reason == "cycle_already_fetched"
    assert len(seen) == calls_before_skip
    assert read_snapshot(tmp_path, "sea_state.json")["payload"] == {"marker": "keep-sea"}


def test_partial_sea_failure_keeps_the_previous_payload(tmp_path: Path) -> None:
    previous = {
        "source": "https://naviguide.fr/wave",
        "fetched_at": "2026-12-02T00:10:00Z",
        "naviguide_cycle": "2026-12-02T00:00:00Z",
        "stale": False,
        "payload": {"marker": "keep-sea"},
    }
    (tmp_path / "sea_state.json").write_text(json.dumps(previous), encoding="utf-8")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/current":
            return _denied()
        return _route(request, "ok")

    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.Client(transport=httpx.MockTransport(record))
    result = run_snapshot(snapshot_dir=tmp_path, base_url=BASE, client=client, now=NOW)
    sea = next(item for item in result.files if item.name == "sea_state.json")
    assert sea.stale is True
    document = read_snapshot(tmp_path, "sea_state.json")
    assert document["payload"] == {"marker": "keep-sea"}
    assert document["stale"] is True
    assert any(request.url.path == "/wave" and request.method == "POST" for request in seen)
    assert any(request.url.path == "/current" and request.method == "POST" for request in seen)
    assert "nautical miles" not in json.dumps(document)
    _assert_no_secrets(tmp_path)
    english = read_snapshot(tmp_path, "film_chapters.en.json")
    assert english["stale"] is False


def test_gfs_cycle_gate(tmp_path: Path) -> None:
    client, seen = _client("ok")
    first_now = datetime(2026, 12, 2, 6, 0, tzinfo=UTC)
    first = run_snapshot(snapshot_dir=tmp_path, base_url=BASE, client=client, now=first_now)
    assert first.status == "fetched"
    assert first.reason is None
    assert first.naviguide_cycle == "2026-12-02T06:00:00Z"
    calls_after_first = len(seen)
    assert calls_after_first > 0
    frozen = (tmp_path / "film_chapters.en.json").read_bytes()

    second = run_snapshot(
        snapshot_dir=tmp_path,
        base_url=BASE,
        client=client,
        now=datetime(2026, 12, 2, 11, 59, 59, tzinfo=UTC),
    )
    assert second.status == "skipped"
    assert second.reason == "cycle_already_fetched"
    assert second.message == "skipped: GFS cycle 2026-12-02T06:00:00Z already fetched"
    assert second.files == ()
    assert len(seen) == calls_after_first
    assert (tmp_path / "film_chapters.en.json").read_bytes() == frozen

    third = run_snapshot(
        snapshot_dir=tmp_path,
        base_url=BASE,
        client=client,
        now=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
    )
    assert third.status == "fetched"
    assert third.naviguide_cycle == "2026-12-02T12:00:00Z"
    assert len(seen) > calls_after_first
    document = read_snapshot(tmp_path, "grib_summary.json")
    assert document["naviguide_cycle"] == "2026-12-02T12:00:00Z"
    assert document["fetched_at"] == "2026-12-02T12:00:00Z"
    assert document["stale"] is False


def test_snapshot_read_latency(tmp_path: Path) -> None:
    client, seen = _client("ok")
    run_snapshot(snapshot_dir=tmp_path, base_url=BASE, client=client, now=NOW)
    _assert_read_only_traffic(seen)
    read_snapshots(tmp_path)
    started = time.perf_counter()
    loaded = read_snapshots(tmp_path)
    elapsed = time.perf_counter() - started
    assert elapsed < 0.05
    assert set(loaded) == set(SNAPSHOT_NAMES)
    for name in SNAPSHOT_NAMES:
        assert loaded[name]["stale"] is False
        assert REQUIRED_KEYS <= set(loaded[name])


def test_writes_are_atomic(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[tuple[Path, Path]] = []
    real_replace = os.replace

    def spy(src: str, dst: str) -> None:
        calls.append((Path(src), Path(dst)))
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", spy)
    client, _seen = _client("ok")
    run_snapshot(snapshot_dir=tmp_path, base_url=BASE, client=client, now=NOW)
    assert len(calls) >= 5
    for src, dst in calls:
        assert src.parent == tmp_path
        assert dst.parent == tmp_path
        assert src != dst
    assert not any(path.name.endswith(".tmp") for path in tmp_path.iterdir())


def test_requests_pass_explicit_timeout(tmp_path: Path) -> None:
    timeouts: list[httpx.Timeout] = []

    class SpyClient(httpx.Client):
        def request(self, method: str, url: httpx.URL | str, **kwargs: object) -> httpx.Response:
            timeout = kwargs.get("timeout")
            assert isinstance(timeout, httpx.Timeout)
            timeouts.append(timeout)
            assert kwargs.get("follow_redirects") is False
            return super().request(method, url, **kwargs)

    _transport_client, _seen = _client("ok")
    client = SpyClient(transport=_transport_client._transport)
    run_snapshot(snapshot_dir=tmp_path, base_url=BASE, client=client, now=NOW)
    assert timeouts
    assert all(item == TIMEOUT for item in timeouts)


def test_default_base_url_and_user_agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("NAVIGUIDE_BASE_URL", raising=False)
    client, seen = _client("ok")
    run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=2.0,
    )
    _assert_read_only_traffic(seen)
    assert {request.url.host for request in seen} == {"naviguide.fr"}
    assert {request.url.scheme for request in seen} == {"https"}
    assert not any(request.url.path == POSITION_PATH for request in seen)


def test_base_url_userinfo_is_not_sent_or_stored(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv(
        "NAVIGUIDE_BASE_URL",
        "https://user:supersecret@naviguide.fr/ignored?token=supersecret",
    )
    client, seen = _client("ok")
    run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=2.0,
    )
    for request in seen:
        assert request.url.host == "naviguide.fr"
        assert not request.url.username
        assert request.url.path in {FILM_PATH, GRIB_PATH, "/wave", "/current"}
        assert "supersecret" not in str(request.url)
    _assert_no_secrets(tmp_path)


def test_owned_client_does_not_trust_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    created: dict[str, object] = {}
    real_client = httpx.Client

    def spy(*args: object, **kwargs: object) -> httpx.Client:
        created["kwargs"] = kwargs
        options = dict(kwargs)
        options["transport"] = httpx.MockTransport(lambda request: _route(request, "ok"))
        return real_client(*args, **options)

    monkeypatch.setattr("voice_ai.worker.snapshot.httpx.Client", spy)
    result = run_snapshot(
        snapshot_dir=tmp_path,
        base_url=BASE,
        now=NOW,
        latitude=14.6,
        longitude=10.0,
    )
    assert result.status == "fetched"
    kwargs = created["kwargs"]
    assert isinstance(kwargs, dict)
    assert kwargs["trust_env"] is False
    assert kwargs["follow_redirects"] is False
    assert kwargs["timeout"] == TIMEOUT


def test_cli_skips_the_current_cycle_without_a_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    state = {
        "naviguide_cycle": CYCLE,
        "fetched_at": "2026-12-02T06:05:00Z",
        "status": "fetched",
    }
    (tmp_path / "gfs_cycle.json").write_text(json.dumps(state), encoding="utf-8")

    def boom(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("HTTP client constructed")

    monkeypatch.setattr("voice_ai.worker.snapshot.httpx.Client", boom)
    code = main(
        [
            "--snapshot-dir",
            str(tmp_path),
            "--now",
            FETCHED_AT,
            "--base-url",
            BASE,
        ]
    )
    assert code == 0
    body = json.loads(capsys.readouterr().out)
    assert body["status"] == "skipped"
    assert body["reason"] == "cycle_already_fetched"
    assert body["message"] == f"skipped: GFS cycle {CYCLE} already fetched"
    assert body["snapshots"] == []


def test_module_entrypoint_skips_without_network(tmp_path: Path) -> None:
    state = {
        "naviguide_cycle": CYCLE,
        "fetched_at": "2026-12-02T06:05:00Z",
        "status": "fetched",
    }
    (tmp_path / "gfs_cycle.json").write_text(json.dumps(state), encoding="utf-8")
    completed = subprocess.run(
        [
            sys.executable,
            "-m",
            "voice_ai.worker",
            "--snapshot-dir",
            str(tmp_path),
            "--now",
            FETCHED_AT,
            "--base-url",
            BASE,
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    body = json.loads(completed.stdout)
    assert body["status"] == "skipped"
    assert body["reason"] == "cycle_already_fetched"
