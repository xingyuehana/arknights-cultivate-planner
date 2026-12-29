import json
import os
import re
from collections import defaultdict
from flask import Flask, jsonify, render_template, request
import fetch_skland
import event_up
import module_missions

app = Flask(__name__)

FETCH_SCRIPT_PATH = "fetch_skland.py"

TIER_WEIGHT = {
    "TIER_6": 6, "TIER_5": 5, "TIER_4": 4,
    "TIER_3": 3, "TIER_2": 2, "TIER_1": 1,
}

PROFESSION_CN = {
    "PIONEER": "先锋",
    "WARRIOR": "近卫",
    "TANK": "重装",
    "SNIPER": "狙击",
    "CASTER": "术师",
    "MEDIC": "医疗",
    "SUPPORT": "辅助",
    "SPECIAL": "特种",
}

# 对应游戏内 321x ~ 328x 职业芯片顺序
CHIP_PROFESSIONS = ["先锋", "近卫", "重装", "狙击", "术师", "医疗", "辅助", "特种"]

FALLBACK_MAX_LEVEL = [
    [30],
    [30],
    [40, 55],
    [45, 60, 70],
    [50, 70, 80],
    [50, 80, 90],
]

AMIYA_ALL_IDS = {"char_002_amiya", "char_1001_amiya2", "char_1037_amiya3"}
ALT_AMIYA_IDS = {"char_1001_amiya2", "char_1037_amiya3"}

# 绿、蓝、黄、金四种作战记录录像带对应经验值
EXP_ITEM_VALUES = {
    "2001": 200,   # 基础作战记录（绿）
    "2002": 400,   # 初级作战记录（蓝）
    "2003": 1000,  # 中级作战记录（黄）
    "2004": 2000,  # 高级作战记录（金）
}

PRESET_MODES = ( "full_no_mod", "full_with_mod")

DATA = {}


def load_json(path: str) -> dict:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def read_cred_from_script() -> str:
    if not os.path.exists(FETCH_SCRIPT_PATH):
        raise FileNotFoundError(f"找不到 {FETCH_SCRIPT_PATH}，请确认文件在同一个文件夹内。")
    with open(FETCH_SCRIPT_PATH, "r", encoding="utf-8") as f:
        content = f.read()
    m = re.search(r'^CRED\s*=\s*["\'](.*?)["\']', content, flags=re.MULTILINE)
    if not m:
        raise RuntimeError(f"在 {FETCH_SCRIPT_PATH} 里找不到 CRED = \"...\" 设置行。")
    return m.group(1).strip()


def write_cred_to_script(new_cred: str):
    if not os.path.exists(FETCH_SCRIPT_PATH):
        raise FileNotFoundError(f"找不到 {FETCH_SCRIPT_PATH}，无法自动写入。")
    with open(FETCH_SCRIPT_PATH, "r", encoding="utf-8") as f:
        content = f.read()

    pattern = r'^(CRED\s*=\s*)["\'].*?["\']'
    if not re.search(pattern, content, flags=re.MULTILINE):
        raise RuntimeError(f"在 {FETCH_SCRIPT_PATH} 里找不到 CRED = \"...\" 设置行。")

    safe_cred = new_cred.replace("\\", "\\\\").replace('"', '\\"')
    updated = re.sub(
        pattern,
        lambda m: f'{m.group(1)}"{safe_cred}"',
        content,
        count=1,
        flags=re.MULTILINE,
    )
    with open(FETCH_SCRIPT_PATH, "w", encoding="utf-8") as f:
        f.write(updated)


def parse_rarity_idx(rarity_val) -> int:
    if isinstance(rarity_val, int):
        return max(0, min(5, rarity_val))
    s = str(rarity_val)
    if s.startswith("TIER_"):
        try:
            return max(0, min(5, int(s.split("_")[1]) - 1))
        except ValueError:
            return 0
    return 0


def get_item_tier(item_table: dict, item_id: str) -> int:
    return TIER_WEIGHT.get(str(item_table.get(item_id, {}).get("rarity", "TIER_1")), 1)


