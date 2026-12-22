"""consolidate.py 의 순수 로직 테스트. 고정 입력만 쓴다."""

import json
from datetime import date, timedelta
from types import SimpleNamespace

import consolidate as c
import pandas as pd
import pytest

TODAY = date(2026, 12, 21)


def _ago(days):
    return (TODAY - timedelta(days=days)).isoformat()


def _feature(number, **props):
    return {
        "type": "Feature",
        "geometry": {"type": "Point", "coordinates": [126.9, 37.5]},
        "properties": {
            "title": f"매장{number}",
            "address": "서울 중구 세종대로 1",
            "link": f"https://redtable.global/ko/food/{number}",
            **props,
        },
    }


def _geo(*features):
    return {"type": "FeatureCollection", "features": list(features)}


def _history(**stores):
    return {"version": 1, "stores": {f"id:{k[1:]}": v for k, v in stores.items()}}


# ── apply_history ────────────────────────────────────────────────────


def test_first_run_is_a_baseline_not_all_new():
    geo = _geo(_feature(1))
    counts = c.apply_history(geo, _history(), {}, TODAY)
    assert counts["new"] == 0
    assert geo["features"][0]["properties"]["status"] == ""


def test_new_and_kept_stores():
    history = _history(_1={"first_seen": _ago(100), "last_seen": _ago(7)})
    geo = _geo(_feature(1), _feature(2))
    counts = c.apply_history(geo, history, {}, TODAY)
    kept, new = (f["properties"] for f in geo["features"])
    assert (kept["status"], kept["first_seen"], kept["last_seen"]) == ("", _ago(100), _ago(0))
    assert (new["status"], new["first_seen"]) == ("new", _ago(0))
    assert counts == {"total": 2, "active": 2, "unmapped": 0, "new": 1, "gone": 0}


@pytest.mark.parametrize("age, status", [(21, "new"), (22, "")])
def test_new_window_boundary(age, status):
    history = _history(_1={"first_seen": _ago(age), "last_seen": _ago(7)})
    geo = _geo(_feature(1))
    c.apply_history(geo, history, {}, TODAY)
    assert geo["features"][0]["properties"]["status"] == status


def test_missing_store_becomes_a_tombstone_from_the_previous_map():
    history = _history(_1={"first_seen": _ago(100), "last_seen": _ago(7)})
    previous = {"id:1": _feature(1, status="")}
    geo = _geo()
    counts = c.apply_history(geo, history, previous, TODAY)
    props = geo["features"][0]["properties"]
    assert (props["status"], props["last_seen"]) == ("gone", _ago(7))
    assert history["stores"]["id:1"]["feature"] == geo["features"][0]
    assert counts["gone"] == 1
    assert previous["id:1"]["properties"]["status"] == ""  # 원본은 그대로


@pytest.mark.parametrize("days, kept", [(28, True), (29, False)])
def test_tombstone_retention_boundary(days, kept):
    record = {"first_seen": _ago(100), "last_seen": _ago(days), "feature": _feature(1)}
    history = _history(_1=record)
    geo = _geo()
    c.apply_history(geo, history, {}, TODAY)
    assert bool(geo["features"]) is kept
    assert ("id:1" in history["stores"]) is kept


def test_returning_store_drops_its_tombstone_and_keeps_first_seen():
    record = {"first_seen": _ago(100), "last_seen": _ago(14), "feature": _feature(1)}
    history = _history(_1=record)
    geo = _geo(_feature(1))
    counts = c.apply_history(geo, history, {}, TODAY)
    assert history["stores"]["id:1"] == {"first_seen": _ago(100), "last_seen": _ago(0)}
    assert (counts["gone"], counts["new"]) == (0, 0)


def test_unmapped_but_listed_store_is_not_gone():
    history = _history(_1={"first_seen": _ago(100), "last_seen": _ago(7)})
    geo = _geo()
    counts = c.apply_history(geo, history, {"id:1": _feature(1)}, TODAY, {"id:1"})
    assert geo["features"] == []
    assert (counts["unmapped"], counts["gone"]) == (1, 0)
    assert history["stores"]["id:1"]["last_seen"] == _ago(0)


# ── 키·주소 ──────────────────────────────────────────────────────────


def test_store_key_prefers_the_shared_store_number():
    assert c.store_key({"link": "https://ydp.redtable.global/store/77"}) == "id:77"
    links = '[{"link": "https://redtable.global/ko/food/77", "source": "redtable"}]'
    assert c.store_key({"link": links}) == "id:77"


