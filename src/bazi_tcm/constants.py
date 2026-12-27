"""八字、五行、中医藏象与流派核心常量表（简体中文）。"""

from __future__ import annotations

# 十天干
HEAVENLY_STEMS = ("甲", "乙", "丙", "丁", "戊", "己", "庚", "辛", "壬", "癸")

# 十二地支
EARTHLY_BRANCHES = ("子", "丑", "寅", "卯", "辰", "巳", "午", "未", "申", "酉", "戌", "亥")

# 五行
FIVE_ELEMENTS = ("木", "火", "土", "金", "水")

# 统一五行配色方案（Obsidian 画布、笔记样式、关系图谱与离线 SVG 曲线共用）
WUXING_COLORS: dict[str, str] = {
    "木": "#2EAD5B",  # 翠绿
    "火": "#E5484D",  # 朱红
    "土": "#B4693E",  # 棕色
    "金": "#E5B82E",  # 金黄
    "水": "#3B82F6",  # 湛蓝
}

# 聊天/纯文本环境五行圆点徽章
WUXING_BADGES: dict[str, str] = {
    "木": "🟢",
    "火": "🔴",
    "土": "🟤",
    "金": "🟡",
    "水": "🔵",
}

# 五行生克与通关
GENERATES: dict[str, str] = {"木": "火", "火": "土", "土": "金", "金": "水", "水": "木"}
GENERATED_BY: dict[str, str] = {v: k for k, v in GENERATES.items()}
CONTROLS: dict[str, str] = {"木": "土", "土": "水", "水": "火", "火": "金", "金": "木"}
CONTROLLED_BY: dict[str, str] = {v: k for k, v in CONTROLS.items()}

# 战克通关五行：(克者, 被克者) -> 通关五行
MEDIATOR: dict[tuple[str, str], str] = {
    ("金", "木"): "水",
    ("木", "土"): "火",
    ("土", "水"): "金",
    ("水", "火"): "木",
    ("火", "金"): "土",
}

# 天干属性：五行、阴阳、对应脏腑、气性
STEM_INFO: dict[str, dict[str, str]] = {
    "甲": {"element": "木", "yinyang": "阳", "organ": "胆", "zangfu": "胆与肝", "nature": "参天乔木、生发向上"},
    "乙": {"element": "木", "yinyang": "阴", "organ": "肝", "zangfu": "肝与筋脉", "nature": "花草藤萝、柔韧条达"},
    "丙": {"element": "火", "yinyang": "阳", "organ": "小肠", "zangfu": "小肠与心阳", "nature": "太阳烈火、照暖散寒"},
    "丁": {"element": "火", "yinyang": "阴", "organ": "心", "zangfu": "心与血脉", "nature": "灯烛炉火、温煦精微"},
    "戊": {"element": "土", "yinyang": "阳", "organ": "胃", "zangfu": "胃与肌表", "nature": "城墙高山、厚重止水"},
    "己": {"element": "土", "yinyang": "阴", "organ": "脾", "zangfu": "脾与运化", "nature": "田园湿土、濡养化育"},
    "庚": {"element": "金", "yinyang": "阳", "organ": "大肠", "zangfu": "大肠与肃降", "nature": "顽铁斧钺、刚健肃杀"},
    "辛": {"element": "金", "yinyang": "阴", "organ": "肺", "zangfu": "肺与皮毛", "nature": "珠玉精金、清润收敛"},
    "壬": {"element": "水", "yinyang": "阳", "organ": "膀胱", "zangfu": "膀胱与水府", "nature": "江河大海、奔腾润下"},
    "癸": {"element": "水", "yinyang": "阴", "organ": "肾", "zangfu": "肾与精髓", "nature": "雨露津液、滋润涵木"},
}

