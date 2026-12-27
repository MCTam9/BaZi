"""所在地管理：为带时刻的查询提供经度与时区（离线城市表 + 已保存地点，不联网、不定位）。"""

from __future__ import annotations

import os
import sqlite3
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

# 城市 → (经度（东正西负）, IANA 时区, 别名)
_CITIES: dict[str, tuple[float, str, tuple[str, ...]]] = {
    "伦敦": (-0.1276, "Europe/London", ("london",)),
    "曼彻斯特": (-2.2426, "Europe/London", ("manchester",)),
    "伯明翰": (-1.8904, "Europe/London", ("birmingham",)),
    "爱丁堡": (-3.1883, "Europe/London", ("edinburgh",)),
    "都柏林": (-6.2603, "Europe/Dublin", ("dublin",)),
    "巴黎": (2.3522, "Europe/Paris", ("paris",)),
    "柏林": (13.4050, "Europe/Berlin", ("berlin",)),
    "阿姆斯特丹": (4.9041, "Europe/Amsterdam", ("amsterdam",)),
    "马德里": (-3.7038, "Europe/Madrid", ("madrid",)),
    "里斯本": (-9.1393, "Europe/Lisbon", ("lisbon",)),
    "罗马": (12.4964, "Europe/Rome", ("rome",)),
    "苏黎世": (8.5417, "Europe/Zurich", ("zurich",)),
    "迪拜": (55.2708, "Asia/Dubai", ("dubai",)),
    "新加坡": (103.8198, "Asia/Singapore", ("singapore",)),
    "吉隆坡": (101.6869, "Asia/Kuala_Lumpur", ("kuala lumpur",)),
    "曼谷": (100.5018, "Asia/Bangkok", ("bangkok",)),
    "东京": (139.6917, "Asia/Tokyo", ("tokyo",)),
    "大阪": (135.5023, "Asia/Tokyo", ("osaka",)),
    "首尔": (126.9780, "Asia/Seoul", ("seoul",)),
    "香港": (114.1694, "Asia/Hong_Kong", ("hong kong",)),
    "台北": (121.5654, "Asia/Taipei", ("taipei",)),
    "北京": (116.4074, "Asia/Shanghai", ("beijing",)),
    "上海": (121.4737, "Asia/Shanghai", ("shanghai",)),
    "广州": (113.2644, "Asia/Shanghai", ("guangzhou",)),
    "深圳": (114.0579, "Asia/Shanghai", ("shenzhen",)),
    "成都": (104.0665, "Asia/Shanghai", ("chengdu",)),
    "杭州": (120.1551, "Asia/Shanghai", ("hangzhou",)),
    "西安": (108.9398, "Asia/Shanghai", ("xi'an", "xian")),
    "武汉": (114.3054, "Asia/Shanghai", ("wuhan",)),
    "纽约": (-74.0060, "America/New_York", ("new york",)),
    "波士顿": (-71.0589, "America/New_York", ("boston",)),
    "多伦多": (-79.3832, "America/Toronto", ("toronto",)),
    "芝加哥": (-87.6298, "America/Chicago", ("chicago",)),
    "旧金山": (-122.4194, "America/Los_Angeles", ("san francisco",)),
    "洛杉矶": (-118.2437, "America/Los_Angeles", ("los angeles",)),
    "温哥华": (-123.1207, "America/Vancouver", ("vancouver",)),
    "悉尼": (151.2093, "Australia/Sydney", ("sydney",)),
    "墨尔本": (144.9631, "Australia/Melbourne", ("melbourne",)),
}


def _canonical_name(name: str) -> str:
    key = " ".join(name.split()).casefold()
    if key.endswith("市"):
        key = key[:-1]
    for city, (_, _, aliases) in _CITIES.items():
        if key == city or key in aliases:
            return city
    return " ".join(name.split())


def system_timezone() -> str:
    """读取本机系统时区名（仅读本地设置）；无法识别时返回空串。"""
    env = os.environ.get("TZ", "").lstrip(":")
    if "/" in env and not env.startswith("/"):
        return env
    try:
        target = os.path.realpath("/etc/localtime")
    except OSError:
        return ""
    for marker in ("/zoneinfo.default/", "/zoneinfo/"):
        if marker in target:
            return target.split(marker, 1)[1]
    return ""


def _find(conn: sqlite3.Connection, name: str) -> dict[str, Any] | None:
    city = _canonical_name(name)
    row = conn.execute("SELECT * FROM locations WHERE name = ? COLLATE NOCASE", (city,)).fetchone()
    if row:
        return dict(row)
    if city in _CITIES:
        lon, tz, _ = _CITIES[city]
        return {"name": city, "longitude": lon, "timezone_name": tz}
    return None


def save_current_location(
    conn: sqlite3.Connection, name: str, longitude: float | None = None, timezone_name: str = ""
) -> dict[str, Any]:
    """保存并启用当前所在地；城市表以外的地点须同时提供经度与 IANA 时区。"""
    if not name.strip():
        raise ValueError("请提供城市名称。")
    known = _find(conn, name)
    city = known["name"] if known else _canonical_name(name)
    lon = longitude if longitude is not None else (known or {}).get("longitude")
    tz = timezone_name.strip() or (known or {}).get("timezone_name", "")
    if lon is None or not tz:
        raise ValueError(f"城市表中没有“{city}”，请同时提供 longitude（东经为正）与 timezone_name（如 Europe/London）。")
    if not -180 <= lon <= 180:
        raise ValueError("经度须在 -180 至 180 之间（东经为正，西经为负）。")
    try:
        ZoneInfo(tz)
    except Exception as exc:
        raise ValueError(f"无法识别时区“{tz}”，请使用 IANA 名称（如 Europe/London）。") from exc

    with conn:
        conn.execute("UPDATE locations SET is_current = 0")
        conn.execute(
            """
            INSERT INTO locations (name, longitude, timezone_name, system_timezone, is_current, updated_at)
            VALUES (?, ?, ?, ?, 1, ?)
            ON CONFLICT(name) DO UPDATE SET
                longitude = excluded.longitude, timezone_name = excluded.timezone_name,
                system_timezone = excluded.system_timezone, is_current = 1, updated_at = excluded.updated_at
            """,
            (city, float(lon), tz, system_timezone(), datetime.now().isoformat(timespec="seconds")),
        )
    return {"name": city, "longitude": float(lon), "timezone_name": tz}


def resolve_location(conn: sqlite3.Connection, name: str = "") -> tuple[dict[str, Any] | None, str]:
    """
    返回（地点, 需向用户确认的提示）。name 仅用于本次查询，不改动已保存的所在地。
    本机时区与所在地时区不符，且与保存时的本机时区也不同，才提示确认，避免反复询问。
    """
    if name.strip():
        found = _find(conn, name)
        if not found:
            raise ValueError(f"未找到地点“{name.strip()}”，请先调用 set_current_location 并提供经度与时区。")
        return found, ""
    row = conn.execute("SELECT * FROM locations WHERE is_current = 1").fetchone()
    if not row:
        return None, "尚未保存所在地，本次时刻按东八区读取。请询问用户当前城市，并调用 set_current_location 后重新查询。"
    loc = dict(row)
    now_tz = system_timezone()
    if now_tz and now_tz not in (loc["timezone_name"], loc["system_timezone"]):
        return loc, (
            f"本机时区为 {now_tz}，与已保存所在地“{loc['name']}”不符。"
            "请询问用户当前城市，并调用 set_current_location 后重新查询。"
        )
    return loc, ""
