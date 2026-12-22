import common
import pytest
import redtable
from bs4 import BeautifulSoup


def _soup(html):
    return BeautifulSoup(html, "html.parser")


def _store_card(number):
    return (
        '<div class="col-lg-4 col-md-4">'
        f'<a href="https://ydp.redtable.global/store/{number}"></a>'
        f'<h3 id="store_name">매장{number}</h3>'
        '<p id="store_name2">서울 영등포구 당산로 1 <span>02-123-4567</span></p>'
        '<span class="cate-nm">한식,분식</span></div>'
    )


def _serve(monkeypatch, module, pages):
    """fetch_soup 을 순서대로 pages 를 돌려주는 가짜로 바꾼다. None 은 요청 실패."""
    queue = list(pages)

    def fake_fetch(_session, _url, params=None):
        page = queue.pop(0)
        return None if page is None else _soup(page)

    monkeypatch.setattr(module, "fetch_soup", fake_fetch)


@pytest.fixture
def saved(monkeypatch):
    calls = []

    def fake_save(rows, prefix, columns=None):
        calls.append(rows)

    monkeypatch.setattr(common, "save_csv", fake_save)
    monkeypatch.setattr(redtable, "save_csv", fake_save)
    monkeypatch.setattr(redtable, "DETAIL_DELAY_S", 0)
    return calls


# ── ydp / benepia ────────────────────────────────────────────────────


def test_store_list_reads_until_empty_page(monkeypatch, saved):
    _serve(monkeypatch, common, [_store_card(1), _store_card(2), "<div></div>"])
    assert common.scrape_store_list("ydp", "u{}", "p") == 0
    assert saved[0][0] == {
        "Title": "매장1",
        "Address": "서울 영등포구 당산로 1",
        "Phone": "02-123-4567",
        "Category": "한식",
        "Link": "https://ydp.redtable.global/store/1",
    }
    assert len(saved[0]) == 2


def test_store_list_fails_when_one_page_is_missing(monkeypatch, saved):
    _serve(monkeypatch, common, [_store_card(1), None, _store_card(3), ""])
    assert common.scrape_store_list("ydp", "u{}", "p") == 1
    assert saved == []


# ── redtable ─────────────────────────────────────────────────────────


def _must_eat_page(count):
    return "".join(
        f"""<div class="card-musteat" onclick="go('https://redtable.global/food/{i}')">"""
        f'<h3 class="musteat-title">매장{i}</h3></div>'
        for i in range(count)
    )


DETAIL = '<h5 id="address">서울 중구 삼일대로 299</h5><a href="/map?query=37.5615,126.9884">지도</a>'


def test_redtable_collects_details(monkeypatch, saved):
    _serve(monkeypatch, redtable, [_must_eat_page(1), "", DETAIL])
    assert redtable.main() == 0
    row = saved[0][0]
    assert row["Link"] == "https://redtable.global/ko/food/0"
    assert (row["Latitude"], row["Longitude"]) == ("37.5615", "126.9884")


def test_redtable_fails_when_list_page_is_missing(monkeypatch, saved):
    _serve(monkeypatch, redtable, [_must_eat_page(1), None, DETAIL])
    assert redtable.main() == 1
    assert saved == []


@pytest.mark.parametrize("failures, code", [(1, 0), (2, 1)])
def test_redtable_tolerates_only_a_few_detail_failures(monkeypatch, saved, failures, code):
    details = [None] * failures + [DETAIL] * (20 - failures)
    _serve(monkeypatch, redtable, [_must_eat_page(20), "", *details])
    assert redtable.main() == code
    assert len(saved) == (0 if code else 1)


def test_parse_coords_reads_current_markup_and_rejects_out_of_range():
    route = "<div class='store-map'><div onclick=\"go('37.5012,126.9012')\"></div></div>"
    assert redtable._parse_coords(_soup(route)) == ("37.5012", "126.9012")
    assert redtable._parse_coords(_soup("<p>12.3456, 99.1234</p>")) == ("", "")


def test_split_address_phone():
    assert common.split_address_phone("서울 당산로 1 02-123-4567") == ("서울 당산로 1", "02-123-4567")
    assert common.split_address_phone("서울 당산로 1") == ("서울 당산로 1", "")
