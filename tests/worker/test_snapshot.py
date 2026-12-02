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
    FORECAST_ENDPOINT,
    MARINE_ENDPOINT,
    SNAPSHOT_NAMES,
    USER_AGENT,
    assert_public_upstream,
    gfs_cycle_id,
    main,
    read_snapshot,
    read_snapshots,
    run_snapshot,
)
from voice_ai.worker.snapshot import TIMEOUT, UpstreamViolation, sea_spoken, wind_spoken

WORKER_ROOT = Path(__file__).resolve().parents[2] / "voice_ai" / "worker"
WORKER_FIXTURES = Path(__file__).resolve().parent / "fixtures"
FILM_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "naviguide"

NOW = datetime(2026, 12, 2, 7, 30, tzinfo=UTC)
CYCLE = "2026-12-02T06:00:00Z"
FETCHED_AT = "2026-12-02T07:30:00Z"
REQUIRED_KEYS = {"source", "fetched_at", "naviguide_cycle", "stale", "payload"}
FORBIDDEN_HOSTS = (
    "naviguide.fr",
    "escales.naviguide.fr",
    "blueintelligence.online",
)
PUBLIC_HOSTS = {"marine-api.open-meteo.com", "api.open-meteo.com"}

MARINE = json.loads((WORKER_FIXTURES / "marine.json").read_text(encoding="utf-8"))
FORECAST = json.loads((WORKER_FIXTURES / "forecast.json").read_text(encoding="utf-8"))
WRITTEN = json.loads(
    (FILM_FIXTURES / "film_integral_written_2026-10-29.json").read_text(encoding="utf-8")
)
RAW_FILM = json.loads(
    (FILM_FIXTURES / "film_150_raw_2026-10-29.json").read_text(encoding="utf-8")
)


def _route(request: httpx.Request, mode: str) -> httpx.Response:
    host = request.url.host
    path = request.url.path
    if host == "marine-api.open-meteo.com" and path == "/v1/marine":
        if mode == "fail":
            return _denied()
        if mode == "marine-fail":
            return _denied()
        return httpx.Response(200, json=MARINE)
    if host == "api.open-meteo.com" and path == "/v1/forecast":
        if mode == "fail":
            raise httpx.ConnectError("upstream password=hunter2 failed")
        return httpx.Response(200, json=FORECAST)
    raise AssertionError(f"unexpected {request.method} {request.url}")


def _denied() -> httpx.Response:
    return httpx.Response(503, json={"token": "supersecret", "password": "hunter2"})


