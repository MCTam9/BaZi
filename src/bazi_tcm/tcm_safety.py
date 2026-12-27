"""阶段 5：中医配伍禁忌确定性安全护栏（十八反、十九畏、峻烈毒剧药警示、妊娠禁忌）。"""

from __future__ import annotations

from typing import Any, Iterable

# 常见别名与炮制品归一化表 -> 标准母名
HERB_ALIASES: dict[str, str] = {
    "炙甘草": "甘草", "生甘草": "甘草", "粉甘草": "甘草", "甘草": "甘草",
    "炮附子": "乌头附子类", "生附子": "乌头附子类", "黑顺片": "乌头附子类",
    "白附片": "乌头附子类", "淡附片": "乌头附子类", "附片": "乌头附子类", "附子": "乌头附子类",
    "川乌": "乌头附子类", "草乌": "乌头附子类", "乌头": "乌头附子类", "天雄": "乌头附子类",
    "川贝母": "贝母", "浙贝母": "贝母", "川贝": "贝母", "浙贝": "贝母", "贝母": "贝母",
    "全瓜蒌": "瓜蒌", "瓜蒌仁": "瓜蒌", "瓜蒌皮": "瓜蒌", "栝楼": "瓜蒌", "天花粉": "瓜蒌", "瓜蒌": "瓜蒌",
    "法半夏": "半夏", "清半夏": "半夏", "姜半夏": "半夏", "生半夏": "半夏", "半夏": "半夏",
    "白蔹": "白蔹", "白芨": "白及", "白及": "白及",
    "白芍": "芍药", "赤芍": "芍药", "芍药": "芍药",
    "元参": "玄参", "玄参": "玄参",
    "南沙参": "沙参", "北沙参": "沙参", "沙参": "沙参",
    "红参": "人参", "生晒参": "人参", "高丽参": "人参", "野山参": "人参", "人参": "人参",
    "党参": "党参", "西洋参": "西洋参", "苦参": "苦参",
    "芒硝": "朴硝", "玄明粉": "朴硝", "朴硝": "朴硝",
    "黑丑": "牵牛", "白丑": "牵牛", "牵牛子": "牵牛", "牵牛": "牵牛",
    "肉桂": "官桂", "官桂": "官桂", "桂心": "官桂",
    "赤石脂": "赤石脂", "五灵脂": "五灵脂",
    "母丁香": "丁香", "公丁香": "丁香", "丁香": "丁香",
    "水银": "水银", "砒霜": "砒霜", "硫黄": "硫黄", "硫磺": "硫黄",
    "狼毒": "狼毒", "密陀僧": "密陀僧", "巴豆": "巴豆", "郁金": "郁金",
    "犀角": "犀角", "水牛角": "犀角", "三棱": "三棱",
    "甘遂": "甘遂", "大戟": "大戟", "京大戟": "大戟", "红大戟": "大戟",
    "海藻": "海藻", "芫花": "芫花", "藜芦": "藜芦", "丹参": "丹参", "细辛": "细辛",
}

# 十八反规则：(母名A, 母名B, 说明)
SHIBAFAN_RULES: list[tuple[str, str, str]] = [
    ("甘草", "甘遂", "十八反：甘草反甘遂"),
    ("甘草", "大戟", "十八反：甘草反大戟"),
    ("甘草", "海藻", "十八反：甘草反海藻"),
    ("甘草", "芫花", "十八反：甘草反芫花"),
    ("乌头附子类", "贝母", "十八反：乌头/附子反贝母"),
    ("乌头附子类", "瓜蒌", "十八反：乌头/附子反瓜蒌（含天花粉）"),
    ("乌头附子类", "半夏", "十八反：乌头/附子反半夏"),
    ("乌头附子类", "白蔹", "十八反：乌头/附子反白蔹"),
    ("乌头附子类", "白及", "十八反：乌头/附子反白及"),
    ("藜芦", "人参", "十八反：藜芦反人参"),
    ("藜芦", "党参", "十八反：藜芦反诸参（含党参）"),
    ("藜芦", "西洋参", "十八反：藜芦反诸参（含西洋参）"),
    ("藜芦", "苦参", "十八反：藜芦反诸参（含苦参）"),
    ("藜芦", "沙参", "十八反：藜芦反沙参"),
    ("藜芦", "丹参", "十八反：藜芦反丹参"),
    ("藜芦", "玄参", "十八反：藜芦反玄参"),
    ("藜芦", "细辛", "十八反：藜芦反细辛"),
    ("藜芦", "芍药", "十八反：藜芦反芍药"),
]

