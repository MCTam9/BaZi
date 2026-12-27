"""五行 × 八字 × 中医深层关联知识图谱（多跳 GraphRAG 扩展 + 核心经典种子条文）。"""

from __future__ import annotations

import json
import sqlite3
from collections import deque
from typing import Any

from .db import insert_passage, to_simplified, upsert_book

# ---------------------------------------------------------------------------
# 知识图谱节点：(id, name, category, school, summary, search_keywords)
# ---------------------------------------------------------------------------
SEED_NODES: list[tuple[str, str, str, str, str, list[str]]] = [
    # 五行本体
    ("el_wood", "木", "五行", "通用", "主升发条达、疏泄生机；对应春、风、肝胆、筋目与怒志。", ["木", "甲木", "乙木", "肝", "疏泄"]),
    ("el_fire", "火", "五行", "通用", "主温煦炎上、神明血脉；对应夏、暑热、心小肠、脉舌与喜志。", ["火", "丙火", "丁火", "心", "温阳"]),
    ("el_earth", "土", "五行", "通用", "主中焦运化、承载升降；对应长夏、湿、脾胃、肌肉与思志。", ["土", "戊土", "己土", "脾胃", "运化"]),
    ("el_metal", "金", "五行", "通用", "主清肃收敛、宣降通道；对应秋、燥、肺大肠、皮毛与悲忧。", ["金", "庚金", "辛金", "肺", "肃降"]),
    ("el_water", "水", "五行", "通用", "主封藏润下、精髓命门；对应冬、寒、肾膀胱、骨耳与恐志。", ["水", "壬水", "癸水", "肾", "封藏"]),

    # 五脏六腑与六经
    ("org_liver", "肝胆与厥阴少阳", "脏腑", "内经运气", "肝主疏泄藏血，胆主决断少阳枢机；喜条达而恶抑郁。", ["肝", "胆", "厥阴", "少阳", "疏泄"]),
    ("org_heart", "心小肠与少阴君火", "脏腑", "内经运气", "心主血脉藏神，为君主之官；下交肾水则水火既济。", ["心", "少阴", "君火", "心肾", "神明"]),
    ("org_spleen", "脾胃与太阴阳明", "脏腑", "补土派", "脾主升清运化，胃主降浊纳谷；后天之本、气机升降中轴。", ["脾", "胃", "太阴", "阳明", "中气"]),
    ("org_lung", "肺大肠与阳明燥金", "脏腑", "内经运气", "肺朝百脉主治节宣降，大肠传导糟粕；娇脏恶燥寒。", ["肺", "大肠", "阳明", "燥金", "宣降"]),
    ("org_kidney", "肾膀胱与太阳少阴", "脏腑", "扶阳派", "肾藏精主水，内寓命门真阳真阴；先天之本。", ["肾", "膀胱", "太阳", "命门", "真阳"]),

    # 核心多阶病机与命理机制
    ("mech_wood_over_earth", "木郁乘土", "病机", "经方派", "肝木郁滞或过亢横逆克犯脾胃，见腹胀纳差、倦怠泄泻、思虑烦郁。", ["木郁", "肝郁", "克脾", "见肝之病", "木乘土"]),
    ("mech_metal_over_wood", "金克木郁", "命理机制", "调候派", "旺金肃杀过重压制弱木，木气不得升发，既损肝胆筋脉又易转而横逆犯土。", ["金克木", "甲木", "乙木", "庚金", "肝郁"]),
    ("mech_water_no_wood", "水不涵木", "病机", "内经运气", "肾水亏虚或被燥土截流，失于滋养肝木，致肝阳偏亢、目干筋急、烦躁失眠。", ["水不涵木", "肾阴", "肝木", "滋水", "癸水"]),
    ("mech_wood_insult_metal", "木坚金缺", "命理机制", "旺衰派", "木势过旺反侮弱金，对应肝火犯肺、胸胁胀满、呛咳鼻干、决策刚愎。", ["木坚金缺", "肝火犯肺", "反侮", "木旺金缺", "佐金平木", "木火刑金", "肺金"]),
    ("mech_fire_dry_earth", "火炎土燥", "调候", "调候派", "夏月或未戌火土过旺缺水润泽，生机焦枯，易现阴津耗伤、胃燥便秘、烦躁。", ["火炎土燥", "调候", "润泽", "燥土", "壬水", "癸水", "甘寒", "增液", "养阴"]),
    ("mech_dry_earth_metal", "燥土脆金", "命理机制", "调候派", "未戌燥土非但不能生金，反炙烤脆损肺金，对应肺胃津亏、皮燥咽干。", ["燥土", "脆金", "未戌", "辛金", "润燥", "胃燥", "津枯", "肺燥"]),
    ("mech_fire_dry_water", "火炎水涸", "病机", "内经运气", "火势极盛熬干弱水，致心肾不交、虚火上炎、失眠耳鸣、腰酸津枯。", ["心肾不交", "水火", "真阴", "亢害", "火旺水干", "滋阴", "清心", "水火不济"]),
    ("mech_cold_damp_spleen", "寒湿困脾", "病机", "扶阳派", "水旺寒重叠加辰丑湿土，困阻中焦脾阳，见畏寒浮肿、嗜睡乏力、痰湿运化迟滞。", ["寒湿", "脾阳", "湿土", "太阴", "温阳"]),
    ("mech_metal_cold_water", "金寒水冷", "调候", "调候派", "冬令金水过盛失丙丁暖局，气机凝滞生机不发，身心易陷冷郁、阳气沉潜。", ["金寒水冷", "丙火", "暖局", "寒凝", "太阳寒水", "温中", "散寒", "回阳", "温肾"]),
    ("mech_yang_def_cold", "阳虚寒凝", "病机", "扶阳派", "命门火弱、阳气失于温煦推动，气血凝涩，须防真寒假热与脾肾阳微。", ["阳虚", "寒凝", "扶阳", "真阳", "少阴"]),
    ("mech_earth_block_water", "土壅塞水", "命理机制", "旺衰派", "厚土重重阻塞水流，气机停滞，对应水湿停聚、膀胱肾府气化不利、思虑淤堵。", ["土多水滞", "土克水", "疏土", "水道", "制水", "水泛", "实脾"]),
    ("mech_earth_break_wood", "土重木折", "命理机制", "旺衰派", "财星土势过重反折弱木，力不胜任，对应湿浊困阻肝胆、劳碌耗神。", ["土重木折", "财多身弱", "脾湿困肝", "脾湿", "湿困", "土壅"]),
    ("mech_earth_weak_metal", "土虚金泄", "病机", "补土派", "脾土虚弱又被金气过度盗泄，子盗母气，见气短自汗、易感外邪、消化弱。", ["培土生金", "脾虚", "肺气虚", "母子相及", "子盗母气", "母病及子"]),
    ("mech_dryness_lung", "燥邪伤津", "病机", "内经运气", "秋燥或阳明燥金过盛耗伤津液，肺失濡润，易致干咳、皮痒、大肠秘结。", ["燥金", "阳明", "伤津", "润燥", "肺燥"]),
    ("mech_wood_fire_burn", "木火焚燥", "命理机制", "调候派", "木生旺火而火势泄木太过，木枯火烈，对应肝火上炎、神志躁动、耗伤阴血。", ["木火", "伤官", "泄秀", "肝火", "阴血"]),
    ("mech_water_freeze_fire", "水寒克火", "命理机制", "扶阳派", "旺水直克弱火，君火失明，对应心阳被遏、胸闷畏寒、志气受压。", ["水克火", "心阳", "七杀", "丙火", "君火"]),
    ("mech_fire_melt_metal", "火炎熔金", "命理机制", "旺衰派", "烈火克伐弱金而缺湿土化泄，对应火刑肺金、咽痛咳喘、皮肤炎症。", ["火克金", "木火刑金", "湿土", "辛金", "肺热"]),
    ("mech_water_flood_earth", "水泛土崩", "命理机制", "补土派", "水势漫溢冲溃弱土，堤防失守，对应水湿泛滥、脾胃崩损、泄泻浮肿。", ["水多土流", "反侮", "戊土", "健脾利湿", "制水", "水泛", "实脾"]),
    ("mech_metal_choke_fire", "金多火熄", "命理机制", "旺衰派", "顽金过重反晦弱火，对应寒燥抑阳、胸膈郁塞、精力难振。", ["金多火熄", "反侮", "丁火", "丙火", "通阳", "胸痹", "寒饮"]),
    ("mech_fire_scorch_earth", "火燥土焦", "病机", "调候派", "旺火生土反成焦土，失于稼穑生发，须水润木疏方复中焦之用。", ["火炎土燥", "胃阴", "焦土", "润下"]),

    # 治法、调候与通关枢纽
    ("rem_soothe_liver_spleen", "疏肝健脾（木郁达之）", "治法", "经方派", "见肝之病知肝传脾，当先实脾并条达木气，如柴胡、芍药、白术系思路。", ["木郁达之", "见肝之病", "先实脾", "柴胡", "疏肝"]),
    ("rem_nourish_water_wood", "滋水涵木（水通关化金）", "治法", "内经运气", "以水为枢，既泄旺金之肃杀又润肝木之枯燥，命理称化杀为印。", ["滋水涵木", "通关", "化杀为印", "水生木", "肾水"]),
    ("rem_warm_yang_damp", "温阳暖局（火调候扶阳）", "治法", "扶阳派", "寒湿凝滞之局首重丙丁暖局与脾肾温阳，阳复则阴霾自散、水湿自化。", ["调候", "暖局", "丙火", "温阳", "附子", "干姜", "温中", "散寒", "回阳", "温肾"]),
    ("rem_moisten_cool", "润燥生津（水调候制燥）", "治法", "调候派", "炎燥焦枯之局首重壬癸润泽与养阴生津，使燥土复湿、火不伤金。", ["壬水", "癸水", "润燥", "生津", "调候", "甘寒", "增液", "养阴"]),
    ("rem_earth_gen_metal", "培土生金（湿土化火）", "治法", "补土派", "火旺克金或脾肺俱虚时，借辰丑湿土/健脾益气通关，既泄火势又生肺金。", ["培土生金", "脾胃", "中气", "湿土", "通关"]),
    ("rem_heart_kidney", "交通心肾（水火既济）", "治法", "内经运气", "心火下降温肾水，肾水上承济心火，化解坎离不交与失眠虚火。", ["心肾", "水火既济", "少阴", "坎离"]),
]

