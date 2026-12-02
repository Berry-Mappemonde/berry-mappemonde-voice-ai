"""Parser, unit normalization, and the six-hour store/fetch dedupe.

Live HTTP is exercised only through a fake client. ``--fetch-live`` is not
invoked. The autouse socket guard fails the test if a real connection starts.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.upstream.recorded import CYCLE, LATITUDE, LONGITUDE, NOW, STAMP, load
from voice_ai.naviguide.longitude import wrap_lon
from voice_ai.tools.snapshots import read_local_snapshot
from voice_ai.upstream import MARINE_ENDPOINT, OfflineModeError, OpenMeteoMarineAdapter
from voice_ai.upstream.allowlist import FORBIDDEN_HOSTS, assert_allowed_url
from voice_ai.upstream.breaker import CircuitBreaker, CircuitBreakerConfig
from voice_ai.upstream.schema import GRIB_SUMMARY_NAME, SEA_STATE_NAME, USER_AGENT
from voice_ai.upstream.units import KMH_PER_KNOT, PayloadError
from voice_ai.worker.snapshot import sea_spoken, wind_spoken

MARINE = load("marine.json")
FORECAST = load("forecast_kn.json")


class RecordingClient:
    """In-memory stand-in. ``request`` never touches a socket."""

    def __init__(
        self,
        marine: dict[str, Any] | None = None,
        forecast: dict[str, Any] | None = None,
        *,
        marine_status: list[int] | None = None,
        forecast_status: list[int] | None = None,
        location: str | None = None,
        boom: BaseException | None = None,
    ) -> None:
        self.marine = MARINE if marine is None else marine
        self.forecast = FORECAST if forecast is None else forecast
        self.marine_status = list(marine_status or [200])
        self.forecast_status = list(forecast_status or [200])
        self.location = location
        self.boom = boom
        self.calls: list[dict[str, Any]] = []

    def request(self, method: str, url: str, **kwargs: Any) -> _Response:
        assert_allowed_url(method, url)
        self.calls.append({"method": method, "url": url, "headers": kwargs.get("headers", {})})
        if self.boom is not None:
            raise self.boom
        host = urlsplit(url).hostname
        if host == "marine-api.open-meteo.com":
            status = _take(self.marine_status)
            body = self.marine
        elif host == "api.open-meteo.com":
            status = _take(self.forecast_status)
            body = self.forecast
        else:
            raise AssertionError("unexpected host")
        headers = {}
        if self.location is not None:
            headers["location"] = self.location
        return _Response(status, body, headers)


class _Response:
    def __init__(self, status: int, payload: dict[str, Any], headers: dict[str, str]) -> None:
        self.status_code = status
        self._payload = payload
        self.headers = headers

    def json(self) -> dict[str, Any]:
        if self.status_code != 200:
            raise AssertionError("body read on a non-200 response")
        return self._payload


def _take(queue: list[int]) -> int:
    if len(queue) == 1:
        return queue[0]
    return queue.pop(0)


def _adapter(**config: Any) -> OpenMeteoMarineAdapter:
    if not config:
        return OpenMeteoMarineAdapter()
    return OpenMeteoMarineAdapter(CircuitBreaker(CircuitBreakerConfig(**config), now=lambda: NOW))


def test_canonical_payload_matches_the_voice_schema() -> None:
    adapter = OpenMeteoMarineAdapter()
    sea = adapter.parse_marine(MARINE, latitude=LATITUDE, longitude=190.0)
    wind = adapter.parse_forecast(FORECAST, latitude=LATITUDE, longitude=LONGITUDE)
    assert sea["provider"] == "open-meteo-marine"
    assert sea["position"]["latitude"] == pytest.approx(LATITUDE)
    assert sea["position"]["longitude"] == pytest.approx(wrap_lon(190.0))
    assert sea["position"]["longitude"] == pytest.approx(-170.0)
    assert sea["wave"]["height_m"] == pytest.approx(1.8)
    assert sea["wave"]["period_s"] == pytest.approx(9.5)
    assert sea["wave"]["direction_deg"] == pytest.approx(220)
    assert sea["current"]["speed_kmh"] == pytest.approx(1.4)
    assert sea["current"]["speed_knots"] == pytest.approx(round(1.4 / KMH_PER_KNOT, 1))
    assert sea["time"] == "2026-12-02T07:00:00Z"
    assert sea["spoken"] == sea_spoken(1.8, 9.5, 220, 1.4, 90)
    assert "nautical miles" in sea["spoken"]["en"]
    assert "milles nautiques" in sea["spoken"]["fr"]
    assert "hourly" not in sea
    assert "gridDump" not in json.dumps(sea)

    assert wind["provider"] == "open-meteo-forecast"
    assert wind["wind"]["speed_kn"] == pytest.approx(14.0)
    assert wind["wind"]["gusts_kn"] == pytest.approx(18.0)
    assert wind["wind"]["direction_deg"] == pytest.approx(80)
    assert wind["pressure_hpa"] == pytest.approx(1016.0)
    assert wind["precipitation_mm"] == pytest.approx(0.0)
    assert wind["spoken"] == wind_spoken(14.0, 80, 18.0, 1016.0, 0.0)
    assert "14 knots" in wind["spoken"]["en"]
    assert "hourly" not in wind
    assert "gridDump" not in json.dumps(wind)


def test_recorded_units_are_normalized() -> None:
    adapter = OpenMeteoMarineAdapter()
    feet = adapter.parse_marine(load("marine_feet.json"), latitude=LATITUDE, longitude=LONGITUDE)
    assert feet["wave"]["height_m"] == pytest.approx(1.829)

    knots = adapter.parse_marine(
        load("marine_current_kn.json"),
        latitude=LATITUDE,
        longitude=LONGITUDE,
    )
    assert knots["current"]["speed_knots"] == pytest.approx(2)
    assert knots["current"]["speed_kmh"] == pytest.approx(3.7)

    shifted = adapter.parse_marine(
        load("marine_offset.json"),
        latitude=LATITUDE,
        longitude=LONGITUDE,
    )
    assert shifted["time"] == "2026-12-02T07:00:00Z"
    assert shifted["wave"]["direction_deg"] == pytest.approx(10)

    kmh = adapter.parse_forecast(load("forecast_kmh.json"), latitude=LATITUDE, longitude=LONGITUDE)
    assert kmh["wind"]["speed_kn"] == pytest.approx(14.0)
    assert kmh["wind"]["gusts_kn"] == pytest.approx(18.0)

    converted = adapter.parse_forecast(
        load("forecast_ms.json"),
        latitude=LATITUDE,
        longitude=LONGITUDE,
    )
    assert converted["wind"]["speed_kn"] == pytest.approx(14.0)
    assert converted["wind"]["gusts_kn"] == pytest.approx(18.0)
    assert converted["wind"]["direction_deg"] == pytest.approx(80.0)
    assert converted["pressure_hpa"] == pytest.approx(1016.0)
    assert converted["precipitation_mm"] == pytest.approx(5.08)
    assert converted["time"] == "2026-12-02T07:00:00Z"


def test_omitted_wind_unit_uses_the_open_meteo_kmh_default() -> None:
    body = json.loads(json.dumps(FORECAST))
    del body["current_units"]["wind_speed_10m"]
    del body["current_units"]["wind_gusts_10m"]
    wind = OpenMeteoMarineAdapter().parse_forecast(
        body,
        latitude=LATITUDE,
        longitude=LONGITUDE,
    )
    assert wind["wind"]["speed_kn"] == pytest.approx(round(14.0 / KMH_PER_KNOT, 1))
    assert wind["wind"]["speed_kn"] != pytest.approx(14.0)


def test_bad_payloads_are_refused() -> None:
    adapter = OpenMeteoMarineAdapter()
    empty = json.loads(json.dumps(MARINE))
    empty["current"] = {}
    with pytest.raises(PayloadError, match="empty"):
        adapter.parse_marine(empty, latitude=LATITUDE, longitude=LONGITUDE)

    weird = json.loads(json.dumps(MARINE))
    weird["current_units"]["wave_height"] = "furlongs"
    with pytest.raises(PayloadError, match="unexpected upstream units"):
        adapter.parse_marine(weird, latitude=LATITUDE, longitude=LONGITUDE)

    huge = json.loads(json.dumps(MARINE))
    huge["current"]["wave_height"] = 80
    with pytest.raises(PayloadError, match="out of range"):
        adapter.parse_marine(huge, latitude=LATITUDE, longitude=LONGITUDE)

    infinite = json.loads(json.dumps(FORECAST))
    infinite["current"]["wind_speed_10m"] = float("nan")
    with pytest.raises(PayloadError, match="finite"):
        adapter.parse_forecast(infinite, latitude=LATITUDE, longitude=LONGITUDE)

    flagged = json.loads(json.dumps(MARINE))
    flagged["current"]["wave_height"] = True
    with pytest.raises(PayloadError, match="finite"):
        adapter.parse_marine(flagged, latitude=LATITUDE, longitude=LONGITUDE)


def test_store_dedupes_a_gfs_cycle_and_keeps_the_first_payload(tmp_path: Path) -> None:
    adapter = OpenMeteoMarineAdapter()
    first = adapter.store(
        tmp_path,
        MARINE,
        FORECAST,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW,
    )
    assert first.status == "stored"
    assert first.cycle == CYCLE
    assert first.wrote is True
    sea_bytes = (tmp_path / SEA_STATE_NAME).read_bytes()
    grib_bytes = (tmp_path / GRIB_SUMMARY_NAME).read_bytes()
    other = json.loads(json.dumps(MARINE))
    other["current"]["wave_height"] = 2.4
    second = adapter.store(
        tmp_path,
        other,
        FORECAST,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW + timedelta(hours=1),
    )
    assert second.status == "skipped"
    assert second.reason == "cycle_already_fetched"
    assert second.wrote is False
    assert (tmp_path / SEA_STATE_NAME).read_bytes() == sea_bytes
    assert (tmp_path / GRIB_SUMMARY_NAME).read_bytes() == grib_bytes
    assert json.loads(sea_bytes)["payload"]["wave"]["height_m"] == pytest.approx(1.8)

    later = adapter.store(
        tmp_path,
        other,
        FORECAST,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
    )
    assert later.status == "stored"
    assert later.cycle == "2026-12-02T12:00:00Z"
    assert json.loads((tmp_path / SEA_STATE_NAME).read_text())["payload"]["wave"]["height_m"] == (
        pytest.approx(2.4)
    )


def test_a_rejected_payload_does_not_create_a_directory(tmp_path: Path) -> None:
    missing = tmp_path / "absent"
    huge = json.loads(json.dumps(MARINE))
    huge["current"]["wave_height"] = 80
    with pytest.raises(PayloadError):
        OpenMeteoMarineAdapter().store(
            missing,
            huge,
            FORECAST,
            latitude=LATITUDE,
            longitude=LONGITUDE,
            now=NOW,
        )
    assert not missing.exists()


def test_voice_plane_reads_the_stored_snapshot(tmp_path: Path) -> None:
    OpenMeteoMarineAdapter().store(
        tmp_path,
        MARINE,
        FORECAST,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW,
    )
    sea = read_local_snapshot(tmp_path, SEA_STATE_NAME)
    wind = read_local_snapshot(tmp_path, GRIB_SUMMARY_NAME)
    assert sea.readable is True
    assert sea.stale is False
    assert sea.fetched_at == STAMP
    assert sea.cycle == CYCLE
    assert sea.payload is not None
    assert sea.payload["wave"]["height_m"] == pytest.approx(1.8)
    assert wind.readable is True
    assert wind.payload is not None
    assert wind.payload["wind"]["speed_kn"] == pytest.approx(14.0)
    ledger = (tmp_path / "gfs_cycle.json").read_text(encoding="utf-8").lower()
    assert "http" not in ledger
    for host in FORBIDDEN_HOSTS:
        assert host not in ledger


def test_built_urls_ask_for_utc_knots_and_stay_on_the_allowlist() -> None:
    adapter = OpenMeteoMarineAdapter()
    marine = adapter.marine_url(14.6, 190.0)
    forecast = adapter.forecast_url(14.6, 181.0)
    assert_allowed_url("GET", marine)
    assert_allowed_url("GET", forecast)
    marine_query = parse_qs(urlsplit(marine).query)
    forecast_query = parse_qs(urlsplit(forecast).query)
    assert marine.startswith(MARINE_ENDPOINT)
    assert float(marine_query["latitude"][0]) == pytest.approx(14.6)
    assert float(marine_query["longitude"][0]) == pytest.approx(wrap_lon(190.0))
    assert marine_query["cell_selection"] == ["sea"]
    assert marine_query["timezone"] == ["UTC"]
    assert "wave_height" in marine_query["current"][0]
    assert float(forecast_query["longitude"][0]) == pytest.approx(wrap_lon(181.0))
    assert forecast_query["wind_speed_unit"] == ["kn"]
    assert forecast_query["timezone"] == ["UTC"]
    for host in FORBIDDEN_HOSTS:
        assert host not in marine
        assert host not in forecast


def test_fetch_live_is_opt_in(tmp_path: Path) -> None:
    client = RecordingClient()
    with pytest.raises(OfflineModeError):
        OpenMeteoMarineAdapter().fetch_live(
            tmp_path / "absent",
            latitude=LATITUDE,
            longitude=LONGITUDE,
            now=NOW,
            client=client,
        )
    assert client.calls == []
    assert not (tmp_path / "absent").exists()


def test_open_breaker_does_not_call_or_create_a_directory(tmp_path: Path) -> None:
    breaker = CircuitBreaker(CircuitBreakerConfig(failure_threshold=1), now=lambda: NOW)
    assert breaker.permit() is True
    breaker.record_failure()
    client = RecordingClient()
    result = OpenMeteoMarineAdapter(breaker).fetch_live(
        tmp_path / "absent",
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW,
        client=client,
        allow_network=True,
    )
    assert result.status == "blocked"
    assert result.reason == "circuit_open"
    assert result.network_calls == 0
    assert client.calls == []
    assert not (tmp_path / "absent").exists()


def test_fetch_writes_once_per_cycle_and_skips_the_second_pass(tmp_path: Path) -> None:
    client = RecordingClient()
    sleeps: list[float] = []
    adapter = _adapter()
    result = adapter.fetch_live(
        tmp_path,
        latitude=LATITUDE,
        longitude=190.0,
        now=NOW,
        client=client,
        allow_network=True,
        sleeper=_record(sleeps),
    )
    assert result.status == "stored"
    assert result.network_calls == 2
    assert sleeps == []
    assert {urlsplit(call["url"]).hostname for call in client.calls} == {
        "marine-api.open-meteo.com",
        "api.open-meteo.com",
    }
    for call in client.calls:
        assert call["method"] == "GET"
        assert call["headers"]["User-Agent"] == USER_AGENT
        lowered = {key.lower() for key in call["headers"]}
        assert "authorization" not in lowered
        assert "cookie" not in lowered
        for host in FORBIDDEN_HOSTS:
            assert host not in call["url"]
    sea = json.loads((tmp_path / SEA_STATE_NAME).read_text(encoding="utf-8"))
    assert sea["stale"] is False
    assert sea["fetched_at"] == STAMP
    assert sea["naviguide_cycle"] == CYCLE
    assert sea["payload"]["position"]["longitude"] == pytest.approx(-170.0)

    again = adapter.fetch_live(
        tmp_path,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW + timedelta(minutes=20),
        client=client,
        allow_network=True,
        sleeper=_record(sleeps),
    )
    assert again.status == "skipped"
    assert again.reason == "cycle_already_fetched"
    assert again.network_calls == 0
    assert len(client.calls) == 2


def test_retries_use_backoff_then_succeed(tmp_path: Path) -> None:
    client = RecordingClient(marine_status=[503, 200])
    sleeps: list[float] = []
    adapter = _adapter(failure_threshold=5, max_attempts=3, backoff_base_seconds=1, backoff_factor=2)
    result = adapter.fetch_live(
        tmp_path,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW,
        client=client,
        allow_network=True,
        sleeper=_record(sleeps),
    )
    assert result.status == "stored"
    assert sleeps == [1.0]
    marine_calls = [call for call in client.calls if "marine" in urlsplit(call["url"]).hostname]
    assert len(marine_calls) == 2
    assert json.loads((tmp_path / SEA_STATE_NAME).read_text())["stale"] is False


def test_threshold_stops_the_rest_of_the_pass(tmp_path: Path) -> None:
    client = RecordingClient(marine_status=[503], forecast_status=[200])
    sleeps: list[float] = []
    adapter = _adapter(failure_threshold=1, max_attempts=3, backoff_base_seconds=5)
    result = adapter.fetch_live(
        tmp_path,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW,
        client=client,
        allow_network=True,
        sleeper=_record(sleeps),
    )
    assert result.status == "failed"
    assert result.reason == "upstream_failed"
    assert sleeps == []
    assert len(client.calls) == 1
    assert urlsplit(client.calls[0]["url"]).hostname == "marine-api.open-meteo.com"
    sea = json.loads((tmp_path / SEA_STATE_NAME).read_text(encoding="utf-8"))
    grib = json.loads((tmp_path / GRIB_SUMMARY_NAME).read_text(encoding="utf-8"))
    assert sea["stale"] is True
    assert sea["error"]["message"] == "HTTP 503"
    assert grib["stale"] is True
    assert grib["error"]["type"] == "CircuitOpen"
    again = adapter.fetch_live(
        tmp_path,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW,
        client=client,
        allow_network=True,
    )
    assert again.status == "skipped"
    assert len(client.calls) == 1


def test_redirect_is_not_followed_and_a_denied_location_is_not_stored(tmp_path: Path) -> None:
    client = RecordingClient(
        marine_status=[302],
        forecast_status=[200],
        location="https://naviguide.fr/voyage",
    )
    adapter = _adapter(max_attempts=1)
    result = adapter.fetch_live(
        tmp_path,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW,
        client=client,
        allow_network=True,
        sleeper=lambda _seconds: pytest.fail("sleep"),
    )
    assert result.status == "failed"
    blob = "\n".join(path.read_text(encoding="utf-8") for path in tmp_path.iterdir() if path.is_file())
    for host in FORBIDDEN_HOSTS:
        assert host not in blob.lower()
    sea = json.loads((tmp_path / SEA_STATE_NAME).read_text(encoding="utf-8"))
    assert sea["error"]["message"] == "HTTP 302"
    assert sea["stale"] is True


def test_transport_errors_do_not_keep_the_exception_text(tmp_path: Path) -> None:
    client = RecordingClient(boom=OSError("marker-should-not-persist"))
    adapter = _adapter(max_attempts=1)
    result = adapter.fetch_live(
        tmp_path,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=NOW,
        client=client,
        allow_network=True,
    )
    assert result.status == "failed"
    blob = (tmp_path / SEA_STATE_NAME).read_text(encoding="utf-8")
    assert "marker-should-not-persist" not in blob
    assert "upstream request failed" in blob


def test_a_failed_refresh_keeps_the_previous_payload(tmp_path: Path) -> None:
    adapter = OpenMeteoMarineAdapter()
    adapter.store(tmp_path, MARINE, FORECAST, latitude=LATITUDE, longitude=LONGITUDE, now=NOW)
    previous = json.loads((tmp_path / GRIB_SUMMARY_NAME).read_text(encoding="utf-8"))
    client = RecordingClient(marine_status=[200], forecast_status=[503])
    later = datetime(2026, 12, 2, 12, 10, tzinfo=UTC)
    result = OpenMeteoMarineAdapter().fetch_live(
        tmp_path,
        latitude=LATITUDE,
        longitude=LONGITUDE,
        now=later,
        client=client,
        allow_network=True,
        sleeper=lambda _seconds: None,
    )
    assert result.status == "failed"
    grib = json.loads((tmp_path / GRIB_SUMMARY_NAME).read_text(encoding="utf-8"))
    assert grib["stale"] is True
    assert grib["payload"] == previous["payload"]
    assert grib["error"]["previous_fetched_at"] == STAMP
    assert grib["error"]["message"] == "HTTP 503"


def _record(sink: list[float]) -> Callable[[float], None]:
    def _sleeper(seconds: float) -> None:
        sink.append(seconds)

    return _sleeper
