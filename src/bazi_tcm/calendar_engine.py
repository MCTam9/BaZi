"""基于 tyme4py 的确定性八字排盘与真太阳时、大运、流年、流月、流日计算引擎。"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from tyme4py.eightchar import ChildLimit
from tyme4py.eightchar.provider.impl import DefaultEightCharProvider, LunarSect2EightCharProvider
from tyme4py.enums import Gender
from tyme4py.lunar import LunarHour
from tyme4py.solar import SolarDay, SolarTime

from .constants import (
    BRANCH_INFO,
    PILLAR_PALACES,
    STEM_INFO,
    get_ten_god,
    get_twelve_stage,
)
from .qiongtong_shensha import calculate_shensha, evaluate_qiongtong_tiaohou


def equation_of_time_minutes(dt: datetime) -> float:
    """近似计算均时差（分钟），用于真太阳时修正。"""
    day_of_year = dt.timetuple().tm_yday
    b = 2 * math.pi * (day_of_year - 81) / 365.0
    return 9.87 * math.sin(2 * b) - 7.53 * math.cos(b) - 1.5 * math.sin(b)


def to_true_solar_time(
    dt: datetime,
    longitude: float | None = None,
    standard_meridian: float | None = None,
    timezone_name: str = "Asia/Shanghai",
    auto_dst: bool = True,
) -> tuple[datetime, dict[str, Any]]:
    """
    先还原历史夏令时（DST），再根据出生地经度与均时差换算真太阳时。
    即使未提供经度，只要命中历史夏令时（如中国 1986-1991 或海外夏令时）也会自动扣除夏令时偏移。
    """
    dst_delta = timedelta(0)
    std_meridian = standard_meridian
    raw_str = dt.strftime("%Y-%m-%d %H:%M:%S")

    if dt.tzinfo is not None:
        aware_dt = dt
        dst_delta = aware_dt.dst() or timedelta(0)
        total_offset = aware_dt.utcoffset() or timedelta(hours=8)
        std_offset = total_offset - dst_delta
        base_naive = aware_dt.replace(tzinfo=None)
    else:
        try:
            tz = ZoneInfo(timezone_name)
            aware_dt = dt.replace(tzinfo=tz)
            dst_delta = aware_dt.dst() or timedelta(0)
            total_offset = aware_dt.utcoffset() or timedelta(hours=8)
            std_offset = total_offset - dst_delta
        except Exception:
            std_offset = timedelta(hours=8)
        base_naive = dt

    if std_meridian is None:
        std_meridian = round((std_offset.total_seconds() / 3600.0) * 15.0, 2)

    dst_offset_min = -dst_delta.total_seconds() / 60.0 if (auto_dst and dst_delta != timedelta(0)) else 0.0
    std_dt = base_naive + timedelta(minutes=dst_offset_min)

    if longitude is None:
        return std_dt, {
            "启用真太阳时": False,
            "时区": timezone_name,
            "是否命中夏令时": dst_offset_min != 0.0,
            "夏令时修正分钟": round(dst_offset_min, 2),
            "基准经线": std_meridian,
            "原始时间": raw_str,
            "排盘时间": std_dt.strftime("%Y-%m-%d %H:%M:%S"),
            "总修正分钟": round(dst_offset_min, 2),
        }

    lon_offset_min = (longitude - std_meridian) * 4.0
    eot_min = equation_of_time_minutes(std_dt)
    total_min = dst_offset_min + lon_offset_min + eot_min
    corrected = base_naive + timedelta(minutes=total_min)
    return corrected, {
        "启用真太阳时": True,
        "时区": timezone_name,
        "是否命中夏令时": dst_offset_min != 0.0,
        "夏令时修正分钟": round(dst_offset_min, 2),
        "经度": longitude,
        "基准经线": std_meridian,
        "经度差分钟": round(lon_offset_min, 2),
        "均时差分钟": round(eot_min, 2),
        "总修正分钟": round(total_min, 2),
        "原始时间": raw_str,
        "排盘时间": corrected.strftime("%Y-%m-%d %H:%M:%S"),
    }


def _describe_pillar(label: str, gan_zhi: str, day_stem: str, sound: str = "", kong_wang: list[str] | None = None) -> dict[str, Any]:
    stem, branch = gan_zhi[0], gan_zhi[1]
    hidden = []
    for h_stem, weight in BRANCH_INFO[branch]["hidden_stems"]:
        hidden.append(
            {
                "天干": h_stem,
                "五行": STEM_INFO[h_stem]["element"],
                "十神": get_ten_god(day_stem, h_stem),
                "权重": weight,
            }
        )

    info: dict[str, Any] = {
        "柱名": label,
        "干支": gan_zhi,
        "天干": stem,
        "地支": branch,
        "天干五行": STEM_INFO[stem]["element"],
        "天干阴阳": STEM_INFO[stem]["yinyang"],
        "地支五行": BRANCH_INFO[branch]["element"],
        "地支阴阳": BRANCH_INFO[branch]["yinyang"],
        "十神": "日主" if label == "日柱" else get_ten_god(day_stem, stem),
        "藏干": hidden,
        "日主长生": get_twelve_stage(day_stem, branch),
        "自坐长生": get_twelve_stage(stem, branch),
    }
    if sound:
        info["纳音"] = sound
    if kong_wang is not None:
        info["旬空"] = kong_wang
    if label in PILLAR_PALACES:
        info["宫位象法"] = PILLAR_PALACES[label]
    return info


def _parse_gender(gender: str) -> Gender:
    if gender in ("男", "乾", "乾造", "M", "male", "man"):
        return Gender.MAN
    if gender in ("女", "坤", "坤造", "F", "female", "woman"):
        return Gender.WOMAN
    raise ValueError(f"无法识别性别：{gender}（请使用“男”或“女”）")


def calculate_natal_chart(
    birth_datetime: str,
    gender: str = "男",
    longitude: float | None = None,
    standard_meridian: float | None = None,
    timezone_name: str = "Asia/Shanghai",
    auto_dst: bool = True,
    zi_sect: str = "23点换日",
) -> dict[str, Any]:
    """计算完整原局八字（支持历史夏令时还原、早晚子时口径切换）、节气司令、纳音、空亡、十步大运、穷通调候与核心神煞。"""
    dt = datetime.fromisoformat(birth_datetime)
    solar_dt, tst_info = to_true_solar_time(
        dt,
        longitude=longitude,
        standard_meridian=standard_meridian,
        timezone_name=timezone_name,
        auto_dst=auto_dst,
    )

    st = SolarTime.from_ymd_hms(
        solar_dt.year,
        solar_dt.month,
        solar_dt.day,
        solar_dt.hour,
        solar_dt.minute,
        solar_dt.second,
    )

    # 通过 LunarHour.provider 精确切换早晚子时口径，并在退出时恢复默认避免全局状态污染
    use_sect2 = zi_sect in ("夜子时不换日", "晚子时不换日", "sect2")
    canonical_zi_sect = "夜子时不换日" if use_sect2 else "23点换日"
    prev_provider = LunarHour.provider
    try:
        LunarHour.provider = LunarSect2EightCharProvider() if use_sect2 else DefaultEightCharProvider()
        ec = st.get_lunar_hour().get_eight_char()
    finally:
        LunarHour.provider = prev_provider

    sd = st.get_solar_day()

    year_sc = ec.get_year()
    month_sc = ec.get_month()
    day_sc = ec.get_day()
    hour_sc = ec.get_hour()

    day_stem = day_sc.get_name()[0]
    pillars = [
        _describe_pillar(
            "年柱",
            year_sc.get_name(),
            day_stem,
            sound=year_sc.get_sound().get_name(),
            kong_wang=[b.get_name() for b in year_sc.get_extra_earth_branches()],
        ),
        _describe_pillar(
            "月柱",
            month_sc.get_name(),
            day_stem,
            sound=month_sc.get_sound().get_name(),
            kong_wang=[b.get_name() for b in month_sc.get_extra_earth_branches()],
        ),
        _describe_pillar(
            "日柱",
            day_sc.get_name(),
            day_stem,
            sound=day_sc.get_sound().get_name(),
            kong_wang=[b.get_name() for b in day_sc.get_extra_earth_branches()],
        ),
        _describe_pillar(
            "时柱",
            hour_sc.get_name(),
            day_stem,
            sound=hour_sc.get_sound().get_name(),
            kong_wang=[b.get_name() for b in hour_sc.get_extra_earth_branches()],
        ),
    ]

    gender_enum = _parse_gender(gender)
    cl = ChildLimit(st, gender_enum)
    start_df = cl.get_start_decade_fortune()
    decade_fortunes = []
    for i in range(10):
        df = start_df.next(i)
        sc = df.get_sixty_cycle()
        start_year = df.get_start_sixty_cycle_year().get_year()
        decade_fortunes.append(
            {
                "步数": i + 1,
                "干支": sc.get_name(),
                "十神": get_ten_god(day_stem, sc.get_name()[0]),
                "起始虚岁": df.get_start_age(),
                "结束虚岁": df.get_end_age(),
                "起始年份": start_year,
                "结束年份": start_year + 9,
                "柱详情": _describe_pillar(
                    f"第{i + 1}步大运",
                    sc.get_name(),
                    day_stem,
                    sound=sc.get_sound().get_name(),
                ),
            }
        )

    term = sd.get_term()
    term_day = sd.get_term_day()
    lunar_day = sd.get_lunar_day()

    natal_dict: dict[str, Any] = {
        "造别": "乾造" if gender_enum == Gender.MAN else "坤造",
        "早晚子时口径": canonical_zi_sect,
        "真太阳时信息": tst_info,
        "公历": solar_dt.strftime("%Y-%m-%d %H:%M:%S"),
        "农历": str(lunar_day),
        "节气": f"{term.get_name()}第{term_day.get_day_index() + 1}天",
        "人元司令分野": str(sd.get_hide_heaven_stem_day()),
        "日主": day_stem,
        "日主五行": STEM_INFO[day_stem]["element"],
        "日主阴阳": STEM_INFO[day_stem]["yinyang"],
        "月令": month_sc.get_name()[1],
        "八字简写": f"{year_sc.get_name()} {month_sc.get_name()} {day_sc.get_name()} {hour_sc.get_name()}",
        "四柱": pillars,
        "胎元": ec.get_fetal_origin().get_name(),
        "命宫": ec.get_own_sign().get_name(),
        "身宫": ec.get_body_sign().get_name(),
        "起运信息": {
            "顺逆": "顺行" if cl.is_forward() else "逆行",
            "童限": f"{cl.get_year_count()}年{cl.get_month_count()}个月{cl.get_day_count()}天",
            "起运时间": str(cl.get_end_time()),
        },
        "大运列表": decade_fortunes,
    }
    natal_dict["穷通调候评估"] = evaluate_qiongtong_tiaohou(natal_dict)
    natal_dict["核心神煞"] = calculate_shensha(pillars)
    return natal_dict


def calculate_transit_pillars(
    natal_chart: dict[str, Any],
    target_date: str,
) -> dict[str, Any]:
    """计算指定日期（或日期时间）的大运、流年、流月、流日（及流时）。"""
    has_time = "T" in target_date or " " in target_date
    if has_time:
        dt = datetime.fromisoformat(target_date)
    else:
        dt = datetime.fromisoformat(f"{target_date}T12:00:00")

    st = SolarTime.from_ymd_hms(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second)
    sd = st.get_solar_day()
    scd = sd.get_sixty_cycle_day()
    day_stem = natal_chart["日主"]

    year_sc = scd.get_year()
    month_sc = scd.get_month()
    day_sc = scd.get_sixty_cycle()

    # 按干支历年份（立春换年）匹配当前大运
    gz_year = scd.get_sixty_cycle_month().get_sixty_cycle_year().get_year()
    active_decade = None
    for df in natal_chart["大运列表"]:
        if df["起始年份"] <= gz_year <= df["结束年份"]:
            active_decade = df
            break

    transit_pillars = []
    if active_decade:
        decade_pillar = dict(active_decade["柱详情"])
        decade_pillar["柱名"] = "大运"
        transit_pillars.append(decade_pillar)

    transit_pillars.append(
        _describe_pillar("流年", year_sc.get_name(), day_stem, sound=year_sc.get_sound().get_name())
    )
    transit_pillars.append(
        _describe_pillar("流月", month_sc.get_name(), day_stem, sound=month_sc.get_sound().get_name())
    )
    transit_pillars.append(
        _describe_pillar("流日", day_sc.get_name(), day_stem, sound=day_sc.get_sound().get_name())
    )

    if has_time:
        hour_sc = st.get_sixty_cycle_hour().get_sixty_cycle()
        transit_pillars.append(
            _describe_pillar("流时", hour_sc.get_name(), day_stem, sound=hour_sc.get_sound().get_name())
        )

    term = sd.get_term()
    term_day = sd.get_term_day()

    return {
        "查询日期": dt.strftime("%Y-%m-%d %H:%M:%S") if has_time else dt.strftime("%Y-%m-%d"),
        "干支年份": gz_year,
        "农历": str(sd.get_lunar_day()),
        "当前节气": term.get_name(),
        "节气第几天": term_day.get_day_index() + 1,
        "当前大运": (
            f"{active_decade['干支']}（{active_decade['起始年份']}-{active_decade['结束年份']}）"
            if active_decade
            else "未起运或超出十步大运"
        ),
        "流年干支": year_sc.get_name(),
        "流月干支": month_sc.get_name(),
        "流日干支": day_sc.get_name(),
        "岁运柱列表": transit_pillars,
    }