# 地支属性：五行、阴阳、藏干（本气/中气/余气及权重）、燥湿寒热倾向、墓库、季节、脏腑对应
BRANCH_INFO: dict[str, dict] = {
    "子": {
        "element": "水",
        "yinyang": "阳",
        "hidden_stems": [("癸", 1.0)],
        "temp": -2,
        "moisture": 2,
        "season": "冬",
        "tomb_of": None,
        "organ": "膀胱与肾水",
    },
    "丑": {
        "element": "土",
        "yinyang": "阴",
        "hidden_stems": [("己", 0.6), ("癸", 0.25), ("辛", 0.15)],
        "temp": -2,
        "moisture": 2,
        "season": "冬",
        "tomb_of": "金",
        "organ": "脾胃与寒湿之库",
    },
    "寅": {
        "element": "木",
        "yinyang": "阳",
        "hidden_stems": [("甲", 0.6), ("丙", 0.25), ("戊", 0.15)],
        "temp": 1,
        "moisture": 0,
        "season": "春",
        "tomb_of": None,
        "organ": "胆与少阳生发",
    },
    "卯": {
        "element": "木",
        "yinyang": "阴",
        "hidden_stems": [("乙", 1.0)],
        "temp": 0,
        "moisture": 1,
        "season": "春",
        "tomb_of": None,
        "organ": "肝与血脉",
    },
    "辰": {
        "element": "土",
        "yinyang": "阳",
        "hidden_stems": [("戊", 0.6), ("乙", 0.25), ("癸", 0.15)],
        "temp": 0,
        "moisture": 2,
        "season": "春",
        "tomb_of": "水",
        "organ": "胃与湿土水库",
    },
    "巳": {
        "element": "火",
        "yinyang": "阴",
        "hidden_stems": [("丙", 0.6), ("庚", 0.25), ("戊", 0.15)],
        "temp": 2,
        "moisture": -1,
        "season": "夏",
        "tomb_of": None,
        "organ": "心与三焦相火",
    },
    "午": {
        "element": "火",
        "yinyang": "阳",
        "hidden_stems": [("丁", 0.7), ("己", 0.3)],
        "temp": 2,
        "moisture": -2,
        "season": "夏",
        "tomb_of": None,
        "organ": "心与小肠君火",
    },
    "未": {
        "element": "土",
        "yinyang": "阴",
        "hidden_stems": [("己", 0.6), ("丁", 0.25), ("乙", 0.15)],
        "temp": 2,
        "moisture": -2,
        "season": "夏",
        "tomb_of": "木",
        "organ": "脾胃与燥土木库",
    },
    "申": {
        "element": "金",
        "yinyang": "阳",
        "hidden_stems": [("庚", 0.6), ("壬", 0.25), ("戊", 0.15)],
        "temp": -1,
        "moisture": 0,
        "season": "秋",
        "tomb_of": None,
        "organ": "大肠与肺经筋骨",
    },
    "酉": {
        "element": "金",
        "yinyang": "阴",
        "hidden_stems": [("辛", 1.0)],
        "temp": -1,
        "moisture": -1,
        "season": "秋",
        "tomb_of": None,
        "organ": "肺与呼吸收敛",
    },
    "戌": {
        "element": "土",
        "yinyang": "阳",
        "hidden_stems": [("戊", 0.6), ("辛", 0.25), ("丁", 0.15)],
        "temp": 1,
        "moisture": -2,
        "season": "秋",
        "tomb_of": "火",
        "organ": "胃与命门火库",
    },
    "亥": {
        "element": "水",
        "yinyang": "阴",
        "hidden_stems": [("壬", 0.7), ("甲", 0.3)],
        "temp": -2,
        "moisture": 2,
        "season": "冬",
        "tomb_of": None,
        "organ": "肾与水津源头",
    },
}

# 十二长生
TWELVE_STAGES = (
    "长生",
    "沐浴",
    "冠带",
    "临官",
    "帝旺",
    "衰",
    "病",
    "死",
    "墓",
    "绝",
    "胎",
    "养",
)

# 阳顺阴逆长生起支
CHANGSHENG_START: dict[str, tuple[str, int]] = {
    "甲": ("亥", 1),
    "丙": ("寅", 1),
    "戊": ("寅", 1),
    "庚": ("巳", 1),
    "壬": ("申", 1),
    "乙": ("午", -1),
    "丁": ("酉", -1),
    "己": ("酉", -1),
    "辛": ("子", -1),
    "癸": ("卯", -1),
}

# 天干五合与合化五行
STEM_COMBINATIONS: dict[frozenset[str], tuple[str, str]] = {
    frozenset(("甲", "己")): ("甲己合化土", "土"),
    frozenset(("乙", "庚")): ("乙庚合化金", "金"),
    frozenset(("丙", "辛")): ("丙辛合化水", "水"),
    frozenset(("丁", "壬")): ("丁壬合化木", "木"),
    frozenset(("戊", "癸")): ("戊癸合化火", "火"),
}