def classify_item(item_table: dict, item_id: str) -> str:
    idata = item_table.get(item_id, {})
    icon_id = str(idata.get("iconId", ""))

    # 1. 龙门币 / 作战记录 / 技巧概要 / 芯片助剂(胶水 32001) / 模组材料
    if item_id in ("4001", "2001", "2002", "2003", "2004", "3301", "3302", "3303", "32001"):
        return "base_resource"
    if item_id.startswith("mod_") or "mod_" in icon_id.lower():
        return "base_resource"

    # 2. 各职业芯片（不含胶水 32001）
    if (item_id.startswith("32") and len(item_id) == 4) or icon_id.startswith("MTL_ASC_"):
        return "chip"

    # 3. 一般养成素材（金紫 / 蓝 / 绿白）
    tier = get_item_tier(item_table, item_id)
    if tier >= 4:
        return "gold_purple"
    if tier == 3:
        return "blue"
    return "green_white"


def init_data():
    print("正在加载游戏数据与账号存档...")
    char_table = load_json("data/character_table.json")
    item_table = load_json("data/item_table.json")["items"]
    building_data = load_json("data/building_data.json")
    uniequip_table = load_json("data/uniequip_table.json")
    my_account = load_json("data/my_account.json")["data"]

    const_path = "data/gamedata_const.json"
    if os.path.exists(const_path):
        const_data = load_json(const_path)
        has_const = True
    else:
        print("[提示] 未找到 data/gamedata_const.json，将暂时略过等级经验与升级龙门币计算。")
        const_data = {}
        has_const = False

    max_level_table = const_data.get("maxLevel", FALLBACK_MAX_LEVEL)
    char_exp_map = const_data.get("characterExpMap", [])
    char_upgrade_gold = const_data.get("characterUpgradeCostMap", [])
    evolve_gold_cost = const_data.get("evolveGoldCost", [])

    used_item_ids = set()

    recipes = {}
    valid_types = {"F_EVOLVE", "F_SKILL", "F_ASC"}
    for formula in building_data.get("workshopFormulas", {}).values():
        ftype = formula.get("formulaType")
        if ftype not in valid_types:
            continue
        if formula.get("count", 1) != 1:
            continue
        out_id = formula["itemId"]
        costs = [(cost["id"], int(cost["count"])) for cost in formula.get("costs", [])]
        recipes[out_id] = costs
        if ftype == "F_EVOLVE":
            used_item_ids.add(out_id)
            for cid_item, _ in costs:
                used_item_ids.add(cid_item)

    # 保底：确保 8 职业金双芯片（3213~3283）皆有「2 紫芯片组 + 1 芯片助剂(32001)」拆解公式
    for i in range(1, 9):
        dual_id = f"32{i}3"
        if dual_id not in recipes:
            recipes[dual_id] = [(f"32{i}2", 2), ("32001", 1)]

    char_modules = defaultdict(dict)
    for edata in uniequip_table.get("equipDict", {}).values():
        item_cost = edata.get("itemCost")
        if not item_cost:
            continue
        cid = edata.get("charId")
        mod_type = edata.get("typeName2")
        if cid and mod_type:
            char_modules[cid][mod_type.upper()] = edata
        for lv_costs in item_cost.values():
            for cost in lv_costs or []:
                used_item_ids.add(cost["id"])

    my_chars = {c["id"]: c for c in my_account.get("characters", [])}
    my_items = {item["id"]: int(item["count"]) for item in my_account.get("items", [])}

    prof_order = {p: idx for idx, p in enumerate(CHIP_PROFESSIONS)}

    operators = []
    op_map = {}
    for release_idx, (cid, cdata) in enumerate(char_table.items()):
        if not cid.startswith("char_") or not cdata.get("name"):
            continue
        if cdata.get("profession") in ("TOKEN", "TRAP"):
            continue

        is_owned = cid in my_chars
        if cdata.get("isNotObtainable", False) and not is_owned and cid not in AMIYA_ALL_IDS:
            continue

        for phase in cdata.get("phases", []):
            for cost in phase.get("evolveCost") or []:
                used_item_ids.add(cost["id"])
        for lv_up in cdata.get("allSkillLvlup", []):
            for cost in lv_up.get("lvlUpCost") or []:
                used_item_ids.add(cost["id"])
        for s in cdata.get("skills", []):
            for cond in s.get("levelUpCostCond") or []:
                for cost in cond.get("levelUpCost") or []:
                    used_item_ids.add(cost["id"])

        rarity_idx = parse_rarity_idx(cdata.get("rarity", "TIER_1"))
        phases = cdata.get("phases", [])
        max_evolve = max(0, len(phases) - 1)
        max_levels = max_level_table[rarity_idx][: max_evolve + 1]

        cur = my_chars.get(cid)
        cur_equips = {e["id"]: int(e["level"]) for e in cur.get("equips", [])} if cur else {}

        avail_mods = []
        for mod_code, edata in char_modules.get(cid, {}).items():
            avail_mods.append({
                "code": mod_code,
                "name": edata.get("uniEquipName", mod_code),
                "curLv": cur_equips.get(edata["uniEquipId"], 0),
            })

        skills_data = cdata.get("skills", [])
        max_mastery = [
            len(s.get("levelUpCostCond") or []) if max_evolve >= 2 else 0
            for s in skills_data
        ]
        cur_mastery = [int(s["level"]) for s in cur.get("skills", [])] if cur else [0] * len(skills_data)
        while len(cur_mastery) < len(skills_data):
            cur_mastery.append(0)

        all_skill_cnt = len(cdata.get("allSkillLvlup", []))
        max_skill_lv = 1 + all_skill_cnt if all_skill_cnt > 0 else 1

        prof_cn = PROFESSION_CN.get(cdata.get("profession", ""), "")
        base_name = cdata["name"]
        display_name = f"{base_name} ({prof_cn})" if cid in AMIYA_ALL_IDS and prof_cn else base_name

        op_info = {
            "id": cid,
            "name": display_name,
            "profession": prof_cn,
            "profOrder": prof_order.get(prof_cn, 99),
            "rarityIdx": rarity_idx,
            "star": rarity_idx + 1,
            "owned": is_owned,
            "maxEvolve": max_evolve,
            "maxLevels": max_levels,
            "maxSkillLv": max_skill_lv,
            "skillCount": len(skills_data),
            "maxMastery": max_mastery,
            "curEvolve": int(cur["evolvePhase"]) if cur else 0,
            "curLevel": int(cur.get("level", 1)) if cur else 1,
            "curSkillLv": int(cur["mainSkillLevel"]) if cur else 1,
            "curMastery": cur_mastery,
            "modules": avail_mods,
            "isAltAmiya": cid in ALT_AMIYA_IDS,
        }
        operators.append(op_info)
        op_map[cid] = op_info

    # 修复末尾 8 名干员逆序置顶问题，按星级 → 职业 → ID 稳定排序
    operators.sort(key=lambda x: (-x["star"], x["profOrder"], x["id"]))

    # 固定展示全部常规 T5 / T4 / T3 养成材料与 16 种职业芯片（8 紫芯片组 + 8 蓝小芯片），无需求时原地灰化保留槽位
    fixed_chip_ids = {f"32{i}{t}" for i in range(1, 9) for t in (1, 2) if f"32{i}{t}" in item_table}
    fixed_mat_ids = {
        iid for iid in used_item_ids
        if iid in item_table
        and classify_item(item_table, iid) in ("gold_purple", "blue")
        and get_item_tier(item_table, iid) in (3, 4, 5)
    } | fixed_chip_ids

    blue_materials = []
    for iid in used_item_ids:
        if iid not in item_table:
            continue
        if classify_item(item_table, iid) == "blue":
            idata = item_table[iid]
            blue_materials.append({
                "id": iid,
                "name": idata.get("name", iid),
                "iconId": idata.get("iconId", ""),
                "have": my_items.get(iid, 0),
                "sortId": int(idata.get("sortId", 999999)),
            })
    blue_materials.sort(key=lambda x: (x["sortId"], x["id"]))

    # 8 职业战备芯片库存（8 紫芯片组 + 8 小芯片，并附带现有金双芯片数量）
    chip_stock = []
    for idx, pname in enumerate(CHIP_PROFESSIONS, start=1):
        small_id = f"32{idx}1"
        purple_id = f"32{idx}2"
        dual_id = f"32{idx}3"
        s_data = item_table.get(small_id, {})
        p_data = item_table.get(purple_id, {})
        d_data = item_table.get(dual_id, {})
        chip_stock.append({
            "prof": pname,
            "small": {
                "id": small_id,
                "name": s_data.get("name", f"{pname}芯片"),
                "iconId": s_data.get("iconId", ""),
                "have": my_items.get(small_id, 0),
            },
            "purple": {
                "id": purple_id,
                "name": p_data.get("name", f"{pname}芯片组"),
                "iconId": p_data.get("iconId", ""),
                "have": my_items.get(purple_id, 0),
                "dualHave": my_items.get(dual_id, 0),
                "dualName": d_data.get("name", f"{pname}双芯片"),
            },
        })

    cat_data = item_table.get("32001", {})
    catalyst_stock = {
        "id": "32001",
        "name": cat_data.get("name", "芯片助剂"),
        "iconId": cat_data.get("iconId", ""),
        "have": my_items.get("32001", 0),
    }

    DATA.update({
        "char_table": char_table,
        "item_table": item_table,
        "recipes": recipes,
        "char_modules": char_modules,
        "my_chars": my_chars,
        "my_items": my_items,
        "operators": operators,
        "op_map": op_map,
        "blue_materials": blue_materials,
        "fixed_mat_ids": fixed_mat_ids,
        "chip_stock": chip_stock,
        "catalyst_stock": catalyst_stock,
        "has_const": has_const,
        "max_level_table": max_level_table,
        "char_exp_map": char_exp_map,
        "char_upgrade_gold": char_upgrade_gold,
        "evolve_gold_cost": evolve_gold_cost,
        "preset_cache": {},
        "event_t3_drops": event_up.extract_event_t3_drops(item_table),
        "missions_data": module_missions.build_missions_data(
            uniequip_table, char_table, my_chars, op_map
        ),
    })
    print(f"加载完成！共 {len(operators)} 名干员、{len(blue_materials)} 种蓝材料与 16 种战备芯片就绪。")


