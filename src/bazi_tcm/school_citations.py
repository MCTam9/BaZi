"""各流派典籍佐证：由盘面事实拟定检索词，并剔除与日主、月令不合的调候条文。

检索词只取馆藏典籍实有的用语（tests/test_school_citations.py 对照主库核验），
只用于查找原文，不构成辨证结论。
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from .constants import STEM_INFO
from .db import _fetch_passages_by_ids, _hide_repeats

BRANCHES = "寅卯辰巳午未申酉戌亥子丑"
MONTH_NAMES = ("正月", "二月", "三月", "四月", "五月", "六月", "七月", "八月", "九月", "十月", "十一月", "十二月")
SEASONS = "春夏秋冬"
# 按时辰分述的章节，如“酉月/甲日”（《八字月令》）
_HOUR_CHAPTER = re.compile(r"([子丑寅卯辰巳午未申酉戌亥])月/([甲乙丙丁戊己庚辛壬癸])日")
_CN_MONTH = {"正": 1, "一": 1, "二": 2, "三": 3, "四": 4, "五": 5, "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}

# 格局 → 该格成败用语
_GEJU_TERMS = {
    "正官": ("正官格", "官逢财印", "财旺生官", "伤官见官"),
    "七杀": ("七杀格", "食神制杀", "煞逢食制", "杀印相生"),
    "正财": ("财格", "财旺生官", "财逢食生"),
    "偏财": ("财格", "财旺生官", "财逢食生"),
    "正印": ("印绶格", "官印双全", "贪财坏印"),
    "偏印": ("印绶格", "偏印", "枭神夺食"),
    "食神": ("食神格", "食神生财", "枭神夺食"),
    "伤官": ("伤官格", "伤官佩印", "伤官生财", "伤官见官"),
    "建禄": ("建禄月劫", "建禄"),
    "月劫": ("建禄月劫", "阳刃格", "官煞制刃"),
}

# 机制标签中为典籍成语、可直接检索者；「金寒水冷」「火炎土燥」属寒热燥湿，归调候，不入旺衰派
_CLASSIC_PATTERNS = ("木坚金缺", "金多火熄", "土重木折")


def _climate_flags(climate: dict[str, Any]) -> tuple[bool, bool, bool, bool]:
    """返回（寒, 热, 湿, 燥），阈值与寒热燥湿倾向标签一致。"""
    temp, moist = climate["寒热分值"], climate["燥湿分值"]
    return temp <= -1.5, temp >= 1.5, moist >= 1.5, moist <= -1.5


def _tiaohou_terms(stem: str, branch: str) -> list[str]:
    idx = BRANCHES.index(branch)
    element = STEM_INFO[stem]["element"]
    return [f"{MONTH_NAMES[idx]}{stem}{element}", f"三{SEASONS[idx // 3]}{stem}{element}", f"{branch}月{stem}日"]


def _strength_terms(verdict: str, mechs: list[str]) -> tuple[str, list[str]]:
    if "偏旺" in verdict:
        label, terms = "身旺", ["日主旺相", "旺则宜泄", "宜泄宜伤"]
    elif "偏弱" in verdict:
        label, terms = "身弱", ["日主衰弱", "喜帮喜助"]
    else:
        label, terms = "中和", ["中和之理", "旺则宜泄", "喜帮喜助"]
    if any("通关" in m for m in mechs):
        terms.append("通关")
    return label, terms + [p for p in _CLASSIC_PATTERNS if p in mechs][:1]


def _six_channel(climate: dict[str, Any], mechs: list[str], guest_qi: str) -> tuple[str, list[str]]:
    cold, hot, damp, dry = _climate_flags(climate)
    if cold and damp:
        return "寒湿偏盛，太阴少阴虚寒如何辨治", ["太阴病", "自利不渴", "少阴病", "四逆汤"]
    if cold:
        return "阳虚阴寒，少阴病如何辨治", ["少阴病", "脉微细", "四逆汤", "附子汤"]
    if "木郁乘土" in mechs:
        return "肝木乘脾如何先治", ["见肝之病", "知肝传脾", "当先实脾"]
    if hot and dry:
        return "阳明热盛伤津如何辨治", ["阳明病", "口干舌燥", "大渴", "白虎加人参汤"]
    if "火炎水涸" in mechs or "水不涵木" in mechs:
        return "阴虚有热，心烦不得卧如何辨治", ["少阴病", "心中烦", "黄连阿胶汤"]
    if dry:
        return "津液不足、余热未清如何辨治", ["竹叶石膏汤", "麦门冬汤", "津液"]
    if damp:
        return "水气内停如何辨治", ["有水气", "真武汤"]
    channel = guest_qi[:2]
    return f"{channel}病的提纲与辨治", [f"{channel}之为病", f"{channel}病"]


def describe_shared_inputs(
    climate: dict[str, Any], mechs: list[str], resonance: list[str] | None = None
) -> dict[str, Any]:
    """列明各派结论取自哪些盘面数据，防止把同源结论当作多方印证。"""
    cold, hot, damp, dry = _climate_flags(climate)
    yin_deficient = "火炎水涸" in mechs or "水不涵木" in mechs
    channel_by_climate = cold or ("木郁乘土" not in mechs and ((hot and dry) or ((damp or dry) and not yin_deficient)))
    shared = ["调候派（岁运评估）", "补土派", "扶阳派"]
    other = {
        "格局派": "月令藏干与透干",
        "调候派（穷通字典）": "日主与月令",
        "旺衰派": "原局五行生扶占比",
        "盲派": "干支作用、宫位与神煞",
        "内经运气派": "岁次与节气",
    }
    if any("部分同源" in note for note in resonance or []):
        other["内经运气派"] = "岁次与节气（其中「同气相求」与流年、流月部分同源，不可称为独立印证）"
    if channel_by_climate:
        shared.append("经方六经派")
    else:
        other["经方六经派"] = "五行机制标签或当令客气"
    return {
        "同用寒热燥湿分值": shared,
        "分值": f"寒热 {climate['寒热分值']}、燥湿 {climate['燥湿分值']}",
        "其他依据": other,
        "读法": "同用一组分值的流派结论相近，属同源推演，只算一项依据，不得称为相互印证；其他各派依据不同，但多同出一个生辰，也并非完全独立。",
    }


def _spleen(climate: dict[str, Any], mechs: list[str]) -> tuple[str, list[str]]:
    cold, hot, damp, dry = _climate_flags(climate)
    if cold and damp:
        question, terms = "寒湿困脾、脾胃虚寒如何调治", ["寒湿", "升阳除湿", "草豆蔻丸", "温中"]
    elif cold:
        question, terms = "脾胃虚寒如何温中", ["脾胃虚弱", "温中", "沉寒", "草豆蔻丸"]
    elif damp:
        question, terms = "湿盛困脾如何升阳除湿", ["湿胜", "升阳除湿", "除风湿"]
    elif hot:
        question, terms = "暑热耗伤脾胃元气如何调治", ["热伤元气", "清暑益气汤", "阴火", "甘温"]
    elif dry:
        question, terms = "燥热伤津、脾胃不足如何调治", ["燥热", "津液", "清燥汤"]
    else:
        question, terms = "脾胃元气与升降", ["脾胃虚弱", "元气", "升降浮沉", "补中益气汤"]
    if "木郁乘土" in mechs:
        question, terms = f"肝木乘脾，{question}", ["肝木妄行", *terms]
    elif "土虚金泄" in mechs:
        question, terms = f"土不生金，{question}", ["肺之脾胃虚", *terms]
    return question, terms[:5]


def _yang(climate: dict[str, Any]) -> tuple[str, list[str]]:
    cold, hot, damp, dry = _climate_flags(climate)
    if cold and damp:
        return "阳虚而寒湿内盛如何温阳", ["阳虚", "阴盛", "附子理中", "四逆汤", "水湿"]
    if cold:
        return "阳虚阴盛如何回阳", ["阳虚", "阴盛", "回阳", "四逆汤"]
    if hot:
        return "火旺时如何分辨阴虚真热与虚阳上浮", ["辨认一切阴虚", "虚火上冲", "潜阳", "养阴"]
    if dry:
        return "阴虚津亏如何辨认", ["辨认一切阴虚", "真阴", "养阴"]
    if damp:
        return "阳气不足、水湿不化如何温化", ["阳虚", "水湿", "理中汤"]
    return "真阳为人身根本", ["真阳", "元阳", "坎中一阳"]


def build_school_searches(
    natal: dict[str, Any], wuyun: dict[str, Any], mechanics: dict[str, Any], geju: dict[str, str]
) -> dict[str, dict[str, Any]]:
    """按盘面事实为各流派拟定（检索问句, 检索关键词）。"""
    climate = mechanics["寒热燥湿调候"]
    mechs = mechanics["衍生病机与命理机制标签"]
    stem = natal["日主"]
    branch = _pillar(natal, "月柱")["地支"]
    element = natal["日主五行"]

    ge = geju["主格局"]
    ge_terms = next(terms for key, terms in _GEJU_TERMS.items() if key in ge)
    strength, strength_terms = _strength_terms(mechanics["日主旺衰参考"]["态势"], mechs)
    channel_q, channel_terms = _six_channel(climate, mechs, wuyun["当前气步"]["客气"])
    spleen_q, spleen_terms = _spleen(climate, mechs)
    yang_q, yang_terms = _yang(climate)

    year = wuyun["运气岁次"]
    opposite = "子丑寅卯辰巳午未申酉戌亥"[("子丑寅卯辰巳午未申酉戌亥".index(year[1]) + 6) % 12]
    pair = "".join(sorted((year[1], opposite), key="子丑寅卯辰巳午未申酉戌亥".index))
    excess = "太过" if "太过" in wuyun["中运"] else "不及"

    return {
        "格局派": {"检索问句": f"月令{ge}如何取用，成败救应", "检索关键词": list(ge_terms)},
        "调候派": {"检索问句": f"{stem}{element}生于{branch}月如何调候", "检索关键词": _tiaohou_terms(stem, branch)},
        "旺衰派": {"检索问句": f"日主{strength}，如何看衰旺与扶抑流通", "检索关键词": strength_terms},
        "内经运气派": {
            "检索问句": f"{year}年{wuyun['司天'][:2]}司天，{wuyun['中运五行']}运{excess}",
            "检索关键词": [f"岁{wuyun['中运五行']}{excess}", f"{pair}之岁", f"{wuyun['司天'][:2]}司天", year],
        },
        "经方六经派": {"检索问句": channel_q, "检索关键词": channel_terms},
        "补土派": {"检索问句": spleen_q, "检索关键词": spleen_terms},
        "扶阳派": {"检索问句": yang_q, "检索关键词": yang_terms},
    }


def _pillar(natal: dict[str, Any], name: str) -> dict[str, Any]:
    return next(p for p in natal["四柱"] if p["柱名"] == name)


def _months_in(numerals: str) -> set[int]:
    """“八”→{8}，“正二”→{1,2}，“十一”→{11}，“十一二”→{11,12}，“七八”→{7,8}，“腊”→{12}。"""
    if numerals == "腊":
        return {12}
    if numerals.startswith("十"):
        return {10 + _CN_MONTH[ch] for ch in numerals[1:]} or {10}
    return {_CN_MONTH[ch] for ch in numerals}


def tiaohou_fit(stem: str, branch: str, chapter: str, text: str) -> bool | None:
    """
    条文所论日主与月令是否合于命局：True 明确相合，False 明确不合，None 未指明。
    章节名优先；正文同时论及数月时，只要含本月即为相合。
    """
    idx = BRANCHES.index(branch)
    month, season = idx + 1, idx // 3
    heading = _HOUR_CHAPTER.search(chapter)
    if heading:
        return heading.group(1) == branch and heading.group(2) == stem
    about = re.search(r"论([甲乙丙丁戊己庚辛壬癸])[木火土金水]", chapter)
    if about and about.group(1) != stem:
        return False

    body = f"{chapter}\n{text}"
    named_stems: set[str] = set()
    fits: list[bool] = []
    for numerals, named in re.findall(r"([正一二三四五六七八九十]{1,3}|腊)月([甲乙丙丁戊己庚辛壬癸])[木火土金水]", body):
        named_stems.add(named)
        if named == stem:
            fits.append(month in _months_in(numerals))
    for name, stems in re.findall(r"([春夏秋冬])月?([甲乙丙丁戊己庚辛壬癸]{1,2})[木火土金水]", body):
        named_stems.update(stems)
        if stem in stems:
            fits.append(SEASONS.index(name) == season)
    if about:
        # “论某干”章内省去日主的小标题，如“十一二月：”；行文中提及他月者无冒号，不算
        fits += [
            month in _months_in(n) for n in re.findall(r"([正一二三四五六七八九十]{1,3}|腊)月(?=[：:])", text)
        ]
        # “喜用提要”逐月条目，如“酉月 用丁火煅金”；提要常跨至下一条而不重复标题，故只认条目开头
        entries = re.findall(r"(?:^|[。\n]|喜用提要)\s*([子丑寅卯辰巳午未申酉戌亥])月(?=[\s：:])", text)
        fits += [entry == branch for entry in entries]
    if fits:
        return any(fits)
    return False if named_stems else None


def tiaohou_passages(
    conn: sqlite3.Connection, natal: dict[str, Any], school: str = "调候派"
) -> tuple[list[int], set[int]]:
    """返回（明确论及本日主、本月令的条文编号, 按时辰分述而不含本时柱的条文编号）。"""
    stem, branch = natal["日主"], _pillar(natal, "月柱")["地支"]
    hour = _pillar(natal, "时柱")
    hour_name = f"{hour['天干']}{hour['地支']}"
    rows = conn.execute(
        """
        SELECT p.id, p.book_id, p.chapter, p.simplified_text
        FROM passages p JOIN books b ON b.id = p.book_id
        WHERE b.domain = '八字' AND b.school = ?
        ORDER BY p.book_id, p.chapter, p.section_index
        """,
        (school,),
    ).fetchall()
    out: list[int] = []
    other_hours: set[int] = set()
    place, carried = None, None
    for pid, book, chapter, text in rows:
        if (book, chapter) != place:
            place, carried = (book, chapter), None
        if not _HOUR_CHAPTER.search(chapter):
            # 其他章节提到的时辰只是举例，不限定本条及后文
            if tiaohou_fit(stem, branch, chapter, text):
                out.append(int(pid))
            continue
        named = re.findall(r"日([甲乙丙丁戊己庚辛壬癸][子丑寅卯辰巳午未申酉戌亥])时", text)
        # 段首即为新时辰标题者，不含上一时辰的续文
        opens_with_heading = re.match(r"\s*[子丑寅卯辰巳午未申酉戌亥]月[甲乙丙丁戊己庚辛壬癸]日..时", text)
        hours = set(named) | ({carried} if carried and not opens_with_heading else set())
        carried = named[-1] if named else carried
        if hours and hour_name not in hours:
            other_hours.add(int(pid))
        elif tiaohou_fit(stem, branch, chapter, text):
            out.append(int(pid))
    return out, other_hours


def matching_tiaohou(
    conn: sqlite3.Connection, natal: dict[str, Any], hits: list[dict[str, Any]], limit: int = 12
) -> list[dict[str, Any]]:
    """调候佐证候选：先列明确合于日主月令的条文，再补检索所得，剔除论他干、他月、他时者。"""
    stem, branch = natal["日主"], _pillar(natal, "月柱")["地支"]
    ids, other_hours = tiaohou_passages(conn, natal)
    docs = _fetch_passages_by_ids(conn, ids)
    out = [{**docs[i], "检索来源": "日主月令对应"} for i in ids]
    out += [
        h
        for h in hits
        if h["id"] not in docs
        and h["id"] not in other_hours
        and tiaohou_fit(stem, branch, h["章节"], h["文本"]) is not False
    ]
    return _hide_repeats(out)[:limit]


def pick(hits: list[dict[str, Any]], count: int = 3, per_book: int = 2) -> list[dict[str, Any]]:
    """取排名最前的条文，同一书先至多 per_book 条；不足时先补同书切题条文，最后才用弱相关条文。"""
    strong = [h for h in hits if "相关性提示" not in h]
    chosen: list[dict[str, Any]] = []
    for hit in strong:
        if len(chosen) < count and sum(c["书名"] == hit["书名"] for c in chosen) < per_book:
            chosen.append(hit)
    ids = {c["id"] for c in chosen}
    rest = [h for h in strong if h["id"] not in ids] + [h for h in hits if "相关性提示" in h]
    ids |= {h["id"] for h in rest[: count - len(chosen)]}
    return [h for h in hits if h["id"] in ids]
