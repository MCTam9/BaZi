"""流派佐证检索：检索词随盘面而变，调候条文须合于日主与月令。"""

import json
from pathlib import Path

import pytest

import bazi_tcm.school_citations as sc
import bazi_tcm.server as server
from bazi_tcm.calendar_engine import calculate_natal_chart, calculate_transit_pillars
from bazi_tcm.db import count_term_matches, get_connection, init_db, insert_passage, save_profile, upsert_book
from bazi_tcm.elemental_engine import analyze_elemental_mechanics, compare_schools_analysis
from bazi_tcm.wuyun_liuqi import calculate_wuyun_liuqi

LIBRARY = Path(__file__).parents[1] / "data" / "bazi_tcm.db"


def _views(birth, date="2026-12-28"):
    natal = calculate_natal_chart(birth, gender="男")
    transit, wuyun = calculate_transit_pillars(natal, date), calculate_wuyun_liuqi(date)
    mech = analyze_elemental_mechanics(natal, transit, wuyun)
    out = compare_schools_analysis(natal, transit, wuyun, mech)
    return {**out["八字四派视角"], **out["中医四派视角"]}


@pytest.mark.parametrize(
    "stem, branch, chapter, text, expected",
    [
        ("甲", "酉", "酉月/甲日", "", True),
        ("甲", "酉", "丑月/甲日", "八月甲木", False),
        ("甲", "酉", "酉月/乙日", "", False),
        ("甲", "酉", "三冬甲木", "冬月甲木，寒气愈重", False),
        ("甲", "酉", "三夏甲木", "夏月甲木，根干叶枯", False),
        ("甲", "酉", "穷通宝鉴：论甲木", "七月甲木。八月甲木，丁火为尊。", True),
        ("甲", "酉", "穷通宝鉴：论甲木", "甲木参天，脱胎要火", None),
        ("甲", "酉", "穷通宝鉴：论丙火", "丙火猛烈", False),
        ("甲", "酉", "评注", "八月乙木，芝兰蒿草", False),
        ("甲", "卯", "评注", "正二月甲木", True),
        ("甲", "子", "评注", "十一月甲木", True),
        ("甲", "寅", "评注", "十一月甲木", False),
        ("甲", "丑", "评注", "十二月甲木", True),
        ("辛", "午", "三夏庚辛金", "夏月金弱", True),
        ("丁", "申", "评注", "七八月丁火", True),
        ("戊", "丑", "评注", "十一二月戊土", True),
        ("戊", "亥", "评注", "十一二月戊土", False),
        ("壬", "丑", "评注", "腊月壬水，先取丙火", True),
        ("壬", "子", "评注", "腊月壬水，先取丙火", False),
        # “论某干”章内省去日主的小标题须带冒号
        ("戊", "丑", "穷通宝鉴：论戊土", "十月戊土，先用甲木。十一二月：严寒冰冻", True),
        ("戊", "午", "穷通宝鉴：论戊土", "十月戊土。生于五月，火旺", False),
        ("戊", "午", "穷通宝鉴：论戊土", "生于五月，火旺秉令", None),
        # 喜用提要跨条：各条只合所载月份
        ("辛", "戌", "穷通宝鉴：论辛金", "辛金喜用提要 寅月 用己土。\n戌月 火土为病。", True),
        ("辛", "子", "穷通宝鉴：论辛金", "辛金喜用提要 寅月 用己土。\n戌月 火土为病。", False),
        ("辛", "子", "穷通宝鉴：论辛金", "亥月 先壬后丙。\n子月 不能缺丙火。丑月 同上。", True),
        ("辛", "丑", "穷通宝鉴：论辛金", "亥月 先壬后丙。\n子月 不能缺丙火。丑月 同上。", True),
        ("甲", "寅", "穷通宝鉴：论甲木", "甲木喜用提要寅月：调合气候为要", True),
        ("甲", "酉", "穷通宝鉴：论甲木", "甲木逢酉月 则弱", None),
        ("甲", "酉", "评注", "酉月 用丁", None),
    ],
)
def test_tiaohou_fit(stem, branch, chapter, text, expected):
    assert sc.tiaohou_fit(stem, branch, chapter, text) is expected


def test_searches_follow_the_chart():
    summer, winter = _views("1990-05-15T14:30:00"), _views("1973-12-12T23:30:00")
    assert summer["调候派"]["检索关键词"] == ["四月庚金", "三夏庚金", "巳月庚日"]
    assert winter["调候派"]["检索关键词"] == ["十一月癸水", "三冬癸水", "子月癸日"]
    assert summer["内经运气派"]["检索关键词"] == ["岁水太过", "子午之岁", "少阴司天", "丙午"]
    for school in ("补土派", "扶阳派", "经方六经派"):
        assert summer[school]["检索关键词"] != winter[school]["检索关键词"]


def test_every_chart_gets_searches():
    for month in range(1, 13):
        for hour in ("02:00:00", "13:00:00"):
            views = _views(f"1987-{month:02d}-17T{hour}", f"20{20 + month}-{month:02d}-11")
            assert all(v["检索问句"] and len(v["检索关键词"]) >= 2 for k, v in views.items() if k != "盲派")


def _climate(temp, moist):
    return {"寒热分值": temp, "燥湿分值": moist}