def _client(mode: str = "ok") -> tuple[httpx.Client, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return _route(request, mode)

    return httpx.Client(transport=httpx.MockTransport(handler)), seen


def _assert_public_traffic(requests: list[httpx.Request]) -> None:
    assert requests, "expected public marine and forecast calls"
    for request in requests:
        assert_public_upstream(request.method, str(request.url))
        assert request.method == "GET"
        assert request.headers["user-agent"] == USER_AGENT
        assert request.url.host in PUBLIC_HOSTS
        lowered = str(request.url).lower()
        for host in FORBIDDEN_HOSTS:
            assert host not in lowered
        assert "admin" not in request.url.path.lower()
        assert "film" not in request.url.path.lower()


def _assert_no_secrets(directory: Path) -> None:
    for path in directory.iterdir():
        if not path.is_file():
            continue
        text = path.read_text(encoding="utf-8", errors="replace").lower()
        assert "supersecret" not in text
        assert "hunter2" not in text
        for host in FORBIDDEN_HOSTS:
            assert host not in text


def _chapters_match(stored: list[dict], expected: list[dict], lang: str) -> None:
    assert stored, "film snapshot must keep chapters"
    assert len(stored) == len(expected)
    for got, src in zip(stored, expected, strict=True):
        assert {"id", "tA", "tB", "text", "fromName", "toName"} <= set(got)
        assert "anchors" not in got
        assert got["id"] == src["id"]
        assert got["tA"] == src["tA"]
        assert got["tB"] == src["tB"]
        assert got["fromName"] == expand_spoken_units(src["fromName"], lang)
        assert got["toName"] == expand_spoken_units(src["toName"], lang)
        assert got["text"] == expand_spoken_units(src["text"], lang)


def test_public_upstream_allowlist_rejects_other_calls() -> None:
    assert_public_upstream("GET", MARINE_ENDPOINT + "?latitude=1&longitude=2")
    assert_public_upstream("GET", FORECAST_ENDPOINT)
    for url in (
        "https://naviguide.fr/voyage/official/film",
        "https://escales.naviguide.fr/voyage",
        "https://blueintelligence.online/api",
        "http://marine-api.open-meteo.com/v1/marine",
        "https://user:secret@marine-api.open-meteo.com/v1/marine",
        "https://marine-api.open-meteo.com:8443/v1/marine",
        "https://example.com/v1/marine",
    ):
        with pytest.raises(UpstreamViolation):
            assert_public_upstream("GET", url)
    with pytest.raises(UpstreamViolation):
        assert_public_upstream("POST", MARINE_ENDPOINT)
    with pytest.raises(UpstreamViolation):
        assert_public_upstream("POST", "https://naviguide.fr/voyage/official/film")


def test_worker_sources_do_not_name_forbidden_hosts() -> None:
    seen = False
    for path in WORKER_ROOT.rglob("*"):
        if "__pycache__" in path.parts or not path.is_file():
            continue
        if path.suffix not in {".py", ".json", ".txt"}:
            continue
        seen = True
        text = path.read_text(encoding="utf-8").lower()
        for host in FORBIDDEN_HOSTS:
            assert host not in text, f"{host} appears in {path.name}"
    assert seen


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
    result = run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=190.0,
    )
    assert result.status == "fetched"
    assert result.naviguide_cycle == CYCLE
    _assert_public_traffic(seen)
    assert not any(request.method == "POST" for request in seen)
    assert not any("film" in request.url.path for request in seen)

    for lang, name, source_chapters in (
        ("en", "film_chapters.en.json", WRITTEN["en"]["chapters"]),
        ("fr", "film_chapters.fr.json", WRITTEN["fr"]["chapters"]),
    ):
        document = read_snapshot(tmp_path, name)
        assert REQUIRED_KEYS <= set(document)
        assert document["cycle"] == CYCLE
        assert "error" not in document
        assert document["stale"] is False
        assert document["fetched_at"] == FETCHED_AT
        assert document["naviguide_cycle"] == CYCLE
        assert document["source"] == f"embedded:voice_ai.worker.film_data#{lang}"
        assert document["payload"]["style"] == "written"
        assert document["payload"]["lang"] == lang
        _chapters_match(document["payload"]["chapters"], source_chapters, lang)

    french = read_snapshot(tmp_path, "film_chapters.fr.json")["payload"]["chapters"]
    assert len(french) == len(RAW_FILM["chapters"])
    for got, raw in zip(french, RAW_FILM["chapters"], strict=True):
        assert got["id"] == raw["id"]
        assert got["tA"] == raw["tA"]
        assert got["tB"] == raw["tB"]
        assert got["fromName"] == raw["fromName"]
        assert got["toName"] == raw["toName"]
        assert "anchors" not in got
        assert isinstance(got["text"], str) and got["text"].strip()