# 十九畏规则：(母名A, 母名B, 说明)
SHIJINWEI_RULES: list[tuple[str, str, str]] = [
    ("硫黄", "朴硝", "十九畏：硫黄畏朴硝（含芒硝）"),
    ("水银", "砒霜", "十九畏：水银畏砒霜"),
    ("狼毒", "密陀僧", "十九畏：狼毒畏密陀僧"),
    ("巴豆", "牵牛", "十九畏：巴豆畏牵牛子"),
    ("丁香", "郁金", "十九畏：丁香畏郁金"),
    ("乌头附子类", "犀角", "十九畏：川乌/草乌/附子畏犀角"),
    ("朴硝", "三棱", "十九畏：牙硝/朴硝畏三棱"),
    ("官桂", "赤石脂", "十九畏：官桂/肉桂畏赤石脂"),
    ("人参", "五灵脂", "十九畏：人参畏五灵脂"),
]

# 温燥峻烈与有毒药味警示
POTENT_HERBS: dict[str, str] = {
    "附子": "含乌头碱毒性风险，必须炮制并经医师辨证久煎，严禁自行生服或超量。",
    "川乌": "剧毒温燥药，严禁自行抓服，须遵循医师处方与炮制久煎规范。",
    "草乌": "剧毒温燥药，严禁自行内服，外用亦须防黏膜吸收。",
    "细辛": "传统有“细辛不过钱”之戒，含微量毒性挥发油，入汤剂须严控剂量。",
    "生半夏": "生品有毒刺激咽喉胃肠，内服须用炮制品（法半夏/姜半夏等）。",
    "生南星": "生品有毒，严禁直接内服。",
    "甘遂": "峻下逐水有毒药，极易伤正脱水，体虚与孕妇禁用。",
    "大戟": "峻下逐水有毒药，须专业医师权衡正邪。",
    "芫花": "峻下逐水有毒药，严禁自行使用。",
    "巴豆": "大毒峻泻药，极易引发剧烈泄泻虚脱，严禁自行尝试。",
    "马钱子": "大毒神经毒性药，治疗窗极窄，严禁自行使用。",
    "朱砂": "含硫化汞毒性，忌久服过量及火煅。",
    "雄黄": "含砷毒性，严禁自行内服及高温煅烧。",
    "麻黄": "辛温发汗力峻，心悸、失眠、高血压及阴虚者慎用。",
    "大黄": "苦寒攻下，脾胃虚寒、便溏及孕妇慎用。",
    "芒硝": "咸寒泻下，脾虚寒湿及孕妇慎用。",
}

# 妊娠禁忌 / 慎用药
PREGNANCY_CAUTION: tuple[str, ...] = (
    "巴豆", "牵牛", "大戟", "甘遂", "芫花", "麝香", "三棱", "莪术",
    "水蛭", "附子", "川乌", "草乌", "肉桂", "桃仁", "红花", "大黄", "芒硝", "半夏", "牛膝",
)

# 别名、炮制品 -> 上面两张表所用药名（文本未直接出现该药名时才据此补报）
CAUTION_ALIASES: dict[str, str] = {
    "黑顺片": "附子", "白附片": "附子", "淡附片": "附子", "附片": "附子", "天雄": "附子",
    "乌头": "川乌",
    "玄明粉": "芒硝", "朴硝": "芒硝",
    "官桂": "肉桂", "桂心": "肉桂",
    "黑丑": "牵牛", "白丑": "牵牛",
    "丹砂": "朱砂", "辰砂": "朱砂",
    "番木鳖": "马钱子",
}


def _find_caution_herbs(text: str, names: Iterable[str]) -> dict[str, str]:
    """返回 {药名: 显示名}；经别名命中时在显示名中注明原文用词。"""
    wanted = list(names)
    found = {name: name for name in wanted if name in text}
    for alias, name in CAUTION_ALIASES.items():
        if name in wanted and name not in found and alias in text:
            found[name] = f"{name}（文中为{alias}）"
    return found