@pytest.mark.skipif(not LIBRARY.exists(), reason="需要本机主库")
def test_every_search_term_occurs_in_the_library():
    terms = {t for ts in sc._GEJU_TERMS.values() for t in ts} | set(sc._CLASSIC_PATTERNS)
    for verdict in ("日主偏旺", "日主偏弱", "日主中和"):
        terms |= set(sc._strength_terms(verdict, ["木通关化水生火"])[1])
    for temp in (-3, 0, 3):
        for moist in (-3, 0, 3):
            climate = _climate(temp, moist)
            terms |= set(sc._yang(climate)[1])
            for mechs in ([], ["木郁乘土"], ["土虚金泄"], ["火炎水涸"]):
                terms |= set(sc._spleen(climate, mechs)[1])
                for guest in ("厥阴", "少阴", "太阴", "少阳", "阳明", "太阳"):
                    terms |= set(sc._six_channel(climate, mechs, guest)[1])
    for el in "木火土金水":
        terms |= {f"岁{el}太过", f"岁{el}不及"}
    conn = get_connection(LIBRARY)
    counts = count_term_matches(conn, " ".join(sorted(terms)))
    conn.close()
    assert len(counts) == len(terms)
    assert [t for t, n in counts.items() if n == 0] == []


@pytest.mark.skipif(not LIBRARY.exists(), reason="需要本机主库")
def test_library_covers_every_stem_and_month():
    conn = get_connection(LIBRARY)
    pillars = lambda branch: [{"柱名": "月柱", "天干": "", "地支": branch}, {"柱名": "时柱", "天干": "甲", "地支": "子"}]
    missing = [
        stem + branch
        for stem in "甲乙丙丁戊己庚辛壬癸"
        for branch in sc.BRANCHES
        if not sc.tiaohou_passages(conn, {"日主": stem, "四柱": pillars(branch)})[0]
    ]
    conn.close()
    assert missing == []


def test_pick_prefers_relevant_over_variety():
    hit = lambda i, book, weak=False: {"id": i, "书名": book, **({"相关性提示": "弱相关"} if weak else {})}
    ids = lambda hits: [h["id"] for h in sc.pick(hits)]
    assert ids([hit(1, "甲"), hit(2, "甲"), hit(3, "甲"), hit(4, "乙")]) == [1, 2, 4]
    assert ids([hit(1, "甲"), hit(2, "甲"), hit(3, "甲"), hit(4, "乙", weak=True)]) == [1, 2, 3]
    assert ids([hit(1, "甲"), hit(2, "乙", weak=True)]) == [1, 2]


def test_wrong_season_is_never_quoted(tmp_path, monkeypatch):
    path = tmp_path / "s.db"
    conn = get_connection(path)
    init_db(conn)
    save_profile(conn, name="测试", birth_datetime="1990-05-15T14:30:00", gender="男")  # 庚日巳月癸未时
    book = upsert_book(conn, "测试月令", "八字", "调候派")
    insert_passage(conn, book, "巳月/庚日", 1, "巳月庚日壬午时 甲说。巳月庚日癸未时 乙说。")
    insert_passage(conn, book, "巳月/庚日", 2, "承前续论未时。")
    insert_passage(conn, book, "巳月/庚日", 3, "巳月庚日甲申时 丙说。")
    insert_passage(conn, book, "巳月/庚日", 4, "承前续论申时。")
    insert_passage(conn, book, "三冬庚金", 1, "三冬庚金，调候寒暖燥湿，四月庚金不同。")
    insert_passage(conn, book, "子月/庚日", 1, "子月庚日，调候。四月庚金。")
    conn.commit()
    monkeypatch.setattr(server, "_boot_db", lambda: get_connection(path))
    monkeypatch.setattr(server, "rerank_groups", lambda groups: ([c for _, c in groups], None))
    fn = getattr(server.compare_schools, "fn", server.compare_schools)
    out = json.loads(fn("测试", "2026-12-28"))
    texts = [h["文本"] for h in out["各流派典籍佐证"]["调候派"]]
    assert any("癸未时" in t for t in texts) and any("续论未时" in t for t in texts)
    assert not any("子月" in t or "申时" in t for t in texts)
    assert "盲派" in out["佐证不足"] and "旺衰派" in out["佐证不足"]


def test_search_hits_for_other_hours_are_dropped(tmp_path):
    conn = get_connection(tmp_path / "h.db")
    init_db(conn)
    book = upsert_book(conn, "测试月令", "八字", "调候派")
    for i, text in enumerate(["巳月庚日癸未时 乙说。", "巳月庚日甲申时 丙说。", "承前续论申时。"], start=1):
        insert_passage(conn, book, "巳月/庚日", i, text)
    rows = conn.execute("SELECT id, chapter, simplified_text FROM passages ORDER BY id").fetchall()
    hits = [{"id": r[0], "书名": "测试月令", "章节": r[1], "文本": r[2]} for r in rows]
    natal = calculate_natal_chart("1990-05-15T14:30:00", gender="男")
    assert [h["文本"] for h in sc.matching_tiaohou(conn, natal, hits)] == ["巳月庚日癸未时 乙说。"]
    conn.close()


def test_hour_example_does_not_hide_later_passages(tmp_path):
    conn = get_connection(tmp_path / "e.db")
    init_db(conn)
    book = upsert_book(conn, "测试宝鉴", "八字", "调候派")
    texts = ["三月庚金。或庚午日壬午时，此人必贵。"] + [f"四月庚金，其{i}。" for i in range(10)]
    for i, text in enumerate(texts, start=1):
        insert_passage(conn, book, "论庚金", i, text)
    natal = calculate_natal_chart("1990-05-15T14:30:00", gender="男")  # 庚日巳月癸未时
    ids, other_hours = sc.tiaohou_passages(conn, natal)
    assert len(ids) == 10 and other_hours == set()
    # 相合者多于八条时，仍须全部进入精排，并留有检索所得
    hit = {"id": 999, "书名": "测试宝鉴", "章节": "论庚金", "文本": "夏月庚金，另说。"}
    assert [h["id"] for h in sc.matching_tiaohou(conn, natal, [hit])] == [*ids, 999]
    conn.close()
