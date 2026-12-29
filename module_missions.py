import json
import os
import re
from typing import Optional

PROFESSION_TC = {
    "PIONEER": "先锋",
    "WARRIOR": "近卫",
    "TANK": "重装",
    "SNIPER": "狙击",
    "CASTER": "术师",
    "MEDIC": "医疗",
    "SUPPORT": "辅助",
    "SPECIAL": "特种",
}

POSITION_TC = {
    "MELEE": "近战位",
    "RANGED": "远程位",
}

STAGE_TYPE_TC = {
    "MAIN": "主线",
    "SUB": "主线支线",
    "ACTIVITY": "插曲／活动",
    "CAMPAIGN": "剿灭作战",
    "DAILY": "物资筹备",
    "GUIDE": "教学",
}

EVOLVE_MAP = {
    "PHASE_0": 0,
    "PHASE_1": 1,
    "PHASE_2": 2,
}

# 升变阿米娅在 character_table.json 无独立条目，于此补齐显示名称与职业／站位信息
AMIYA_ALT_META = {
    "char_1001_amiya2": {
        "name": "阿米娅 (近卫)",
        "profession": "WARRIOR",
        "position": "MELEE",
        "star": 5,
    },
    "char_1037_amiya3": {
        "name": "阿米娅 (医疗)",
        "profession": "MEDIC",
        "position": "RANGED",
        "star": 5,
    },
}

STAGE_CODE_RE = re.compile(r"(?:通关|主题曲|插曲|别传|剿灭|活动).*?([A-Za-z0-9]+-\d+)")
STAGE_EVENT_RE = re.compile(r"(主题曲|插曲|别传|剿灭)(.*?)(?=[A-Za-z0-9]+-\d+)")
BATTLE_CNT_RE = re.compile(r"完成(\d+)次战斗")
NORMAL_ENV_RE = re.compile(r"标准实战环境")


def _parse_rarity_star(rarity_val) -> int:
    if isinstance(rarity_val, int):
        return max(1, min(6, rarity_val + 1))
    s = str(rarity_val)
    if s.startswith("TIER_"):
        try:
            return max(1, min(6, int(s.split("_")[1])))
        except ValueError:
            return 1
    return 1


def load_stage_map(path: str = "data/stage_table.json") -> tuple[dict, bool]:
    """读取 stage_table.json 后仅保留轻量关卡映射，不保留整份 JSON 于内存。"""
    if not os.path.exists(path):
        return {}, False

    try:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        stages = raw.get("stages") or {}
        stage_map = {}
        for sid, s in stages.items():
            if not isinstance(s, dict):
                continue
            stage_map[sid] = {
                "code": s.get("code") or "",
                "name": s.get("name") or "",
                "apCost": s.get("apCost"),
                "stageType": s.get("stageType") or "",
                "zoneId": s.get("zoneId") or "",
                "diffGroup": s.get("diffGroup") or "",
            }
        del raw
        return stage_map, True
    except Exception as exc:
        print(f"[警告] 读取 {path} 失败，将改用任务文字解析关卡号：{exc}")
        return {}, False


def _extract_stage_info(stage_id: str, desc: str, stage_map: dict) -> dict:
    st = stage_map.get(stage_id) or {}
    m_code = STAGE_CODE_RE.search(desc or "")
    fallback_code = m_code.group(1).upper() if m_code else stage_id

    m_ev = STAGE_EVENT_RE.search(desc or "")
    event_label = ""
    if m_ev:
        kind = m_ev.group(1)
        detail = m_ev.group(2).strip()
        kind_tc = {
            "主题曲": "主题曲",
            "插曲": "插曲",
            "别传": "别传",
            "剿灭": "剿灭",
        }.get(kind, kind)
        event_label = f"{kind_tc}·{detail}" if detail else kind_tc

    code = st.get("code") or fallback_code
    name = st.get("name") or ""
    ap_cost = st.get("apCost")
    if ap_cost is not None:
        try:
            ap_cost = int(ap_cost)
        except (TypeError, ValueError):
            ap_cost = None

    stage_type = st.get("stageType") or ""
    stage_type_label = STAGE_TYPE_TC.get(stage_type, "")
    if not stage_type_label:
        if stage_id.startswith("main_"):
            stage_type_label = "主线"
        elif stage_id.startswith("sub_"):
            stage_type_label = "主线支线"
        elif event_label:
            stage_type_label = event_label.split("·")[0]

    has_normal_env = bool(NORMAL_ENV_RE.search(desc or ""))

    return {
        "stageId": stage_id,
        "code": code,
        "name": name,
        "apCost": ap_cost,
        "stageType": stage_type,
        "stageTypeLabel": stage_type_label,
        "eventLabel": event_label,
        "hasNormalEnv": has_normal_env,
        "source": "stage_table" if st else "fallback_desc",
    }