def calc_level_and_evolve_cost(op: dict, tar_evolve: int, tar_level: int):
    if not DATA["has_const"] or op["isAltAmiya"]:
        return 0, 0

    cur_evolve = op["curEvolve"]
    cur_level = op["curLevel"]
    rarity_idx = op["rarityIdx"]
    max_levels = op["maxLevels"]

    tar_evolve = max(cur_evolve, min(tar_evolve, op["maxEvolve"]))
    tar_max_lv = max_levels[tar_evolve]
    tar_level = max(1, min(tar_level, tar_max_lv))
    if tar_evolve == cur_evolve and tar_level <= cur_level:
        return 0, 0

    exp_map = DATA["char_exp_map"]
    gold_map = DATA["char_upgrade_gold"]
    evo_gold = DATA["evolve_gold_cost"]

    need_exp = 0
    need_lmd = 0

    for p in range(cur_evolve, tar_evolve + 1):
        start_lv = cur_level if p == cur_evolve else 1
        end_lv = tar_level if p == tar_evolve else max_levels[p]

        if p < len(exp_map) and p < len(gold_map):
            for lv in range(start_lv, end_lv):
                idx = lv - 1
                if 0 <= idx < len(exp_map[p]) and exp_map[p][idx] > 0:
                    need_exp += int(exp_map[p][idx])
                if 0 <= idx < len(gold_map[p]) and gold_map[p][idx] > 0:
                    need_lmd += int(gold_map[p][idx])

        if p > cur_evolve and rarity_idx < len(evo_gold):
            evo_idx = p - 1
            if 0 <= evo_idx < len(evo_gold[rarity_idx]) and evo_gold[rarity_idx][evo_idx] > 0:
                need_lmd += int(evo_gold[rarity_idx][evo_idx])

    return need_exp, need_lmd