# 天干四冲
STEM_CLASHES: dict[frozenset[str], str] = {
    frozenset(("甲", "庚")): "甲庚冲",
    frozenset(("乙", "辛")): "乙辛冲",
    frozenset(("丙", "壬")): "丙壬冲",
    frozenset(("丁", "癸")): "丁癸冲",
}

# 地支六合与合化五行
BRANCH_SIX_COMBINATIONS: dict[frozenset[str], tuple[str, str]] = {
    frozenset(("子", "丑")): ("子丑合土", "土"),
    frozenset(("寅", "亥")): ("寅亥合木", "木"),
    frozenset(("卯", "戌")): ("卯戌合火", "火"),
    frozenset(("辰", "酉")): ("辰酉合金", "金"),
    frozenset(("巳", "申")): ("巳申合水", "水"),
    frozenset(("午", "未")): ("午未合土", "土"),
}

# 地支六冲
BRANCH_CLASHES: dict[frozenset[str], str] = {
    frozenset(("子", "午")): "子午冲",
    frozenset(("丑", "未")): "丑未冲",
    frozenset(("寅", "申")): "寅申冲",
    frozenset(("卯", "酉")): "卯酉冲",
    frozenset(("辰", "戌")): "辰戌冲",
    frozenset(("巳", "亥")): "巳亥冲",
}

# 地支六害（盲派称“穿”）
BRANCH_HARMS: dict[frozenset[str], str] = {
    frozenset(("子", "未")): "子未穿害",
    frozenset(("丑", "午")): "丑午穿害",
    frozenset(("寅", "巳")): "寅巳穿害",
    frozenset(("卯", "辰")): "卯辰穿害",
    frozenset(("申", "亥")): "申亥穿害",
    frozenset(("酉", "戌")): "酉戌穿害",
}

# 地支六破
BRANCH_DESTRUCTIONS: dict[frozenset[str], str] = {
    frozenset(("子", "酉")): "子酉破",
    frozenset(("丑", "辰")): "丑辰破",
    frozenset(("寅", "亥")): "寅亥破",
    frozenset(("卯", "午")): "卯午破",
    frozenset(("巳", "申")): "巳申破",
    frozenset(("未", "戌")): "未戌破",
}

# 地支三合局
BRANCH_THREE_COMBINATIONS: list[tuple[frozenset[str], str, str]] = [
    (frozenset(("申", "子", "辰")), "申子辰三合水局", "水"),
    (frozenset(("亥", "卯", "未")), "亥卯未三合木局", "木"),
    (frozenset(("寅", "午", "戌")), "寅午戌三合火局", "火"),
    (frozenset(("巳", "酉", "丑")), "巳酉丑三合金局", "金"),
]

# 地支三会方局
BRANCH_THREE_MEETINGS: list[tuple[frozenset[str], str, str]] = [
    (frozenset(("寅", "卯", "辰")), "寅卯辰三会木方", "木"),
    (frozenset(("巳", "午", "未")), "巳午未三会火方", "火"),
    (frozenset(("申", "酉", "戌")), "申酉戌三会金方", "金"),
    (frozenset(("亥", "子", "丑")), "亥子丑三会水方", "水"),
]

# 地支刑（三刑、二刑、自刑）
BRANCH_PUNISHMENTS_TRIPLE: list[tuple[frozenset[str], str]] = [
    (frozenset(("寅", "巳", "申")), "寅巳申无恩三刑"),
    (frozenset(("丑", "戌", "未")), "丑戌未恃势三刑"),
]

BRANCH_PUNISHMENTS_PAIR: dict[frozenset[str], str] = {
    frozenset(("子", "卯")): "子卯无礼之刑",
    frozenset(("寅", "巳")): "寅巳相刑",
    frozenset(("巳", "申")): "巳申相刑",
    frozenset(("丑", "戌")): "丑戌相刑",
    frozenset(("戌", "未")): "戌未相刑",
}

SELF_PUNISHMENT_BRANCHES = frozenset(("辰", "午", "酉", "亥"))