def test_longitude_wrap_and_spoken_units(tmp_path: Path) -> None:
    client, seen = _client("ok")
    run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=190.0,
    )
    _assert_public_traffic(seen)
    wrapped = wrap_lon(190.0)
    assert wrapped == pytest.approx(-170.0)

    marine = next(request for request in seen if request.url.host == "marine-api.open-meteo.com")
    forecast = next(request for request in seen if request.url.host == "api.open-meteo.com")
    for request in (marine, forecast):
        assert request.method == "GET"
        assert float(request.url.params["latitude"]) == pytest.approx(14.6)
        assert float(request.url.params["longitude"]) == pytest.approx(wrapped)
        assert request.url.params["timezone"] == "UTC"
    assert marine.url.params["cell_selection"] == "sea"
    assert "wave_height" in marine.url.params["current"]
    assert forecast.url.params["wind_speed_unit"] == "kn"
    assert "wind_speed_10m" in forecast.url.params["current"]

    sea = read_snapshot(tmp_path, "sea_state.json")
    assert sea["payload"]["position"]["longitude"] == pytest.approx(wrapped)
    assert sea["payload"]["position"]["latitude"] == pytest.approx(14.6)
    assert sea["payload"]["provider"] == "open-meteo-marine"
    assert sea["payload"]["wave"]["height_m"] == pytest.approx(1.8)
    assert "hourly" not in sea["payload"]
    assert "gridDump" not in json.dumps(sea)
    spoken = sea["payload"]["spoken"]
    assert spoken == sea_spoken(1.8, 9.5, 220, 1.4, 90)
    assert "nautical miles" in spoken["en"]
    assert "milles nautiques" in spoken["fr"]
    assert " nm " not in f" {spoken['en']} "
    assert " nm " not in f" {spoken['fr']} "
    assert spoken["en"] == expand_spoken_units(
        spoken["en"].replace("nautical miles", "nm"),
        "en",
    )

    grib = read_snapshot(tmp_path, "grib_summary.json")
    assert grib["payload"]["position"]["longitude"] == pytest.approx(wrapped)
    assert grib["payload"]["provider"] == "open-meteo-forecast"
    assert grib["payload"]["wind"]["speed_kn"] == pytest.approx(14.0)
    assert "hourly" not in grib["payload"]
    assert "gridDump" not in json.dumps(grib)
    assert grib["payload"]["spoken"] == wind_spoken(14.0, 80, 18.0, 1016.0, 0.0)
    assert "14 knots" in grib["payload"]["spoken"]["en"]

    explicit_dir = tmp_path / "explicit"
    explicit_client, explicit_seen = _client("ok")
    run_snapshot(
        snapshot_dir=explicit_dir,
        client=explicit_client,
        now=NOW,
        latitude=48.1,
        longitude=181.0,
    )
    posted = next(request for request in explicit_seen if request.url.path == "/v1/marine")
    assert float(posted.url.params["longitude"]) == pytest.approx(wrap_lon(181.0))
    assert float(posted.url.params["longitude"]) == pytest.approx(-179.0)
    assert float(posted.url.params["latitude"]) == pytest.approx(48.1)


def test_runs_never_request_forbidden_hosts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(
        "NAVIGUIDE_BASE_URL",
        "https://user:supersecret@naviguide.fr/ignored?token=supersecret",
    )
    monkeypatch.setenv("BOAT_LATITUDE", "14.6")
    monkeypatch.setenv("BOAT_LONGITUDE", "190")
    client, seen = _client("ok")
    result = run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=190.0,
    )
    assert result.status == "fetched"
    _assert_public_traffic(seen)
    assert {request.url.host for request in seen} == PUBLIC_HOSTS
    _assert_no_secrets(tmp_path)
    for name in SNAPSHOT_NAMES:
        document = read_snapshot(tmp_path, name)
        blob = json.dumps(document).lower()
        for host in FORBIDDEN_HOSTS:
            assert host not in blob


def test_missing_position_writes_films_without_http(tmp_path: Path) -> None:
    client, seen = _client("ok")
    result = run_snapshot(snapshot_dir=tmp_path, client=client, now=NOW)
    assert result.status == "fetched"
    assert seen == []
    english = read_snapshot(tmp_path, "film_chapters.en.json")
    assert english["stale"] is False
    assert english["payload"]["chapters"]
    for name in ("sea_state.json", "grib_summary.json"):
        document = read_snapshot(tmp_path, name)
        assert document["stale"] is True
        assert document["payload"] is None
        assert document["error"]["type"] == "PositionError"
        assert document["source"] in {MARINE_ENDPOINT, FORECAST_ENDPOINT}