# ---------------------------------------------------------------------------
# 知识图谱关系：(source_id, target_id, relation, weight, note)
# ---------------------------------------------------------------------------
SEED_EDGES: list[tuple[str, str, str, float, str]] = [
    # 五行基本生克
    ("el_wood", "el_fire", "生", 1.0, "木生火：肝木条达助心火温明"),
    ("el_fire", "el_earth", "生", 1.0, "火生土：心肾命门阳气温煦脾胃运化"),
    ("el_earth", "el_metal", "生", 1.0, "土生金：脾胃化生气血津液上输肺金"),
    ("el_metal", "el_water", "生", 1.0, "金生水：肺气肃降通调水道下归肾府"),
    ("el_water", "el_wood", "生", 1.0, "水生木：肾精水液濡养肝血筋脉"),

    ("el_wood", "el_earth", "克", 1.0, "木克土：正常疏泄助脾运，过亢则成木郁乘土"),
    ("el_earth", "el_water", "克", 1.0, "土克水：正常堤防制水，过重则土壅塞水"),
    ("el_water", "el_fire", "克", 1.0, "水克火：正常济火防亢，过寒则水寒克火"),
    ("el_fire", "el_metal", "克", 1.0, "火克金：正常锻炼成器，过烈则火炎熔金"),
    ("el_metal", "el_wood", "克", 1.0, "金克木：正常修剪制约，过重则金克木郁"),

    # 五行对应脏腑
    ("el_wood", "org_liver", "对应脏腑", 1.0, "木应肝胆、厥阴少阳"),
    ("el_fire", "org_heart", "对应脏腑", 1.0, "火应心小肠、少阴君火"),
    ("el_earth", "org_spleen", "对应脏腑", 1.0, "土应脾胃、太阴湿土"),
    ("el_metal", "org_lung", "对应脏腑", 1.0, "金应肺大肠、阳明燥金"),
    ("el_water", "org_kidney", "对应脏腑", 1.0, "水应肾膀胱、太阳寒水"),

    # 深层多阶传导链（关键：让检索跨过表面相关，直达二三阶连锁！）
    ("mech_metal_over_wood", "org_liver", "对应脏腑", 1.0, "金气过肃直压肝胆生发"),
    ("mech_metal_over_wood", "mech_wood_over_earth", "传变", 0.95, "金压木郁，木气无路升发则横逆乘犯脾土"),
    ("mech_metal_over_wood", "mech_water_no_wood", "母子相及", 0.9, "木受金克而缺水护持，每伴肾水不足无法通关"),
    ("mech_metal_over_wood", "rem_nourish_water_wood", "通关", 1.0, "水泄金生木，化官杀为印绶"),

    ("mech_wood_over_earth", "org_liver", "对应脏腑", 1.0, "源在肝气郁滞"),
    ("mech_wood_over_earth", "org_spleen", "乘", 1.0, "肝木乘脾，中焦运化失司"),
    ("mech_wood_over_earth", "mech_earth_weak_metal", "传变", 0.85, "脾土长期受克则不能生肺金，气虚易感"),
    ("mech_wood_over_earth", "rem_soothe_liver_spleen", "治法", 1.0, "见肝之病知肝传脾，当先实脾兼疏肝"),

    ("mech_water_no_wood", "org_kidney", "母子相及", 1.0, "母病及子：肾水亏虚失养肝木"),
    ("mech_water_no_wood", "org_liver", "对应脏腑", 1.0, "肝阴肝血不足，虚风内动"),
    ("mech_water_no_wood", "mech_wood_fire_burn", "传变", 0.9, "水不涵木易化燥火上炎"),
    ("mech_water_no_wood", "rem_nourish_water_wood", "治法", 1.0, "滋水涵木，养阴柔肝"),

    ("mech_wood_insult_metal", "org_liver", "对应脏腑", 1.0, "肝火肝气偏亢"),
    ("mech_wood_insult_metal", "org_lung", "侮", 1.0, "木火刑金、肝火犯肺"),
    ("mech_wood_insult_metal", "mech_dryness_lung", "传变", 0.85, "木火灼伤肺津致干咳咽燥"),
    ("mech_wood_insult_metal", "rem_moisten_cool", "调候需", 0.9, "清润滋津，佐金平木"),

    ("mech_fire_dry_earth", "mech_dry_earth_metal", "传变", 0.95, "火炎土燥则土不能生金反脆金"),
    ("mech_fire_dry_earth", "mech_fire_dry_water", "传变", 0.95, "燥土克水叠加旺火熬水，致真阴枯涸"),
    ("mech_fire_dry_earth", "org_spleen", "对应脏腑", 0.9, "胃燥津亏、消谷善饥或大便干结"),
    ("mech_fire_dry_earth", "rem_moisten_cool", "调候需", 1.0, "急需壬癸水润泽调候"),

    ("mech_dry_earth_metal", "org_lung", "对应脏腑", 1.0, "燥土炙烤肺金"),
    ("mech_dry_earth_metal", "mech_dryness_lung", "传变", 0.95, "肺胃津亏、皮毛干涩"),
    ("mech_dry_earth_metal", "rem_moisten_cool", "通关", 1.0, "得水润土则土能生金"),

    ("mech_fire_dry_water", "org_heart", "对应脏腑", 1.0, "心火独亢于上"),
    ("mech_fire_dry_water", "org_kidney", "对应脏腑", 1.0, "肾水涸竭于下"),
    ("mech_fire_dry_water", "rem_heart_kidney", "治法", 1.0, "交通心肾，滋阴降火"),

    ("mech_cold_damp_spleen", "org_spleen", "对应脏腑", 1.0, "寒湿困遏脾阳"),
    ("mech_cold_damp_spleen", "mech_yang_def_cold", "传变", 0.95, "脾阳久困必及肾阳，成脾肾阳虚"),
    ("mech_cold_damp_spleen", "mech_earth_weak_metal", "传变", 0.85, "脾虚生痰上贮于肺"),
    ("mech_cold_damp_spleen", "rem_warm_yang_damp", "治法", 1.0, "温运脾阳，化湿散寒"),

    ("mech_metal_cold_water", "org_kidney", "对应脏腑", 1.0, "寒水凝闭肾阳"),
    ("mech_metal_cold_water", "mech_yang_def_cold", "传变", 0.95, "寒凝失煦致阳气沉潜"),
    ("mech_metal_cold_water", "mech_cold_damp_spleen", "传变", 0.9, "水冷不能温土，中焦寒湿内停"),
    ("mech_metal_cold_water", "rem_warm_yang_damp", "调候需", 1.0, "首重丙丁火暖局解冻"),

    ("mech_yang_def_cold", "org_kidney", "对应脏腑", 1.0, "命门真阳不足"),
    ("mech_yang_def_cold", "org_heart", "母子相及", 0.85, "肾阳虚衰累及心阳"),
    ("mech_yang_def_cold", "rem_warm_yang_damp", "治法", 1.0, "扶阳抑阴，温补坎阳"),

    ("mech_earth_block_water", "org_spleen", "对应脏腑", 0.9, "中焦壅滞"),
    ("mech_earth_block_water", "org_kidney", "克", 1.0, "土壅阻塞水府气化"),
    ("mech_earth_block_water", "mech_earth_break_wood", "传变", 0.85, "重土亦易困阻木气疏泄"),
    ("mech_earth_block_water", "rem_soothe_liver_spleen", "通关", 0.9, "以木疏土、以金泄土生水"),

    ("mech_earth_break_wood", "org_liver", "侮", 1.0, "重土反困肝木生发"),
    ("mech_earth_break_wood", "org_spleen", "对应脏腑", 0.9, "湿浊壅滞"),
    ("mech_earth_break_wood", "rem_soothe_liver_spleen", "治法", 0.9, "疏木运脾，去浊通滞"),

    ("mech_earth_weak_metal", "org_spleen", "母子相及", 1.0, "母虚及子"),
    ("mech_earth_weak_metal", "org_lung", "对应脏腑", 1.0, "肺气虚弱"),
    ("mech_earth_weak_metal", "rem_earth_gen_metal", "治法", 1.0, "培土生金，补中益气"),

    ("mech_dryness_lung", "org_lung", "对应脏腑", 1.0, "燥气直伤肺与大肠"),
    ("mech_dryness_lung", "mech_water_no_wood", "传变", 0.85, "肺金津亏不能下生肾水，渐成金水两亏"),
    ("mech_dryness_lung", "rem_moisten_cool", "治法", 1.0, "清燥救肺，滋津润下"),

    ("mech_wood_fire_burn", "org_liver", "对应脏腑", 0.9, "肝木化火"),
    ("mech_wood_fire_burn", "org_heart", "母子相及", 0.95, "木火相煽扰动心神"),
    ("mech_wood_fire_burn", "mech_fire_dry_water", "传变", 0.9, "炽火反耗肾水真阴"),
    ("mech_wood_fire_burn", "rem_moisten_cool", "调候需", 1.0, "水润木火，防焚燥伤阴"),

    ("mech_water_freeze_fire", "org_heart", "克", 1.0, "水邪凌心、君火受遏"),
    ("mech_water_freeze_fire", "mech_yang_def_cold", "传变", 0.95, "寒水压阳致少阴阳微"),
    ("mech_water_freeze_fire", "rem_warm_yang_damp", "治法", 1.0, "温通心阳，借木通关化水生火"),

    ("mech_fire_melt_metal", "org_lung", "克", 1.0, "火刑肺金"),
    ("mech_fire_melt_metal", "mech_dryness_lung", "传变", 0.95, "热伤肺津"),
    ("mech_fire_melt_metal", "rem_earth_gen_metal", "通关", 1.0, "湿土泄火生金，兼润肺清热"),

    ("mech_water_flood_earth", "org_spleen", "侮", 1.0, "水泛反侮脾土"),
    ("mech_water_flood_earth", "mech_cold_damp_spleen", "传变", 0.95, "水湿泛滥困脾"),
    ("mech_water_flood_earth", "rem_warm_yang_damp", "治法", 1.0, "温阳健脾，筑堤制水"),

    ("mech_metal_choke_fire", "org_heart", "侮", 0.9, "金寒晦火"),
    ("mech_metal_choke_fire", "rem_warm_yang_damp", "调候需", 0.9, "借木助火，温通阳气"),

    ("mech_fire_scorch_earth", "mech_fire_dry_earth", "传变", 1.0, "火燥土焦同属炎燥失润"),
    ("mech_fire_scorch_earth", "rem_moisten_cool", "调候需", 1.0, "先以水润，再议运化"),
]