# 中医五行藏象全表
WUXING_TCM_TABLE: dict[str, dict[str, str]] = {
    "木": {
        "五脏": "肝",
        "六腑": "胆",
        "五体": "筋",
        "五官": "目",
        "五液": "泪",
        "五志": "怒",
        "五味": "酸",
        "五气": "风",
        "五季": "春",
        "气机": "升发条达、疏泄气血",
        "失衡常象": "肝气郁结、木郁乘土、筋脉拘急、目涩烦躁、睡眠易醒",
    },
    "火": {
        "五脏": "心",
        "六腑": "小肠",
        "五体": "脉",
        "五官": "舌",
        "五液": "汗",
        "五志": "喜",
        "五味": "苦",
        "五气": "暑火",
        "五季": "夏",
        "气机": "温煦炎上、主神明血脉",
        "失衡常象": "心火亢盛、心肾不交、烦热失眠、口舌生疮，或心阳不足畏寒神疲",
    },
    "土": {
        "五脏": "脾",
        "六腑": "胃",
        "五体": "肉",
        "五官": "口",
        "五液": "涎",
        "五志": "思",
        "五味": "甘",
        "五气": "湿",
        "五季": "长夏及四季末",
        "气机": "中焦升降枢纽、运化水谷水湿",
        "失衡常象": "脾虚湿困、纳差腹胀、倦怠乏力、痰湿内停、思虑过度",
    },
    "金": {
        "五脏": "肺",
        "六腑": "大肠",
        "五体": "皮毛",
        "五官": "鼻",
        "五液": "涕",
        "五志": "悲忧",
        "五味": "辛",
        "五气": "燥",
        "五季": "秋",
        "气机": "清肃宣降、通调水道",
        "失衡常象": "燥邪伤肺、咳喘鼻敏、皮肤干痒、大肠燥结、悲忧气短",
    },
    "水": {
        "五脏": "肾",
        "六腑": "膀胱",
        "五体": "骨",
        "五官": "耳及二阴",
        "五液": "唾",
        "五志": "恐",
        "五味": "咸",
        "五气": "寒",
        "五季": "冬",
        "气机": "封藏润下、主精髓命门真阳",
        "失衡常象": "肾精不足、水不涵木、腰膝酸软、耳鸣畏寒、水液代谢失调",
    },
}

# 四柱宫位与盲派宾主、身体部位象法
PILLAR_PALACES: dict[str, dict[str, str]] = {
    "年柱": {"宾主": "宾位", "宫位": "祖上、父母、早年、大环境", "身体": "头面、颈项"},
    "月柱": {"宾主": "宾位", "宫位": "提纲、父母兄弟、事业平台、青年", "身体": "胸肺、肩背、上焦"},
    "日柱": {"宾主": "主位", "宫位": "自身与配偶宫、中年根基", "身体": "脾胃、肝胆、中焦腹背"},
    "时柱": {"宾主": "主位", "宫位": "子女、晚年、事业归宿、成果", "身体": "肾腰、下焦、腿足"},
}


def get_ten_god(day_stem: str, target_stem: str) -> str:
    """计算目标天干相对于日主的十神。"""
    dm = STEM_INFO[day_stem]
    tg = STEM_INFO[target_stem]
    same_pol = dm["yinyang"] == tg["yinyang"]

    if dm["element"] == tg["element"]:
        return "比肩" if same_pol else "劫财"
    if GENERATES[dm["element"]] == tg["element"]:
        return "食神" if same_pol else "伤官"
    if CONTROLS[dm["element"]] == tg["element"]:
        return "偏财" if same_pol else "正财"
    if CONTROLLED_BY[dm["element"]] == tg["element"]:
        return "七杀" if same_pol else "正官"
    if GENERATED_BY[dm["element"]] == tg["element"]:
        return "偏印" if same_pol else "正印"
    raise ValueError(f"无法计算十神：{day_stem} -> {target_stem}")


def get_twelve_stage(stem: str, branch: str) -> str:
    """计算天干在某地支上的十二长生状态。"""
    start_branch, step = CHANGSHENG_START[stem]
    start_idx = EARTHLY_BRANCHES.index(start_branch)
    target_idx = EARTHLY_BRANCHES.index(branch)
    offset = ((target_idx - start_idx) * step) % 12
    return TWELVE_STAGES[offset]