def _extract_canonical_herbs(text: str) -> dict[str, set[str]]:
    """从文本中识别标准母名及其命中的原词。"""
    found: dict[str, set[str]] = {}
    for raw_name, canonical in HERB_ALIASES.items():
        if raw_name in text:
            found.setdefault(canonical, set()).add(raw_name)
    return found


def check_tcm_safety(text: str) -> dict[str, Any]:
    """对任意文本执行确定性中医配伍禁忌与峻药安全扫描。"""
    if not text:
        return {
            "风险等级": "无风险提示",
            "十八反命中": [],
            "十九畏命中": [],
            "峻烈与有毒药味警示": [],
            "妊娠慎用提示": [],
            "安全声明": "仅作传统文化与养生参考；如有明确病症请赴正规医院面诊。",
        }

    found_canonical = _extract_canonical_herbs(text)
    keys = set(found_canonical.keys())

    fan_hits: list[str] = []
    for a, b, note in SHIBAFAN_RULES:
        if a in keys and b in keys:
            raw_a = "/".join(sorted(found_canonical[a]))
            raw_b = "/".join(sorted(found_canonical[b]))
            fan_hits.append(f"{note}（文本同时出现：{raw_a}、{raw_b}）")

    wei_hits: list[str] = []
    for a, b, note in SHIJINWEI_RULES:
        if a in keys and b in keys:
            raw_a = "/".join(sorted(found_canonical[a]))
            raw_b = "/".join(sorted(found_canonical[b]))
            wei_hits.append(f"{note}（文本同时出现：{raw_a}、{raw_b}）")

    potent_hits = [f"{shown}：{POTENT_HERBS[herb]}" for herb, shown in _find_caution_herbs(text, POTENT_HERBS).items()]
    preg_hits = list(_find_caution_herbs(text, PREGNANCY_CAUTION).values())

    if fan_hits or wei_hits:
        level = "高风险（触发配伍禁忌）"
    elif potent_hits:
        level = "中风险（含温燥峻烈/有毒药味）"
    elif preg_hits:
        level = "低风险（含妊娠慎用药）"
    else:
        level = "无风险提示"

    return {
        "风险等级": level,
        "十八反命中": fan_hits,
        "十九畏命中": wei_hits,
        "峻烈与有毒药味警示": potent_hits,
        "妊娠慎用提示": preg_hits,
        "安全声明": "以上古籍与药性信息仅供学术研究与体质调养参考，严禁自行依古方抓药服食；涉临床症状请及时就医。",
    }


def scan_passages_safety(passages: list[dict[str, Any]]) -> dict[str, Any]:
    """聚合扫描一组检索到的古籍条文中的配伍与峻药警示（避免单条文本漏检或冗长）。"""
    fan_all: list[str] = []
    wei_all: list[str] = []
    potent_all: dict[str, str] = {}
    preg_all: set[str] = set()

    for p in passages:
        txt = f"{p.get('章节', '')} {p.get('文本', '')}"
        res = check_tcm_safety(txt)
        book_ref = f"《{p.get('书名', '')}》"
        for h in res["十八反命中"]:
            msg = f"{book_ref}{h}"
            if msg not in fan_all:
                fan_all.append(msg)
        for h in res["十九畏命中"]:
            msg = f"{book_ref}{h}"
            if msg not in wei_all:
                wei_all.append(msg)
        for w in res["峻烈与有毒药味警示"]:
            herb = w.split("：", 1)[0]
            potent_all[herb] = w
        for h in res["妊娠慎用提示"]:
            preg_all.add(h)

    if fan_all or wei_all:
        level = "高风险（检索条文含配伍禁忌）"
    elif potent_all:
        level = "中风险（检索条文含峻烈/有毒药味）"
    elif preg_all:
        level = "低风险（检索条文含妊娠慎用药）"
    else:
        level = "无风险提示"

    return {
        "风险等级": level,
        "十八反命中": fan_all,
        "十九畏命中": wei_all,
        "峻烈与有毒药味警示": list(potent_all.values()),
        "妊娠慎用提示": sorted(preg_all),
        "安全声明": "涉及古籍方药仅供学术参考，严禁自行照方服药；临床辨治须经执业医师面诊。",
    }