# ---------------------------------------------------------------------------
# 内置核心经典种子条文（公版古籍精选，确保首次启动即可查到真实典籍引证；
# 运行 Stage 2 抓取脚本后可扩展至完整全书）
# ---------------------------------------------------------------------------
SEED_CLASSICS: list[dict[str, Any]] = [
    {
        "title": "黄帝内经·素问",
        "author": "佚名",
        "dynasty": "先秦至汉",
        "domain": "中医",
        "school": "内经运气",
        "passages": [
            (
                "六微旨大论篇第六十八",
                "亢则害，承乃制，制则生化，外列盛衰，害则败乱，生化大病。",
                ["亢害承制", "反侮", "五运", "六气"],
            ),
            (
                "六元正纪大论篇第七十一",
                "木郁达之，火郁发之，土郁夺之，金郁泄之，水郁折之，然调其气，过者折之，以其畏也，所谓写之。",
                ["木郁", "木郁达之", "火郁", "土郁", "金郁", "水郁", "五运", "六气"],
            ),
            (
                "五运行大论篇第六十七",
                "气相得则和，不相得则病。木日敷和，火日升明，土日备化，金日审平，水日静顺。",
                ["五运", "六气", "客主加临", "相得"],
            ),
            (
                "阴阳应象大论篇第五",
                "东方生风，风生木，木生酸，酸生肝，肝生筋，筋生心，肝主目。在志为怒，怒伤肝，悲胜怒；风伤筋，燥胜风。",
                ["木", "肝", "筋", "怒", "风", "金克木"],
            ),
            (
                "脏气法时论篇第二十二",
                "肝病者，愈在丙丁，丙丁不愈，加于庚辛，庚辛不死，持于壬癸，起于甲乙。",
                ["肝", "甲木", "乙木", "丙火", "丁火", "庚金", "辛金", "壬水", "癸水", "传变"],
            ),
            (
                "生气通天论篇第三",
                "阳气者，若天与日，失其所则折寿而不彰，故天运当以日光明。",
                ["阳气", "扶阳", "阳虚", "丙火", "真阳"],
            ),
        ],
    },
    {
        "title": "金匮要略",
        "author": "张仲景",
        "dynasty": "东汉",
        "domain": "中医",
        "school": "经方派",
        "passages": [
            (
                "脏腑经络先后病脉证第一",
                "夫治未病者，见肝之病，知肝传脾，当先实脾，四季脾旺不受邪，即勿补之。",
                ["见肝之病", "先实脾", "木郁乘土", "传变", "肝", "脾"],
            ),
        ],
    },
    {
        "title": "伤寒论",
        "author": "张仲景",
        "dynasty": "东汉",
        "domain": "中医",
        "school": "经方派",
        "passages": [
            (
                "辨少阴病脉证并治",
                "少阴之为病，脉微细，但欲寐也。少阴病，得之一二日，口中和，其背恶寒者，当灸之，附子汤主之。",
                ["少阴", "阳虚", "寒凝", "扶阳", "附子"],
            ),
            (
                "辨太阴病脉证并治",
                "太阴之为病，腹满而吐，食不下，自利益甚，时腹自痛。若下之，必胸下结硬。自利不渴者，属太阴，以其脏有寒故也，当温之，宜服四逆辈。",
                ["太阴", "脾阳", "寒湿", "温阳", "干姜"],
            ),
        ],
    },
    {
        "title": "脾胃论",
        "author": "李杲",
        "dynasty": "金",
        "domain": "中医",
        "school": "补土派",
        "passages": [
            (
                "脾胃虚实传变论",
                "内伤脾胃，百病由生。脾胃之气既伤，而元气亦不能充，而诸病之所由生也。",
                ["脾胃", "中气", "培土生金", "土虚金泄", "补土派"],
            ),
        ],
    },
    {
        "title": "滴天髓",
        "author": "京图撰、刘伯温注、任铁樵阐微",
        "dynasty": "明清",
        "domain": "八字",
        "school": "旺衰派",
        "passages": [
            (
                "通神颂·通关",
                "关内有织女，关外有牛郎，此关若通也，相邀入洞房。两神相战，得一神通关，则化克为生，反凶为吉。",
                ["通关", "化杀为印", "战克", "金克木", "水生木"],
            ),
            (
                "通神颂·寒暖",
                "天道有寒暖，发育万物，人道得之，不可过也。地道有燥湿，生成品汇，人道得之，不可偏也。",
                ["寒暖", "燥湿", "调候", "火炎土燥", "金寒水冷"],
            ),
            (
                "通神颂·顺逆",
                "强众而敌寡者，势在去其寡；强寡而敌众者，势在成乎众。旺者宜泄，弱者宜扶，亢极反侮。",
                ["旺衰", "反侮", "木坚金缺", "土重木折"],
            ),
        ],
    },
    {
        "title": "穷通宝鉴",
        "author": "余春台",
        "dynasty": "清",
        "domain": "八字",
        "school": "调候派",
        "passages": [
            (
                "三冬甲木",
                "冬月甲木，寒气愈重，水冷木冻，先用庚金劈甲，次取丙丁火暖局解冻，无火则木虽有水亦难生发。",
                ["甲木", "金寒水冷", "调候", "丙火", "暖局"],
            ),
            (
                "三夏甲木",
                "夏月甲木，根干叶枯，火炎土燥，急须癸水滋润，次用壬水通源；无水则木火焚燥，生机受损。",
                ["甲木", "火炎土燥", "木火焚燥", "癸水", "壬水", "调候"],
            ),
            (
                "三夏庚辛金",
                "夏月金弱逢烈火，未戌燥土反能脆金，须壬癸水制火润土，或借辰丑湿土泄火生金，方免火炎熔金之患。",
                ["庚金", "辛金", "燥土脆金", "火炎熔金", "湿土", "调候"],
            ),
        ],
    },
    {
        "title": "子平真诠",
        "author": "沈孝瞻",
        "dynasty": "清",
        "domain": "八字",
        "school": "格局派",
        "passages": [
            (
                "论用神",
                "八字用神，专求月令，以日干配月令地支，而生克不同，格局分焉。财官印食，此用神之善而顺用之者也；煞伤劫刃，用神之不善而逆用之者也。",
                ["用神", "格局", "月令", "正官", "七杀", "正印", "食神"],
            ),
            (
                "论用神成败救应",
                "煞重身轻，得印化煞，则凶转为吉；官逢伤克，得印制伤护官，则败中有救。",
                ["格局", "七杀", "正印", "化杀为印", "通关", "伤官"],
            ),
        ],
    },
]