def try_craft_one(item_id: str, surplus: dict, recipes: dict, log_crafted: dict = None, log_consumed: dict = None) -> bool:
    if item_id not in recipes:
        return False
    temp_surplus = surplus.copy()
    step_crafted = defaultdict(int)
    step_consumed = defaultdict(int)

    def consume(req_id: str, req_cnt: int, is_top_direct: bool = False) -> bool:
        if log_consumed is not None:
            step_consumed[req_id] += req_cnt
        have = temp_surplus.get(req_id, 0)
        if have >= req_cnt:
            temp_surplus[req_id] = have - req_cnt
            return True
        temp_surplus[req_id] = 0
        lack = req_cnt - have
        if req_id not in recipes:
            return False
        for _ in range(lack):
            if log_crafted is not None:
                step_crafted[req_id] += 1
            for sub_id, sub_cnt in recipes[req_id]:
                if not consume(sub_id, sub_cnt):
                    return False
        return True

    for sub_id, sub_cnt in recipes[item_id]:
        if not consume(sub_id, sub_cnt, True):
            return False

    surplus.clear()
    surplus.update(temp_surplus)
    if log_crafted is not None:
        for k, v in step_crafted.items():
            log_crafted[k] += v
    if log_consumed is not None:
        for k, v in step_consumed.items():
            log_consumed[k] += v
    return True