def _parse_int_safe(val) -> Optional[int]:
    try:
        return int(val)
    except (TypeError, ValueError):
        return None


def parse_mission_constraints(mission: dict) -> dict:
    """解析单条模组任务的结构化条件与显示标签。"""
    tpl = mission.get("template") or ""
    desc = mission.get("desc") or ""
    params = [str(p) for p in (mission.get("paramList") or [])]

    non_support = "非助战" in desc
    includes_support_cap = "包含助战" in desc
    require_support = any(kw in desc for kw in ("需助战", "必须使用助战", "必须编入助战", "使用助战干员"))
    ban_support = any(kw in desc for kw in ("禁用助战", "禁止助战", "不使用助战", "不可使用助战"))

    solo_only = False
    max_total = None
    max_other = None
    max_deploy_other = None
    forbid_other_profs = []
    allow_other_profs = []
    allow_other_pos = None
    allow_other_star = None

    first_deploy = tpl in ("EquipmentDeployOneNoEvac", "EquipmentDeployCharOrder")
    no_retreat = tpl == "EquipmentDeployOneNoEvac"
    no_any_dead = tpl == "EquipmentSquadNoAnyDead"

    if tpl == "EquipmentSquadProEx" and len(params) >= 4:
        for p in params[3].split(";"):
            p = p.strip().upper()
            if p and p not in forbid_other_profs:
                forbid_other_profs.append(p)

    elif tpl in ("EquipmentSquadPro", "EquipmentSquadProStage"):
        raw_spec = params[3] if tpl == "EquipmentSquadPro" and len(params) >= 4 else (
            params[2] if tpl == "EquipmentSquadProStage" and len(params) >= 3 else ""
        )
        min_cnt = None
        parsed_profs = []
        for seg in raw_spec.split(";"):
            parts = [x.strip() for x in seg.split(",")]
            if len(parts) == 2:
                cnt = _parse_int_safe(parts[0])
                prof = parts[1].upper()
                if cnt is not None:
                    min_cnt = cnt if min_cnt is None else min(min_cnt, cnt)
                if prof and prof not in parsed_profs:
                    parsed_profs.append(prof)
        if min_cnt == 0:
            # 例如深海色 2-4 的 "0,SNIPER" 实为“仅限本人 1 人单通”
            solo_only = True
            max_other = 0
            max_total = 1
        else:
            allow_other_profs = parsed_profs
            if min_cnt is not None and min_cnt < 12:
                max_other = min_cnt
                max_total = min_cnt + 1

    elif tpl == "EquipmentSquadPos" and len(params) >= 4:
        parts = [x.strip() for x in params[3].split(",")]
        if len(parts) == 2:
            cnt = _parse_int_safe(parts[0])
            pos = parts[1].upper()
            if cnt == 0:
                solo_only = True
                max_other = 0
                max_total = 1
            else:
                allow_other_pos = pos if pos in POSITION_TC else None
                if cnt is not None and cnt < 12:
                    max_other = cnt
                    max_total = cnt + 1

    elif tpl in ("EquipmentSquadStar", "EquipmentSquadStarStage"):
        raw_spec = params[3] if tpl == "EquipmentSquadStar" and len(params) >= 4 else (
            params[2] if tpl == "EquipmentSquadStarStage" and len(params) >= 3 else ""
        )
        parts = [x.strip() for x in raw_spec.split(",")]
        if len(parts) == 2:
            cnt = _parse_int_safe(parts[0])
            star = _parse_int_safe(parts[1])
            allow_other_star = star
            if cnt == 0:
                solo_only = True
                max_other = 0
                max_total = 1
            elif cnt is not None and cnt < 12:
                max_other = cnt
                max_total = cnt + 1

    elif tpl == "EquipmentSquadNum" and len(params) >= 4:
        cnt = _parse_int_safe(params[3])
        if cnt == 0:
            solo_only = True
            max_other = 0
            max_total = 1
        elif cnt is not None and cnt < 12:
            max_other = cnt
            max_total = cnt + 1

    elif tpl == "EquipmentStageDeployCntAndSpec" and len(params) >= 4:
        cnt = _parse_int_safe(params[3])
        if cnt is not None:
            max_deploy_other = cnt

    kill_templates = {
        "EquipmentCharKilledStage",
        "EquipmentEventStageMore",
        "EquipmentEventStageKill",
        "EquipmentCharKilled",
        "EquipmentEventTotal",
        "EquipmentBattleCharKilled",
        "EquipmentEventBattleMore",
        "EquipmentDeployCharAndKillCnt",
    }
    needs_kill = tpl in kill_templates or any(kw in desc for kw in ("歼灭", "击败", "击杀"))
    specific_enemy_kill = tpl == "EquipmentEventStageKill" or any("DEATHDETAIL" in p for p in params)

    skill_templates = {
        "EquipmentSkillCast",
        "EquipmentSkillCastStage",
        "EquipmentSkillCastBattle",
    }
    needs_skill = tpl in skill_templates or (
        tpl == "EquipmentEventStageMore" and any("SKILL" in p.upper() for p in params)
    )

    damage_templates = {
        "EquipmentDamageStage",
        "EquipmentDamageTotal",
        "EquipmentDamageTotalWithToken",
        "EquipmentBattleCharDamage",
        "EquipmentElementBurst",
        "EquipmentElementBurstStage",
        "EquipmentDamageTypeTotal",
        "EquipmentDamageTypeStage",
    }
    needs_damage = tpl in damage_templates

    deploy_templates = {
        "EquipmentDeployTotal",
        "EquipmentDeployStage",
        "EquipmentDeployCharAndKillCnt",
        "EquipmentStageDeployCntAndSpec",
    }
    needs_deploy_count = tpl in deploy_templates

    m_battle = BATTLE_CNT_RE.search(desc)
    battle_count = int(m_battle.group(1)) if m_battle else None

    tags = []
    if require_support:
        tags.append({"kind": "require_support", "label": "需助战", "severity": "hard"})
    if ban_support:
        tags.append({"kind": "ban_support", "label": "禁助战", "severity": "hard"})
    if solo_only:
        tags.append({"kind": "solo", "label": "单人限本人", "severity": "hard"})
    elif max_total is not None:
        sup_suffix = "（含助战）" if includes_support_cap else ""
        tags.append({"kind": "squad_size", "label": f"最多 {max_total} 人{sup_suffix}", "severity": "hard"})
    if max_deploy_other is not None:
        tags.append({"kind": "deploy_cap", "label": f"部署限本人+{max_deploy_other}人", "severity": "hard"})
    if forbid_other_profs:
        names = "／".join(PROFESSION_TC.get(p, p) for p in forbid_other_profs)
        tags.append({"kind": "forbid_prof", "label": f"禁其他{names}", "severity": "hard"})
    if allow_other_profs:
        names = "／".join(PROFESSION_TC.get(p, p) for p in allow_other_profs)
        tags.append({"kind": "allow_prof", "label": f"其他限{names}", "severity": "hard"})
    if allow_other_pos:
        tags.append({"kind": "allow_pos", "label": f"其他限{POSITION_TC.get(allow_other_pos, allow_other_pos)}", "severity": "hard"})
    if allow_other_star is not None:
        tags.append({"kind": "allow_star", "label": f"其他限 {allow_other_star}★", "severity": "hard"})
    if first_deploy:
        label = "首发且不撤退" if no_retreat else "第一位部署"
        tags.append({"kind": "first_deploy", "label": label, "severity": "hard"})
    if no_any_dead:
        tags.append({"kind": "no_dead", "label": "全员不倒", "severity": "warn"})
    if specific_enemy_kill:
        tags.append({"kind": "kill_specific", "label": "特定敌人击杀", "severity": "warn"})
    elif needs_kill:
        tags.append({"kind": "kill", "label": "击杀", "severity": "warn"})
    if needs_damage:
        tags.append({"kind": "damage", "label": "伤害／爆发", "severity": "warn"})
    if needs_skill:
        tags.append({"kind": "skill", "label": "开技", "severity": "warn"})
    if needs_deploy_count and max_deploy_other is None:
        tags.append({"kind": "deploy", "label": "部署／召唤", "severity": "warn"})
    if battle_count is not None:
        tags.append({"kind": "battle_cnt", "label": f"完成 {battle_count} 战", "severity": "info"})
    if non_support:
        tags.append({"kind": "non_support", "label": "非助战", "severity": "muted"})

    return {
        "template": tpl,
        "nonSupport": non_support,
        "includesSupportCap": includes_support_cap,
        "requireSupport": require_support,
        "banSupport": ban_support,
        "soloOnly": solo_only,
        "maxTotal": max_total,
        "maxOther": max_other,
        "maxDeployOther": max_deploy_other,
        "forbidOtherProfs": forbid_other_profs,
        "allowOtherProfs": allow_other_profs,
        "allowOtherPos": allow_other_pos,
        "allowOtherStar": allow_other_star,
        "firstDeploy": first_deploy,
        "noRetreat": no_retreat,
        "noAnyDead": no_any_dead,
        "needsKill": needs_kill,
        "specificEnemyKill": specific_enemy_kill,
        "needsSkill": needs_skill,
        "needsDamage": needs_damage,
        "needsDeployCount": needs_deploy_count,
        "battleCount": battle_count,
        "tags": tags,
    }