def test_store_key_falls_back_to_title_and_base_address():
    a = c.store_key({"title": "곱 (강남점)", "address": "서울 강남대로 1 2층"})
    b = c.store_key({"title": "곱", "address": "서울  강남대로 1"})
    assert a == b == "ta:곱|서울강남대로1"


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("", []),
        ("서울 중구 삼일대로 299", ["서울 중구 삼일대로 299, South Korea"]),
        (
            "서울 영등포구 당산로36길 12, 2층 02-123-4567",
            [
                "서울 영등포구 당산로36길 12 2층, South Korea",
                "서울 영등포구 당산로36길 12, South Korea",
            ],
        ),
        (
            "서울 도림로133길 14 미나리밭 오리사냥",
            [
                "서울 도림로133길 14 미나리밭 오리사냥, South Korea",
                "서울 도림로133길 14, South Korea",
            ],
        ),
    ],
)
def test_clean_address(raw, expected):
    assert c._clean_address(raw) == expected


def test_house_number_ignores_digits_inside_the_street_name():
    assert c._house_number("서울 당산로36길 12-3 1층") == "12-3"
    assert c._house_number("서울 당산로36길") is None


# ── 후보 선택 ────────────────────────────────────────────────────────


def _doc(kind, number="", y="37.5", x="126.9"):
    return {
        "address_type": kind,
        "y": y,
        "x": x,
        "road_address": {"main_building_no": number} if number else None,
    }


def test_pick_kakao_prefers_the_matching_house_number():
    docs = [_doc("ROAD_ADDR", "99", y="37.1"), _doc("ROAD_ADDR", "12", y="37.2")]
    assert c._pick_kakao(docs, "12-3") == (37.2, 126.9, "kakao-road")


def test_pick_kakao_downgrades_a_mismatched_number():
    assert c._pick_kakao([_doc("ROAD_ADDR", "99")], "12")[2] == "kakao-near"
    # 지번 결과는 번지까지 특정되므로 어긋난 도로명 결과보다 낫다.
    docs = [_doc("ROAD_ADDR", "99"), _doc("REGION"), _doc("REGION_ADDR")]
    assert c._pick_kakao(docs, "12")[2] == "kakao-jibun"


def test_pick_kakao_skips_broken_documents():
    assert c._pick_kakao([{"address_type": "ROAD"}, _doc("???")], None) is None


def _photon(**props):
    return SimpleNamespace(raw={"properties": props})


def test_pick_location_order_exact_near_street():
    unit = _photon(housenumber="B12")
    street = _photon(osm_key="highway", name="당산로")
    near = _photon(housenumber="12-1")
    exact = _photon(housenumber="12")
    pick = lambda *locs: c._pick_location(list(locs), "12", "당산로")  # noqa: E731
    assert pick(unit, street, near, exact) == (exact, "exact")
    assert pick(unit, street, near) == (near, "near")
    assert pick(unit, street) == (street, "street")
    assert pick(unit) is None


# ── 그룹 병합 ────────────────────────────────────────────────────────


def test_consolidate_group_merges_channels():
    group = pd.DataFrame(
        [
            {"title": "명동정", "address": "서울 중구 삼일대로 299 지하 1층", "phone": "",
             "category": "", "link": "https://ydp.redtable.global/store/7",
             "lat": float("nan"), "lon": float("nan"), "source": "ydp"},
            {"title": "명동정 본점", "address": "서울 중구 삼일대로 299", "phone": "02-1",
             "category": "한식", "link": "https://redtable.global/ko/food/7",
             "lat": 37.5, "lon": 126.9, "source": "redtable"},
        ]
    )
    merged = c.consolidate_group(group)
    assert merged["address"] == "서울 중구 삼일대로 299"
    assert (merged["lat"], merged["phone"], merged["category"]) == (37.5, "02-1", "한식")
    assert {link["source"] for link in c._parse_links(merged)} == {"redtable", "ydp", "benepia"}


# ── main (임시 디렉터리에서 끝까지) ──────────────────────────────────


@pytest.fixture
def workspace(tmp_path, monkeypatch):
    """data/·캐시·CSV 를 모두 임시 폴더로 돌리고 지오코더를 가짜로 바꾼다."""
    monkeypatch.setattr(c, "GOODS_TOOLS_DIR", str(tmp_path))
    monkeypatch.setattr(c, "OUTPUT_FILE", str(tmp_path / "map_data.json"))
    monkeypatch.setattr(c, "HISTORY_FILE", str(tmp_path / "store_history.json"))
    monkeypatch.setattr(c, "CACHE_FILE", str(tmp_path / "cache.json"))
    monkeypatch.setattr(
        c, "_init_geocoders", lambda: [("kakao", lambda query: (37.5, 126.9, "kakao-road"))]
    )
    monkeypatch.delenv("ALLOW_SHRINK", raising=False)
    return tmp_path