def build_preset_map(preset_mode: str, scope: str) -> dict:
    effective_map = {}
    for op in DATA["operators"]:
        if scope == "owned" and not op["owned"]:
            continue
        cid = op["id"]

        star = op["star"]
        if star == 6:
            p_e = min(2, op["maxEvolve"])
            p_lv = min(60, op["maxLevels"][p_e])
            effective_map[cid] = {
                "id": cid,
                "evolve": max(op["curEvolve"], p_e),
                "level": p_lv if p_e > op["curEvolve"] else max(op["curLevel"], p_lv),
                "skill_lv": max(op["curSkillLv"], min(7, op["maxSkillLv"])),
                "mastery": list(op["maxMastery"]),
                "modules": {},
            }
        elif star in (4, 5):
            p_e = min(2, op["maxEvolve"])
            p_lv = 1
            effective_map[cid] = {
                "id": cid,
                "evolve": max(op["curEvolve"], p_e),
                "level": p_lv if p_e > op["curEvolve"] else max(op["curLevel"], p_lv),
                "skill_lv": max(op["curSkillLv"], min(7, op["maxSkillLv"])),
                "mastery": list(op["curMastery"]),
                "modules": {},
            }
        if preset_mode in ("full_no_mod", "full_with_mod"):
            max_e = op["maxEvolve"]
            max_lv = op["maxLevels"][max_e]
            mods = {m["code"]: 3 for m in op["modules"]} if preset_mode == "full_with_mod" else {}
            effective_map[cid] = {
                "id": cid,
                "evolve": max_e,
                "level": max_lv,
                "skill_lv": op["maxSkillLv"],
                "mastery": list(op["maxMastery"]),
                "modules": mods,
            }

    return effective_map


