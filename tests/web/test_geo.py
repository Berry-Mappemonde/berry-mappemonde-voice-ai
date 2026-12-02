"""Antimeridian splits for the local chart."""

from __future__ import annotations

from voice_ai.web.geo import max_jump, normalize_coordinate, split_antimeridian


def test_longitude_already_in_range_is_unchanged() -> None:
    assert normalize_coordinate(46.159, -1.152) == (46.159, -1.152)


def test_longitude_past_180_folds_into_range() -> None:
    assert normalize_coordinate(0, 190) == (0.0, -170.0)


def test_empty_and_single_point_routes() -> None:
    assert split_antimeridian([]) == []
    assert split_antimeridian([(14.6, -61.05)]) == [[(14.6, -61.05)]]


def test_atlantic_leg_stays_one_segment() -> None:
    pieces = split_antimeridian([(46.159, -1.152), (41.919, 8.739)])
    assert len(pieces) == 1
    assert [point[1] for point in pieces[0]] == [-1.152, 8.739]
    assert max_jump(pieces[0]) < 180


def test_eastbound_dateline_cross_is_split() -> None:
    pieces = split_antimeridian([(0.0, 170.0), (0.0, -170.0)])
    assert len(pieces) == 2
    assert pieces[0][0] == (0.0, 170.0)
    assert pieces[0][-1] == (0.0, 180.0)
    assert pieces[1][0] == (0.0, -180.0)
    assert pieces[1][-1] == (0.0, -170.0)
    assert max_jump(pieces[0]) <= 180
    assert max_jump(pieces[1]) <= 180


def test_westbound_pacific_cross_is_split() -> None:
    pieces = split_antimeridian([(-13.282, -176.173), (-22.276, 166.457)])
    assert len(pieces) == 2
    assert pieces[0][-1][1] == -180.0
    assert pieces[1][0][1] == 180.0
    assert pieces[1][-1] == (-22.276, 166.457)
    assert max_jump(pieces[0]) < 30
    assert max_jump(pieces[1]) < 30