def test_stale_on_failure_preserves_payload(tmp_path: Path) -> None:
    markers = {
        "sea_state.json": {"marker": "keep-sea"},
        "grib_summary.json": {"marker": "keep-grib"},
    }
    for name, payload in markers.items():
        previous = {
            "source": "https://marine-api.open-meteo.com/v1/marine",
            "fetched_at": "2026-12-02T00:10:00Z",
            "naviguide_cycle": "2026-12-02T00:00:00Z",
            "stale": False,
            "payload": payload,
        }
        (tmp_path / name).write_text(json.dumps(previous), encoding="utf-8")

    client, seen = _client("fail")
    result = run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=190.0,
    )
    assert result.status == "fetched"
    by_name = {item.name: item for item in result.files}
    assert by_name["sea_state.json"].stale is True
    assert by_name["grib_summary.json"].stale is True
    assert by_name["film_chapters.en.json"].stale is False
    assert by_name["film_chapters.fr.json"].stale is False
    _assert_public_traffic(seen)
    marine = next(request for request in seen if request.url.path == "/v1/marine")
    assert float(marine.url.params["longitude"]) == pytest.approx(wrap_lon(190.0))

    for name, payload in markers.items():
        document = read_snapshot(tmp_path, name)
        assert document["payload"] == payload
        assert document["stale"] is True
        assert document["fetched_at"] == FETCHED_AT
        assert document["naviguide_cycle"] == CYCLE
        assert document["error"]["previous_fetched_at"] == "2026-12-02T00:10:00Z"
        assert document["error"]["message"]
    _assert_no_secrets(tmp_path)
    english = read_snapshot(tmp_path, "film_chapters.en.json")
    assert english["payload"]["chapters"][0]["id"] == "leg-0"

    calls_before_skip = len(seen)
    skipped = run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=190.0,
    )
    assert skipped.status == "skipped"
    assert skipped.reason == "cycle_already_fetched"
    assert len(seen) == calls_before_skip
    assert read_snapshot(tmp_path, "sea_state.json")["payload"] == {"marker": "keep-sea"}


def test_partial_marine_failure_keeps_the_previous_sea_state(tmp_path: Path) -> None:
    previous = {
        "source": MARINE_ENDPOINT,
        "fetched_at": "2026-12-02T00:10:00Z",
        "naviguide_cycle": "2026-12-02T00:00:00Z",
        "stale": False,
        "payload": {"marker": "keep-sea"},
    }
    (tmp_path / "sea_state.json").write_text(json.dumps(previous), encoding="utf-8")
    client, seen = _client("marine-fail")
    result = run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=2.0,
    )
    sea = next(item for item in result.files if item.name == "sea_state.json")
    grib = next(item for item in result.files if item.name == "grib_summary.json")
    assert sea.stale is True
    assert grib.stale is False
    document = read_snapshot(tmp_path, "sea_state.json")
    assert document["payload"] == {"marker": "keep-sea"}
    assert document["stale"] is True
    assert read_snapshot(tmp_path, "grib_summary.json")["payload"]["wind"]["speed_kn"] == 14.0
    assert {request.url.path for request in seen} == {"/v1/marine", "/v1/forecast"}
    _assert_no_secrets(tmp_path)