def compute_materials(effective_map: dict) -> dict:
    op_map = DATA["op_map"]
    char_table = DATA["char_table"]
    item_table = DATA["item_table"]
    recipes = DATA["recipes"]
    char_modules = DATA["char_modules"]
    my_items = DATA["my_items"]

    total_need = defaultdict(int)
    total_exp_need = 0

    for cid, t in effective_map.items():
        op = op_map[cid]
        cdata = char_table[cid]
        cur_evolve = op["curEvolve"]
        cur_skill_lv = op["curSkillLv"]
        cur_mastery = op["curMastery"]
        cur_equips = {m["code"]: m["curLv"] for m in op["modules"]}

        if not op["isAltAmiya"]:
            exp_need, lmd_need = calc_level_and_evolve_cost(op, t["evolve"], t["level"])
            total_exp_need += exp_need
            if lmd_need > 0:
                total_need["4001"] += lmd_need

            phases = cdata.get("phases", [])
            for p_idx in range(cur_evolve + 1, min(t["evolve"] + 1, len(phases))):
                for cost in phases[p_idx].get("evolveCost") or []:
                    total_need[cost["id"]] += int(cost["count"])

            all_skill = cdata.get("allSkillLvlup", [])
            for lv_idx in range(cur_skill_lv - 1, min(t["skill_lv"] - 1, len(all_skill))):
                for cost in all_skill[lv_idx].get("lvlUpCost") or []:
                    total_need[cost["id"]] += int(cost["count"])

        skills_data = cdata.get("skills", [])
        for s_idx, target_m in enumerate(t["mastery"]):
            if s_idx >= len(skills_data):
                continue
            cur_m = cur_mastery[s_idx] if s_idx < len(cur_mastery) else 0
            cost_cond = skills_data[s_idx].get("levelUpCostCond") or []
            for m_idx in range(cur_m, min(int(target_m), len(cost_cond))):
                for cost in cost_cond[m_idx].get("levelUpCost") or []:
                    total_need[cost["id"]] += int(cost["count"])

        avail_mods = char_modules.get(cid, {})
        for mod_code, target_lv in t["modules"].items():
            edata = avail_mods.get(mod_code.upper())
            if not edata:
                continue
            cur_lv = cur_equips.get(mod_code.upper(), 0)
            item_cost = edata.get("itemCost") or {}
            for lv in range(cur_lv + 1, int(target_lv) + 1):
                for cost in item_cost.get(str(lv), []):
                    total_need[cost["id"]] += int(cost["count"])

    # 0. 金双芯片（T5 芯片）处理：先扣除仓库现有金双芯片，剩余缺口全数拆为「2 紫芯片组 + 1 芯片助剂(胶水)」并隐藏金芯片本身
    chip_from_dual = defaultdict(int)
    dual_chip_ids = [
        iid for iid in list(total_need.keys())
        if classify_item(item_table, iid) == "chip"
        and get_item_tier(item_table, iid) >= 5
        and iid in recipes
    ]
    for dual_id in dual_chip_ids:
        need_dual = total_need.pop(dual_id)
        have_dual = my_items.get(dual_id, 0)
        lack_dual = max(0, need_dual - have_dual)
        if lack_dual > 0:
            for sub_id, sub_cnt in recipes[dual_id]:
                add_cnt = sub_cnt * lack_dual
                total_need[sub_id] += add_cnt
                chip_from_dual[sub_id] += add_cnt

    lmd_need_total = total_need.pop("4001", 0)
    lmd_have = my_items.get("4001", 0)
    lmd_deficit = max(0, lmd_need_total - lmd_have)

    exp_have = sum(my_items.get(iid, 0) * val for iid, val in EXP_ITEM_VALUES.items())
    exp_deficit = max(0, total_exp_need - exp_have)

    # 1. 扣除仓库现有量
    surplus = my_items.copy()
    raw_deficit = {}
    for item_id, need_cnt in total_need.items():
        have = surplus.get(item_id, 0)
        if have >= need_cnt:
            surplus[item_id] = have - need_cnt
            raw_deficit[item_id] = 0
        else:
            surplus[item_id] = 0
            raw_deficit[item_id] = need_cnt - have

    # 2. T5 -> T1 正向合成抵扣（养成素材与技巧概要），并记录合成上位消耗与递归合成量以保证账目横算自洽
    crafted_map = defaultdict(int)
    step2_crafted_sub = defaultdict(int)
    step2_consumed_upper = defaultdict(int)
    final_deficit = {}
    for item_id in sorted(raw_deficit.keys(), key=lambda x: get_item_tier(item_table, x), reverse=True):
        lack = raw_deficit[item_id]
        crafted = 0
        while lack > 0 and try_craft_one(item_id, surplus, recipes, step2_crafted_sub, step2_consumed_upper):
            lack -= 1
            crafted += 1
        crafted_map[item_id] = crafted
        final_deficit[item_id] = lack

    # 3. 金紫养成素材缺口一路递推折算至蓝材料（停在 T3，不拆成绿/白）
    bd_surplus = surplus.copy()
    breakdown_need = defaultdict(int)
    upper_raw_need = defaultdict(int)
    crafted_upper = defaultdict(int)

    def expand_to_blue(item_id: str, count: int):
        if count <= 0 or item_id not in recipes:
            return
        for sub_id, sub_cnt in recipes[item_id]:
            req = sub_cnt * count
            upper_raw_need[sub_id] += req
            have = bd_surplus.get(sub_id, 0)
            used = min(have, req)
            bd_surplus[sub_id] = have - used
            rem = req - used
            if rem <= 0:
                continue

            sub_tier = get_item_tier(item_table, sub_id)
            sub_cat = classify_item(item_table, sub_id)

            if sub_cat == "gold_purple" and sub_tier >= 4 and sub_id in recipes:
                # 记录 T4 紫材料因合成上位 T5 仍需而产生的净需求（已先扣自身余料）
                breakdown_need[sub_id] += rem
                expand_to_blue(sub_id, rem)
            else:
                while rem > 0 and try_craft_one(sub_id, bd_surplus, recipes):
                    rem -= 1
                    crafted_upper[sub_id] += 1
                if rem > 0:
                    breakdown_need[sub_id] += rem

    gold_purple_deficits = [
        iid for iid, lack in final_deficit.items()
        if lack > 0 and classify_item(item_table, iid) == "gold_purple"
    ]
    gold_purple_deficits.sort(key=lambda x: get_item_tier(item_table, x), reverse=True)
    for iid in gold_purple_deficits:
        expand_to_blue(iid, final_deficit[iid])

    all_item_ids = set(total_need.keys()) | set(breakdown_need.keys()) | set(step2_consumed_upper.keys()) | DATA.get("fixed_mat_ids", set())
    results = []
    for item_id in all_item_ids:
        idata = item_table.get(item_id, {})
        tier = get_item_tier(item_table, item_id)
        cat = classify_item(item_table, item_id)
        direct_need = total_need.get(item_id, 0)
        upper_need = step2_consumed_upper.get(item_id, 0) + upper_raw_need.get(item_id, 0)
        total_crafted = crafted_map.get(item_id, 0) + step2_crafted_sub.get(item_id, 0) + crafted_upper.get(item_id, 0)
        direct_def = final_deficit.get(item_id, 0)
        bd_def = breakdown_need.get(item_id, 0)
        results.append({
            "id": item_id,
            "name": idata.get("name", item_id),
            "iconId": idata.get("iconId", ""),
            "sortId": int(idata.get("sortId", 999999)),
            "tier": tier,
            "category": cat,
            "need": direct_need,
            "directNeed": direct_need,
            "upperNeed": upper_need,
            "totalNeed": direct_need + upper_need,
            "have": my_items.get(item_id, 0),
            "crafted": total_crafted,
            "deficit": direct_def,
            "breakdownDeficit": bd_def,
            "totalDeficit": direct_def + bd_def,
            "chipBreakdownNeed": chip_from_dual.get(item_id, 0),
        })

    results.sort(key=lambda x: (x["sortId"], x["id"]))

    return {
        "items": results,
        "summary": {
            "activeOpCount": len(effective_map),
            "hasConst": DATA["has_const"],
            "lmd": {
                "need": lmd_need_total,
                "have": lmd_have,
                "deficit": lmd_deficit,
                "iconId": item_table.get("4001", {}).get("iconId", "GOLD"),
            },
            "exp": {
                "need": total_exp_need,
                "have": exp_have,
                "deficit": exp_deficit,
                "iconId": item_table.get("2004", {}).get("iconId", "sprite_exp_card_t4"),
                "tapes": {
                    "green": my_items.get("2001", 0),
                    "blue": my_items.get("2002", 0),
                    "yellow": my_items.get("2003", 0),
                    "gold": my_items.get("2004", 0),
                },
            },
        },
    }