def seed_knowledge_base(conn: sqlite3.Connection) -> dict[str, int]:
    """幂等写入五行中医知识图谱节点/边（含扩充 6 大跨界层）与核心经典种子条文。"""
    from .kg_expanded_data import EXPANDED_EDGES, EXPANDED_NODES

    all_nodes_data = list(SEED_NODES) + list(EXPANDED_NODES)
    all_edges_data = list(SEED_EDGES) + list(EXPANDED_EDGES)

    for nid, name, cat, school, summary, kws in all_nodes_data:
        conn.execute(
            """
            INSERT INTO kg_nodes (id, name, category, school, summary, search_keywords_json)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                name = excluded.name,
                category = excluded.category,
                school = excluded.school,
                summary = excluded.summary,
                search_keywords_json = excluded.search_keywords_json
            """,
            (nid, name, cat, school, summary, json.dumps(kws, ensure_ascii=False)),
        )

    for src, dst, rel, weight, note in all_edges_data:
        conn.execute(
            """
            INSERT INTO kg_edges (source_id, target_id, relation, weight, note)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(source_id, target_id, relation) DO UPDATE SET
                weight = excluded.weight,
                note = excluded.note
            """,
            (src, dst, rel, weight, note),
        )

    for book in SEED_CLASSICS:
        book_id = upsert_book(
            conn,
            title=book["title"],
            domain=book["domain"],
            school=book["school"],
            author=book["author"],
            dynasty=book["dynasty"],
        )
        for idx, (chapter, text, extra_tags) in enumerate(book["passages"], start=1):
            insert_passage(conn, book_id, chapter, idx, text, extra_tags=extra_tags)

    conn.commit()
    return {"nodes": len(all_nodes_data), "edges": len(all_edges_data), "seed_books": len(SEED_CLASSICS)}


