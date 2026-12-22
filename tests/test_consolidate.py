"""consolidate.py 의 순수 로직 테스트. 고정 입력만 쓴다."""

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