def get_cached_preset(preset_mode: str, scope: str) -> dict:
    cache = DATA["preset_cache"]
    key = (preset_mode, scope)
    if key not in cache:
        eff_map = build_preset_map(preset_mode, scope)
        cache[key] = compute_materials(eff_map)
    return cache[key]


def build_blue_benchmarks(scope: str) -> dict:
    benchmarks = {}
    for pmode in PRESET_MODES:
        res = get_cached_preset(pmode, scope)
        bmap = {}
        for it in res["items"]:
            if it["category"] == "blue":
                bmap[it["id"]] = {
                    "need": it["need"],
                    "have": it["have"],
                    "deficit": it["deficit"],
                    "breakdownDeficit": it["breakdownDeficit"],
                    "totalDeficit": it["totalDeficit"],
                }
        benchmarks[pmode] = bmap
    return benchmarks


@app.route("/")
def index():
    return render_template("shell.html")


@app.route("/calculator")
def calculator_page():
    return render_template("index.html")


@app.route("/missions")
def missions_page():
    return render_template("missions.html")


@app.route("/api/missions")
def api_missions():
    return jsonify(DATA["missions_data"])


@app.route("/api/event_up")
def api_event_up():
    return jsonify(event_up.detect_current_event_up(DATA["item_table"], DATA["event_t3_drops"]))


