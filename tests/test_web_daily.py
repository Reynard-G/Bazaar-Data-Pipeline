import datetime
import gzip
import io

import pytest

from web.daily import __main__ as command
from web.daily import build
from web.daily.build import daily_file

LAST = datetime.date(2026, 12, 24)
FILLS = {"first_day": "2026-09-19", "last_day": "2026-12-19"}


@pytest.fixture(autouse=True)
def few_items(monkeypatch):
    monkeypatch.setattr(build, "LEAST_NAMES", 1)


def noons(product, buy, sell, hourly=100, days=90, name="Name"):
    return [
        {"product_id": product, "display_name": name, "day": LAST - datetime.timedelta(days=back),
         "buy_order": buy, "sell_offer": sell, "sold": hourly * 24, "bought": hourly * 24}
        for back in range(days)
    ]


def test_past_prices_are_kept_for_items_that_could_be_listed():
    rows = [
        *noons("OFFER", 100, 110), *noons("NARROW", 100, 101), *noons("TRAP", 100, 200), *noons("SLOW", 100, 110, hourly=5),
        *noons("NPC", 100, 101), *noons("NO_OFFERS", 100, None),
    ]
    file = daily_file(rows, [{"id": "NPC", "npc_sell_price": 110}, {"id": "ELSEWHERE", "npc_sell_price": 5}], FILLS, LAST)
    assert list(file["history"]) == list(file["asks"]) == ["NPC", "OFFER"]
    assert file["npc"] == {"NPC": 110}
    assert len(file["names"]) == 6


def test_an_item_that_was_a_flip_only_this_week_has_its_past_prices():
    rows = noons("LATE", 100, 101)
    rows[3]["sell_offer"] = 110
    assert list(daily_file(rows, [], FILLS, LAST)["history"]) == ["LATE"]


def test_days_line_up_and_missing_ones_are_null():
    rows = noons("NEW", 12345.6, 13999.9, days=20)
    del rows[5]
    file = daily_file(rows, [], FILLS, LAST)
    prices = file["history"]["NEW"]
    assert len(file["dates"]) == len(prices) == 90
    assert (file["dates"][0], file["dates"][-1]) == ("2026-09-26", "2026-12-24")
    assert prices[:70] == [None] * 70 and prices[-6] is None and prices[-1] == 12350.0
    assert file["asks"]["NEW"][-1] == 14000.0


def test_unstackable_items_are_marked():
    items = [{"id": "SWORD", "unstackable": True}, {"id": "COAL"}, {"id": "ELSEWHERE", "unstackable": True}]
    assert daily_file(noons("SWORD", 100, 110) + noons("COAL", 1, 1.1), items, FILLS, LAST)["unstackable"] == ["SWORD"]


def test_a_day_without_prices_never_replaces_the_last_good_file(monkeypatch):
    with pytest.raises(ValueError, match="last good file"):
        daily_file(noons("COAL", 1, 1.1), [], FILLS, LAST + datetime.timedelta(days=1))
    monkeypatch.setattr(build, "LEAST_NAMES", 1000)
    with pytest.raises(ValueError, match="last good file"):
        daily_file(noons("COAL", 1, 1.1), [], FILLS, LAST)


def test_the_file_is_uploaded_compressed_under_its_day_and_signed_in(monkeypatch, capsys):
    sent = []
    monkeypatch.setattr(command, "identity_token", lambda audience: f"token for {audience}")
    monkeypatch.setattr(command.urllib.request, "urlopen", lambda request, timeout: sent.append(request) or io.BytesIO(b"Saved"))
    command.upload('{"names":{}}', LAST, "https://planner.test/past")
    [request] = sent
    assert (request.method, request.full_url) == ("PUT", "https://planner.test/past?day=2026-12-24")
    assert request.get_header("Authorization") == "Bearer token for https://planner.test/past"
    assert gzip.decompress(request.data) == b'{"names":{}}'
    assert capsys.readouterr().out == "Saved\n"