def _match_seed_nodes(seed: str, all_nodes: dict[str, dict[str, Any]]) -> list[str]:
    """逐级匹配起点：名称全等 → 关键词全等 → 名称互含；前一级命中即止，避免“木”等单字牵出大片节点。"""
    tiers = (
        lambda nd: seed == nd["名称"],
        lambda nd: seed in nd["关键词"],
        lambda nd: seed in nd["名称"] or nd["名称"] in seed,
    )
    for matches in tiers:
        hits = [nid for nid, nd in all_nodes.items() if matches(nd)]
        if hits:
            return hits
    return []


def expand_elemental_web(
    conn: sqlite3.Connection,
    seed_terms: list[str],
    max_hops: int = 2,
    max_paths: int = 60,
) -> dict[str, Any]:
    """
    基于 SQLite 知识图谱进行多跳扩展（GraphRAG）：
    从命盘推导机制或五行/病机出发，穿透 1-3 阶生克、传变、母子相及、反侮与调候治法。
    路径按阶数、再按关系权重排序，最多返回 max_paths 条。
    """
    norm_seeds = [to_simplified(s).strip() for s in seed_terms if s and s.strip()]
    if not norm_seeds:
        return {"匹配起点": [], "多跳传导路径": [], "关联节点分层": {}, "建议典籍检索词": []}

    all_nodes = {
        r["id"]: {
            "id": r["id"],
            "名称": r["name"],
            "类别": r["category"],
            "流派": r["school"],
            "说明": r["summary"],
            "关键词": json.loads(r["search_keywords_json"]),
        }
        for r in conn.execute("SELECT * FROM kg_nodes").fetchall()
    }

    # 匹配起点节点
    start_ids: list[str] = []
    for s in norm_seeds:
        for nid in _match_seed_nodes(s, all_nodes):
            if nid not in start_ids:
                start_ids.append(nid)

    # 构图（双向可查，记录方向）
    adj: dict[str, list[tuple[str, str, str, str, float]]] = {nid: [] for nid in all_nodes}
    for row in conn.execute("SELECT source_id, target_id, relation, note, weight FROM kg_edges").fetchall():
        src, dst, rel, note = row["source_id"], row["target_id"], row["relation"], row["note"]
        if src in adj and dst in adj:
            adj[src].append((dst, rel, "正向", note, row["weight"]))
            adj[dst].append((src, f"被{rel}", "反向", note, row["weight"]))

    visited_hop: dict[str, int] = {nid: 0 for nid in start_ids}
    queue: deque[tuple[str, int]] = deque((nid, 0) for nid in start_ids)
    found: list[tuple[int, float, str, str, dict[str, str]]] = []
    seen_edges: set[tuple[str, str, str]] = set()

    while queue:
        curr, hop = queue.popleft()
        if hop >= max_hops:
            continue
        for nxt, rel, direction, note, weight in adj.get(curr, []):
            # 反向仅在 0->1 跳探索核心关联，避免在通用五行节点间爆炸
            if direction == "反向" and hop >= 1:
                continue
            edge_key = (curr, nxt, rel)
            if edge_key not in seen_edges:
                seen_edges.add(edge_key)
                found.append(
                    (hop + 1, -weight, curr, nxt, {
                        "阶数": f"第{hop + 1}阶",
                        "起点": all_nodes[curr]["名称"],
                        "关系": rel,
                        "终点": all_nodes[nxt]["名称"],
                        "机理说明": note,
                    })
                )
            if nxt not in visited_hop:
                visited_hop[nxt] = hop + 1
                queue.append((nxt, hop + 1))

    # 每条路径的起点都是种子或上一阶节点；截断后只保留仍能从种子连通的部分
    found.sort(key=lambda x: (x[0], x[1]))
    reachable = set(start_ids)
    paths: list[dict[str, str]] = []
    for _, _, curr, nxt, path in found:
        if len(paths) >= max_paths:
            break
        if curr in reachable:
            paths.append(path)
            reachable.add(nxt)

    layers: dict[str, list[dict[str, Any]]] = {}
    search_keywords: list[str] = []

    for nid, hop in sorted(visited_hop.items(), key=lambda x: (x[1], x[0])):
        if nid not in reachable:
            continue
        layer_name = "核心起点" if hop == 0 else f"第{hop}阶延伸关联"
        nd = all_nodes[nid]
        layers.setdefault(layer_name, []).append(
            {
                "名称": nd["名称"],
                "类别": nd["类别"],
                "流派": nd["流派"],
                "说明": nd["说明"],
            }
        )
        for kw in nd["关键词"]:
            if kw not in search_keywords:
                search_keywords.append(kw)

    # 优先将多字专业复合词排在前面，单字过宽词（如“木”“火”“水”“心”）降权排后
    prioritized = sorted(search_keywords, key=lambda kw: (0 if len(kw) >= 2 else 1, -len(kw) if len(kw) <= 4 else 0))

    return {
        "输入词条": norm_seeds,
        "匹配起点": [all_nodes[i]["名称"] for i in start_ids],
        "多跳传导路径": paths,
        **({"省略路径数": len(found) - len(paths)} if len(found) > len(paths) else {}),
        "关联节点分层": layers,
        "建议典籍检索词": prioritized[:24],
    }