@app.route("/api/operators")
def api_operators():
    return jsonify({
        "operators": DATA["operators"],
        "blueMaterials": DATA["blue_materials"],
        "chipStock": DATA["chip_stock"],
        "catalystStock": DATA["catalyst_stock"],
        "hasConst": DATA["has_const"],
    })


@app.route("/api/sync", methods=["POST"])
def api_sync():
    payload = request.json or {}
    new_cred = (payload.get("cred") or "").strip().strip('"').strip("'").strip()

    try:
        if new_cred:
            write_cred_to_script(new_cred)
            cred = new_cred
        else:
            cred = read_cred_from_script()

        if not cred or "贴在这里" in cred or "貼在這裡" in cred:
            return jsonify({"ok": False, "error": "尚未设置有效的 cred，请先点「更新凭证 (cred)」粘贴凭证。"}), 400

        token = fetch_skland.get_token(cred)
        uid = fetch_skland.get_arknights_uid(cred, token)
        cultivate_data = fetch_skland.fetch_cultivate_data(cred, token, uid)

        os.makedirs("data", exist_ok=True)
        output_path = os.path.join("data", "my_account.json")
        with open(output_path, "w", encoding="utf-8") as f:
            json.dump(cultivate_data, f, ensure_ascii=False, indent=2)

        init_data()

        chars_count = len(cultivate_data.get("data", {}).get("characters", []))
        items_count = len(cultivate_data.get("data", {}).get("items", []))
        return jsonify({
            "ok": True,
            "updatedCred": bool(new_cred),
            "charsCount": chars_count,
            "itemsCount": items_count,
        })
    except Exception as e:
        return jsonify({"ok": False, "error": str(e)}), 400


@app.route("/api/calculate", methods=["POST"])
def api_calculate():
    payload = request.json or {}
    mode = payload.get("mode", "full_no_mod")
    scope = payload.get("scope", "all")
    manual_targets = payload.get("targets", [])

    if mode in PRESET_MODES:
        main_res = get_cached_preset(mode, scope)
    else:
        op_map = DATA["op_map"]
        effective_map = {}
        for t in manual_targets:
            cid = t.get("id")
            op = op_map.get(cid)
            if not op:
                continue
            tar_e = max(op["curEvolve"], min(int(t.get("evolve", op["curEvolve"])), op["maxEvolve"]))
            default_lv = op["curLevel"] if tar_e == op["curEvolve"] else 1
            tar_lv = max(1, min(int(t.get("level", default_lv)), op["maxLevels"][tar_e]))
            effective_map[cid] = {
                "id": cid,
                "evolve": tar_e,
                "level": tar_lv,
                "skill_lv": max(op["curSkillLv"], min(int(t.get("skill_lv", op["curSkillLv"])), op["maxSkillLv"])),
                "mastery": [int(x) for x in t.get("mastery", op["curMastery"])],
                "modules": {k: int(v) for k, v in (t.get("modules") or {}).items()},
            }
        main_res = compute_materials(effective_map)

    return jsonify({
        "items": main_res["items"],
        "summary": main_res["summary"],
        "benchmarks": build_blue_benchmarks(scope),
    })


if __name__ == "__main__":
    init_data()
    app.run(debug=False, port=5000)