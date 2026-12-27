"""当前所在地：零时区、跨时区时刻、保存与确认逻辑的回归测试。"""

import json
from datetime import datetime

import pytest

import bazi_tcm.location as loc
import bazi_tcm.server as server
from bazi_tcm.calendar_engine import calculate_natal_chart, calculate_transit_pillars, to_true_solar_time
from bazi_tcm.db import get_connection, init_db, save_profile

BIRTH = "1990-05-15T14:30:00"
LONDON = {"longitude": -0.1276, "timezone_name": "Europe/London"}


@pytest.fixture
def conn(tmp_path, monkeypatch):
    monkeypatch.setenv("BAZI_TCM_DB_PATH", str(tmp_path / "t.db"))
    monkeypatch.setenv("OBSIDIAN_VAULT_PATH", str(tmp_path / "vault"))
    monkeypatch.delenv("OBSIDIAN_SUBFOLDER", raising=False)
    monkeypatch.setattr(loc, "system_timezone", lambda: "Europe/London")
    c = get_connection()
    init_db(c)
    save_profile(c, name="甲某", birth_datetime=BIRTH, longitude=116.4)
    yield c
    c.close()


def _pillars(when, **kw):
    t = calculate_transit_pillars(calculate_natal_chart(BIRTH), when, **kw)
    return [p["干支"] for p in t["岁运柱列表"] if p["柱名"] != "大运"]


def test_utc_zero_offset_is_not_treated_as_missing(conn):
    solar, info = to_true_solar_time(datetime(2026, 12, 27, 18), **LONDON)
    assert info["基准经线"] == 0
    assert abs((solar - datetime(2026, 12, 27, 18)).total_seconds()) < 5 * 60
    prof = save_profile(conn, name="伦敦冬", birth_datetime="1990-01-15T12:00:00", **LONDON)
    assert prof["standard_meridian"] == 0


def test_day_and_hour_follow_local_solar_time():
    # 夏令时：钟表 17:30 约为真太阳时 16:24，属申时；23:30 尚未换日
    assert _pillars("2026-07-10T17:30:00", **LONDON)[2:] == ["乙酉", "甲申"]
    assert _pillars("2026-07-10T23:30:00", **LONDON)[2:] == ["乙酉", "丁亥"]


def test_year_and_month_follow_absolute_moment():
    # 2024 立春：北京 16:27 = 伦敦 08:27
    assert _pillars("2024-02-04T08:00:00", **LONDON)[:2] == ["癸卯", "乙丑"]
    assert _pillars("2024-02-04T09:00:00", **LONDON)[:2] == ["甲辰", "丙寅"]


def test_offset_in_input_wins_over_location():
    assert _pillars("2024-02-04T16:00:00+08:00", **LONDON)[:2] == ["癸卯", "乙丑"]


def test_confirmation_only_when_needed(conn, monkeypatch):
    ask = lambda: "需确认位置" in json.loads(server.analyze_date("甲某", "2026-07-10T17:30:00"))["岁运排盘"]["查询地点口径"]
    assert ask()
    assert json.loads(server.set_current_location("London"))["所在地"]["name"] == "伦敦"
    assert not ask()
    monkeypatch.setattr(loc, "system_timezone", lambda: "Asia/Tokyo")
    assert ask()
    server.set_current_location("东京")
    assert not ask()


def test_unlisted_city_needs_coordinates_then_is_remembered(conn):
    assert "错误" in json.loads(server.set_current_location("Bath"))
    assert "错误" in json.loads(server.set_current_location("Bath", -2.36, "Europe/Nowhere"))
    assert "错误" in json.loads(server.set_current_location("Bath", 236, "Europe/London"))
    server.set_current_location("Bath", -2.36, "Europe/London")
    server.set_current_location("伦敦")
    assert loc.resolve_location(conn, "bath")[0]["longitude"] == -2.36
    assert loc.resolve_location(conn)[0]["name"] == "伦敦"


def test_one_off_location_and_date_only(conn):
    server.set_current_location("伦敦")
    res = json.loads(server.find_similar_transits("甲某", "2026-07-10T17:30:00", location="东京"))
    assert res["查询地点口径"]["地点"] == "东京"
    assert loc.resolve_location(conn)[0]["name"] == "伦敦"
    assert "错误" in json.loads(server.analyze_date("甲某", "2026-07-10T17:30:00", location="不存在"))
    assert "查询地点口径" not in json.loads(server.analyze_date("甲某", "2026-07-10"))["岁运排盘"]


def test_wuyun_and_transit_agree_on_term_and_note_records_place(conn):
    server.set_current_location("伦敦")
    for when, term in (("2024-02-04T08:00:00", "大寒"), ("2024-02-04T09:00:00", "立春")):
        res = json.loads(server.analyze_date("甲某", when))
        assert res["岁运排盘"]["当前节气"] == res["五运六气"]["当前节气"] == term
        assert res["五运六气"]["运气岁次"] == "甲辰"
    out = json.loads(server.export_reading_to_obsidian("甲某", "2026-07-10T17:30:00", "测试", "正文"))
    assert "伦敦当地时间 2026-07-10 17:30:00" in open(out["笔记路径"], encoding="utf-8").read()
    ev = json.loads(server.log_life_event("甲某", "2026-07-10T17:30:00", "事", "述", location="东京"))
    assert "东京当地时间" in open(ev["Obsidian笔记"], encoding="utf-8").read()