def build_missions_data(
    uniequip_table: dict,
    char_table: dict,
    my_chars: dict,
    op_map: dict,
    stage_table_path: str = "data/stage_table.json",
) -> dict:
    """构建模组任务同关聚合所需的轻量数据，排除已解锁（level >= 1）模组。"""
    stage_map, has_stage_table = load_stage_map(stage_table_path)
    equip_dict = uniequip_table.get("equipDict") or {}
    mission_list = uniequip_table.get("missionList") or {}

    # 提取官方模组更新批次内顺序，作为同批次更新时间相同时的稳定次级排序
    track_order_map = {}
    t_idx = 0
    for batch in uniequip_table.get("equipTrackDict") or []:
        for entry in (batch.get("trackList") or []):
            eid = entry.get("equipId")
            if eid and eid not in track_order_map:
                track_order_map[eid] = t_idx
                t_idx += 1

    stats = {
        "totalMissionModules": 0,
        "unlocked": 0,
        "locked": 0,
        "ready": 0,
        "underLevel": 0,
        "unowned": 0,
        "stageCount": 0,
    }
    stage_meta = {}
    modules = []

    for equip_id, edata in equip_dict.items():
        if edata.get("type") != "ADVANCED" or not edata.get("hasUnlockMission"):
            continue
        m_ids = edata.get("missionList") or []
        if not m_ids:
            continue

        stats["totalMissionModules"] += 1

        base_char_id = edata.get("charId") or ""
        tmpl_id = edata.get("tmplId")
        display_char_id = tmpl_id or base_char_id

        cur_base = my_chars.get(base_char_id)
        cur_tmpl = my_chars.get(tmpl_id) if tmpl_id else None

        # 检查模组等级时同时比对本体与升变形态（确保阿米娅升变模组皆能正确排除）
        equip_lv = 0
        for rec in (cur_base, cur_tmpl):
            if not rec:
                continue
            for eq_entry in rec.get("equips") or []:
                if eq_entry.get("id") == equip_id:
                    equip_lv = max(equip_lv, int(eq_entry.get("level") or 0))

        if equip_lv >= 1:
            stats["unlocked"] += 1
            continue

        stats["locked"] += 1

        base_cdata = char_table.get(base_char_id) or {}
        if tmpl_id and tmpl_id in AMIYA_ALT_META:
            meta = AMIYA_ALT_META[tmpl_id]
            op_name = meta["name"]
            profession = meta["profession"]
            position = meta["position"]
            star = meta["star"]
        else:
            op_info = op_map.get(display_char_id)
            op_name = op_info["name"] if op_info else (base_cdata.get("name") or display_char_id)
            profession = base_cdata.get("profession") or ""
            position = base_cdata.get("position") or ""
            star = op_info["star"] if op_info else _parse_rarity_star(base_cdata.get("rarity", "TIER_1"))

        owned = cur_base is not None
        cur_evolve = int(cur_base.get("evolvePhase") or 0) if cur_base else 0
        cur_level = int(cur_base.get("level") or 1) if cur_base else 1
        unlock_evolve = EVOLVE_MAP.get(edata.get("unlockEvolvePhase", "PHASE_2"), 2)
        unlock_level = int(edata.get("unlockLevel") or 1)
        unlock_favor_1 = int((edata.get("unlockFavors") or {}).get("1") or 0)

        if not owned:
            readiness = "unowned"
            readiness_note = "未拥有"
            stats["unowned"] += 1
        elif cur_evolve < unlock_evolve or (cur_evolve == unlock_evolve and cur_level < unlock_level):
            readiness = "under_level"
            readiness_note = f"现精{cur_evolve} Lv.{cur_level} → 需精{unlock_evolve} Lv.{unlock_level}"
            stats["underLevel"] += 1
        else:
            readiness = "ready"
            readiness_note = f"精{cur_evolve} Lv.{cur_level}（已达标）"
            stats["ready"] += 1

        stage_mission = None
        generic_mission = None
        for mid in m_ids:
            m = mission_list.get(mid)
            if not m:
                continue
            parsed = {
                "id": m.get("uniEquipMissionId") or mid,
                "sort": int(m.get("uniEquipMissionSort") or 0),
                "desc": m.get("desc") or "",
                "jumpStageId": m.get("jumpStageId"),
                "constraints": parse_mission_constraints(m),
            }
            if parsed["jumpStageId"]:
                stage_mission = parsed
            else:
                generic_mission = parsed

        if stage_mission:
            sid = stage_mission["jumpStageId"]
            if sid not in stage_meta:
                stage_meta[sid] = _extract_stage_info(sid, stage_mission["desc"], stage_map)

        modules.append({
            "equipId": equip_id,
            "equipName": edata.get("uniEquipName") or equip_id,
            "equipCode": (edata.get("typeName2") or "").upper(),
            "typeName1": (edata.get("typeName1") or "").upper(),
            "charId": display_char_id,
            "baseCharId": base_char_id,
            "opName": op_name,
            "star": star,
            "profession": profession,
            "professionName": PROFESSION_TC.get(profession, profession),
            "position": position,
            "positionName": POSITION_TC.get(position, position),
            "owned": owned,
            "curEvolve": cur_evolve,
            "curLevel": cur_level,
            "unlockEvolve": unlock_evolve,
            "unlockLevel": unlock_level,
            "unlockFavorLv1": unlock_favor_1,
            "getTime": int(edata.get("uniEquipGetTime") or 0),
            "charEquipOrder": int(edata.get("charEquipOrder") or 0),
            "trackOrder": track_order_map.get(equip_id, 999999),
            "readiness": readiness,
            "readinessNote": readiness_note,
            "stageMission": stage_mission,
            "genericMission": generic_mission,
        })

    # 让 stage_map 随函数结束立即释放
    del stage_map

    stats["stageCount"] = len(stage_meta)
    modules.sort(key=lambda m: (-m["star"], m["opName"], m["equipCode"]))

    return {
        "hasStageTable": has_stage_table,
        "stats": stats,
        "stageMeta": stage_meta,
        "modules": modules,
    }