def _write_csvs(folder, day, redtable, ydp, benepia, coords=True):
    """채널별 매장 번호 목록으로 CSV 를 만든다."""
    for prefix, numbers in (
        ("must_eat_data", redtable), ("ydp_store_data", ydp), ("store_data", benepia)
    ):
        rows = [
            {"Title": f"매장{n}", "Address": f"서울 중구 세종대로 {n}", "Phone": "",
             "Category": "한식", "Link": f"https://redtable.global/ko/food/{n}"}
            for n in numbers
        ]
        if prefix == "must_eat_data":
            for row in rows:
                row["Latitude"], row["Longitude"] = ("37.51", "126.91") if coords else ("", "")
        pd.DataFrame(rows).to_csv(folder / f"{prefix}_{day}.csv", index=False)


def _read_map(folder):
    return json.loads((folder / "map_data.json").read_text(encoding="utf-8"))


def test_main_records_source_counts(workspace):
    _write_csvs(workspace, "20261214", range(10), range(5, 15), range(12, 20))
    assert c.main(["--local"]) == 0
    meta = _read_map(workspace)["metadata"]
    assert meta["source_counts"] == {"redtable": 10, "ydp": 10, "benepia": 8}
    assert meta["counts"]["active"] == 20


def test_main_refuses_a_channel_that_shrank_and_writes_nothing(workspace):
    _write_csvs(workspace, "20261214", range(10), range(10), range(10))
    assert c.main(["--local"]) == 0
    before = {p.name: p.read_bytes() for p in workspace.glob("*.json")}
    # 전체 매장 수는 그대로여도 채널 하나가 줄면 잡아야 한다.
    _write_csvs(workspace, "20991221", range(10), range(8), range(10))
    assert c.main(["--local"]) == 4
    assert {p.name: p.read_bytes() for p in workspace.glob("*.json")} == before
    assert c.main(["--local", "--allow-shrink"]) == 0
    assert _read_map(workspace)["metadata"]["source_counts"]["ydp"] == 8


def test_main_checks_the_total_when_channel_counts_are_unknown(workspace):
    _write_csvs(workspace, "20261214", range(10), range(10), range(10))
    assert c.main(["--local"]) == 0
    payload = _read_map(workspace)
    del payload["metadata"]["source_counts"]
    (workspace / "map_data.json").write_text(json.dumps(payload), encoding="utf-8")
    _write_csvs(workspace, "20991221", range(8), range(8), range(8))
    assert c.main(["--local"]) == 4


def test_allow_shrink_environment_variable(monkeypatch):
    # 워크플로의 allow_shrink 입력이 쓰는 경로
    monkeypatch.setenv("ALLOW_SHRINK", "")
    assert c._reject_shrunk_counts({"ydp": 10}, {"ydp": 1}, []) is not None
    monkeypatch.setenv("ALLOW_SHRINK", "1")
    assert c._reject_shrunk_counts({"ydp": 10}, {"ydp": 1}, []) is None


def test_main_refuses_when_only_one_channel_is_stale(workspace):
    meta = {"metadata": {"data_date": "2026-12-14"}, "features": []}
    (workspace / "map_data.json").write_text(json.dumps(meta), encoding="utf-8")
    _write_csvs(workspace, "20260618", [1], [2], [3])
    (workspace / "must_eat_data_20260618.csv").rename(workspace / "must_eat_data_20261221.csv")
    assert c.main(["--local"]) == 3
    assert c.main(["--local", "--allow-stale"]) == 0


def test_main_refuses_to_run_outside_ci_without_local_flag(workspace, monkeypatch):
    for key in (*c.CI_ENV_KEYS, "ALLOW_LOCAL_WRITE"):
        monkeypatch.delenv(key, raising=False)
    _write_csvs(workspace, "20261214", [1], [2], [3])
    assert c.main([]) == 2
    assert not (workspace / "map_data.json").exists()


def test_small_weekly_shrink_is_accepted():
    before = {"redtable": 158, "benepia": 210}
    assert c._reject_shrunk_counts(before, {"redtable": 151, "benepia": 200}, []) is None