def test_empty_embedded_film_preserves_the_previous_payload(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    previous = {
        "source": "embedded:voice_ai.worker.film_data#en",
        "fetched_at": "2026-12-02T00:10:00Z",
        "naviguide_cycle": "2026-12-02T00:00:00Z",
        "stale": False,
        "payload": {"marker": "keep-en"},
    }
    (tmp_path / "film_chapters.en.json").write_text(json.dumps(previous), encoding="utf-8")
    monkeypatch.setattr("voice_ai.worker.snapshot.chapters", lambda _lang: [])
    client, seen = _client("ok")
    result = run_snapshot(snapshot_dir=tmp_path, client=client, now=NOW)
    english = next(item for item in result.files if item.name == "film_chapters.en.json")
    french = next(item for item in result.files if item.name == "film_chapters.fr.json")
    assert english.stale is True
    assert french.stale is True
    document = read_snapshot(tmp_path, "film_chapters.en.json")
    assert document["payload"] == {"marker": "keep-en"}
    assert document["stale"] is True
    assert document["error"]["previous_fetched_at"] == "2026-12-02T00:10:00Z"
    assert seen == []


def test_gfs_cycle_gate(tmp_path: Path) -> None:
    client, seen = _client("ok")
    first_now = datetime(2026, 12, 2, 6, 0, tzinfo=UTC)
    first = run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=first_now,
        latitude=14.6,
        longitude=2.0,
    )
    assert first.status == "fetched"
    assert first.reason is None
    assert first.naviguide_cycle == "2026-12-02T06:00:00Z"
    calls_after_first = len(seen)
    assert calls_after_first == 2
    frozen = (tmp_path / "film_chapters.en.json").read_bytes()

    second = run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=datetime(2026, 12, 2, 11, 59, 59, tzinfo=UTC),
        latitude=14.6,
        longitude=2.0,
    )
    assert second.status == "skipped"
    assert second.reason == "cycle_already_fetched"
    assert second.message == "skipped: GFS cycle 2026-12-02T06:00:00Z already fetched"
    assert second.files == ()
    assert len(seen) == calls_after_first
    assert (tmp_path / "film_chapters.en.json").read_bytes() == frozen

    third = run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
        latitude=14.6,
        longitude=2.0,
    )
    assert third.status == "fetched"
    assert third.naviguide_cycle == "2026-12-02T12:00:00Z"
    assert len(seen) == calls_after_first + 2
    document = read_snapshot(tmp_path, "grib_summary.json")
    assert document["naviguide_cycle"] == "2026-12-02T12:00:00Z"
    assert document["cycle"] == "2026-12-02T12:00:00Z"
    assert document["fetched_at"] == "2026-12-02T12:00:00Z"
    assert document["stale"] is False


def test_snapshot_read_latency(tmp_path: Path) -> None:
    client, seen = _client("ok")
    run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=2.0,
    )
    _assert_public_traffic(seen)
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
    run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=2.0,
    )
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

    transport_client, _seen = _client("ok")
    client = SpyClient(transport=transport_client._transport)
    run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=2.0,
    )
    assert timeouts
    assert all(item == TIMEOUT for item in timeouts)


def test_default_endpoints_and_user_agent(tmp_path: Path) -> None:
    client, seen = _client("ok")
    run_snapshot(
        snapshot_dir=tmp_path,
        client=client,
        now=NOW,
        latitude=14.6,
        longitude=2.0,
    )
    _assert_public_traffic(seen)
    assert {request.url.host for request in seen} == PUBLIC_HOSTS
    assert {request.url.scheme for request in seen} == {"https"}
    assert MARINE_ENDPOINT.startswith("https://marine-api.open-meteo.com/v1/marine")
    assert FORECAST_ENDPOINT.startswith("https://api.open-meteo.com/v1/forecast")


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
            "--latitude",
            "14.6",
            "--longitude",
            "190",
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
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr
    body = json.loads(completed.stdout)
    assert body["status"] == "skipped"
    assert body["reason"] == "cycle_already_fetched"


def test_cli_reads_boat_position_from_the_environment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    created: dict[str, object] = {}
    real_client = httpx.Client

    def spy(*args: object, **kwargs: object) -> httpx.Client:
        created["kwargs"] = kwargs
        options = dict(kwargs)
        options["transport"] = httpx.MockTransport(lambda request: _route(request, "ok"))
        return real_client(*args, **options)

    monkeypatch.setattr("voice_ai.worker.snapshot.httpx.Client", spy)
    monkeypatch.setenv("BOAT_LATITUDE", "14.6")
    monkeypatch.setenv("BOAT_LONGITUDE", "190")
    code = main(["--snapshot-dir", str(tmp_path), "--now", FETCHED_AT])
    assert code == 0
    body = json.loads(capsys.readouterr().out)
    assert body["status"] == "fetched"
    sea = read_snapshot(tmp_path, "sea_state.json")
    assert sea["payload"]["position"]["longitude"] == pytest.approx(wrap_lon(190.0))
    assert "kwargs" in created