def test_redtable_rows_without_coordinates_are_geocoded(workspace):
    _write_csvs(workspace, "20261214", [1], [2], [3], coords=False)
    assert c.main(["--local"]) == 0
    assert _read_map(workspace)["metadata"]["counts"]["unmapped"] == 0


def test_geocoding_leaves_existing_coordinates_alone(workspace):
    _write_csvs(workspace, "20261214", [1], [2], [3])
    assert c.main(["--local"]) == 0
    points = {
        f["properties"]["title"]: f["geometry"]["coordinates"]
        for f in _read_map(workspace)["features"]
    }
    assert points["매장1"] == [126.91, 37.51]


# ── 지오코드 캐시 ────────────────────────────────────────────────────

ADDRESS = "서울 중구 삼일대로 299"


def _missing(address=ADDRESS):
    nan = float("nan")
    return pd.DataFrame([{"address": address, "lat": nan, "lon": nan}])


@pytest.fixture
def kakao(monkeypatch, tmp_path):
    """상태 코드와 본문을 정할 수 있는 가짜 카카오 API."""
    state = SimpleNamespace(status=200, documents=[], calls=0)

    class FakeSession:
        def __init__(self):
            self.headers = {}

        def get(self, _url, **_kwargs):
            state.calls += 1
            return SimpleNamespace(
                status_code=state.status, json=lambda: {"documents": state.documents}
            )

    monkeypatch.setattr(c.requests, "Session", FakeSession)
    monkeypatch.setattr(c, "KAKAO_API_KEY", "test")
    monkeypatch.setattr(c, "KAKAO_DELAY_S", 0)
    monkeypatch.setattr(c, "CACHE_FILE", str(tmp_path / "cache.json"))
    return state


def _run(monkeypatch, cache, photon_result):
    monkeypatch.setattr(c, "_init_photon", lambda: lambda query: photon_result)
    return c.geocode_missing(_missing(), c._init_geocoders(), cache).loc[0]


@pytest.mark.parametrize("status", [401, 403])
def test_rejected_key_does_not_poison_the_cache(monkeypatch, kakao, status):
    cache = {}
    kakao.status = status
    row = _run(monkeypatch, cache, (37.1, 126.1, "street"))
    assert row["lat"] == 37.1  # 이번 주 지도에는 그대로 쓴다
    assert kakao.calls == 1

    kakao.status = 200
    kakao.documents = [_doc("ROAD_ADDR", "299", y="37.2", x="126.2")]
    row = _run(monkeypatch, cache, None)
    assert row["lat"] == 37.2
    assert cache[ADDRESS] == {"coords": [37.2, 126.2], "tier": "kakao-road"}


def test_every_address_after_a_rejected_key_stays_provisional(monkeypatch, kakao):
    kakao.status = 401
    monkeypatch.setattr(c, "_init_photon", lambda: lambda query: (37.1, 126.1, "exact"))
    df = pd.concat([_missing("서울 세종대로 1"), _missing("서울 세종대로 2")], ignore_index=True)
    cache = {}
    c.geocode_missing(df, c._init_geocoders(), cache)
    assert kakao.calls == 1  # 거부된 뒤에는 더 부르지 않는다
    assert [entry["provisional"] for entry in cache.values()] == [True, True]


def test_rejected_key_does_not_cache_a_miss(monkeypatch, kakao):
    cache = {}
    kakao.status = 401
    _run(monkeypatch, cache, None)
    assert cache == {}


def test_missing_key_keeps_photon_results_provisional(monkeypatch, kakao):
    monkeypatch.setattr(c, "KAKAO_API_KEY", "")
    cache = {}
    _run(monkeypatch, cache, (37.1, 126.1, "exact"))
    assert cache[ADDRESS]["provisional"] is True
    # 재시도마저 실패하면 임시 좌표라도 쓴다.
    assert _run(monkeypatch, cache, None)["lat"] == 37.1
    assert cache[ADDRESS]["provisional"] is True


def test_confirmed_results_are_cached_and_reused(monkeypatch, kakao):
    cache = {}
    assert _run(monkeypatch, cache, (37.1, 126.1, "exact"))["lat"] == 37.1
    assert "provisional" not in cache[ADDRESS]
    calls = kakao.calls
    _run(monkeypatch, cache, None)
    assert kakao.calls == calls

    cache = {}
    _run(monkeypatch, cache, None)
    assert cache == {ADDRESS: None}


def test_rejected_key_is_reported_as_a_ci_warning(monkeypatch, kakao, capsys):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    kakao.status = 401
    _run(monkeypatch, {}, None)
    assert "::warning::카카오 REST API 키가 거부" in capsys.readouterr().out
