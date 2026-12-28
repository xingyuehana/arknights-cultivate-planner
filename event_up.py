import json
import os
import re
import time
from collections import defaultdict

VALID_OCC_PERCENTS = {"ALWAYS", "ALMOST", "USUAL"}
SS_OR_MINI_RE = re.compile(r"^act\d+(side|mini)$")


def extract_event_t3_drops(item_table: dict, stage_table_path: str = "data/stage_table.json") -> dict:
    """从 stage_table.json（优先）与 item_table.json 提取常规 SS/故事集的 T3 蓝材料掉落映射。
    仅保留轻量化 {actId: [itemId, ...]}，不将整份 stage_table.json 留在内存中。
    """
    t3_ids = {
        iid for iid, idata in item_table.items()
        if str(idata.get("rarity", "")) == "TIER_3"
        and str(idata.get("classifyType", "")) == "MATERIAL"
        and not iid.startswith("32")  # 排除芯片
    }

    drops_by_act = defaultdict(dict)  # actId -> {itemId: stageId}

    if os.path.exists(stage_table_path):
        try:
            with open(stage_table_path, "r", encoding="utf-8") as f:
                raw = json.load(f)
            stages = raw.get("stages") or {}
            for sid, s in stages.items():
                if not isinstance(s, dict):
                    continue
                prefix = sid.split("_", 1)[0]
                if not SS_OR_MINI_RE.match(prefix):
                    continue
                rewards = ((s.get("stageDropInfo") or {}).get("displayDetailRewards")) or []
                for rw in rewards:
                    if (
                        rw.get("dropType") == "NORMAL"
                        and rw.get("type") == "MATERIAL"
                        and rw.get("occPercent") in VALID_OCC_PERCENTS
                    ):
                        iid = rw.get("id")
                        if iid in t3_ids and iid not in drops_by_act[prefix]:
                            drops_by_act[prefix][iid] = sid
            del raw
        except Exception as exc:
            print(f"[警告] 提取 {stage_table_path} 活动掉落失败，将回退至 item_table：{exc}")

    # 兜底：若 stage_table 缺失或某活动未匹配到，则补充 item_table.stageDropList
    for iid in t3_ids:
        for d in (item_table.get(iid, {}).get("stageDropList") or []):
            sid = str(d.get("stageId") or "")
            prefix = sid.split("_", 1)[0]
            if not SS_OR_MINI_RE.match(prefix):
                continue
            if d.get("occPer") in VALID_OCC_PERCENTS and iid not in drops_by_act[prefix]:
                drops_by_act[prefix][iid] = sid

    # 按掉落关卡号排序，保证 3 格顺序稳定
    result = {}
    for act_id, imap in drops_by_act.items():
        ordered = [iid for iid, _ in sorted(imap.items(), key=lambda kv: kv[1])]
        if ordered:
            result[act_id] = ordered
    return result


def detect_current_event_up(
    item_table: dict,
    event_t3_drops: dict,
    activity_table_path: str = "data/activity_table.json",
    now_ts: int = None,
) -> dict:
    """按当前时间窗识别进行中的常规 SideStory（3 UP）或故事集（2 UP）。"""
    if not os.path.exists(activity_table_path):
        return {
            "ok": False,
            "status": "missing_table",
            "items": [],
            "message": "尚未找到 data/activity_table.json，请先运行「更新游戏资料.bat」后再试。",
        }

    now = int(time.time()) if now_ts is None else int(now_ts)
    candidates = []

    try:
        with open(activity_table_path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        basic_info = raw.get("basicInfo") or {}
        for act_id, info in basic_info.items():
            if not isinstance(info, dict):
                continue
            if not SS_OR_MINI_RE.match(act_id):
                continue
            display_type = str(info.get("displayType") or "").upper()
            if display_type and display_type not in ("SIDESTORY", "MINISTORY", "BRANCHLINE"):
                continue
            start_t = int(info.get("startTime") or 0)
            end_t = int(info.get("endTime") or 0)
            if not (start_t <= now <= end_t):
                continue

            drop_ids = event_t3_drops.get(act_id) or []
            if len(drop_ids) < 2:
                # 例如无常规掉落的特殊活动，优雅跳过
                continue

            kind = "ss" if act_id.endswith("side") else "mini"
            candidates.append({
                "activityId": act_id,
                "activityName": info.get("name") or act_id,
                "kind": kind,
                "isReplicate": bool(info.get("isReplicate", False)),
                "startTime": start_t,
                "endTime": end_t,
                "items": drop_ids[:3] if kind == "ss" else drop_ids[:2],
            })
        del raw
    except Exception as exc:
        return {
            "ok": False,
            "status": "error",
            "items": [],
            "message": f"读取 activity_table.json 失败：{exc}，已保留现有选择。",
        }

    if not candidates:
        return {
            "ok": True,
            "status": "none",
            "items": [],
            "message": "当前无进行中的常规 SS / 故事集活动，已保留现有选择，可手动调整。",
        }

    # 优先常规 SS（3 种 UP），再按最新开始时间排序
    candidates.sort(key=lambda c: (1 if c["kind"] == "ss" and len(c["items"]) == 3 else 0, c["startTime"]), reverse=True)
    picked = candidates[0]
    names = [item_table.get(iid, {}).get("name", iid) for iid in picked["items"]]

    if picked["kind"] == "ss" and len(picked["items"]) == 3:
        msg = f"已同步《{picked['activityName']}》的 UP 材料（{' / '.join(names)}）"
        status = "matched_ss"
    else:
        msg = f"已同步《{picked['activityName']}》（故事集仅 {len(picked['items'])} 种 UP，第 3 格已保留）"
        status = "matched_mini"

    return {
        "ok": True,
        "status": status,
        "activityId": picked["activityId"],
        "activityName": picked["activityName"],
        "kind": picked["kind"],
        "isReplicate": picked["isReplicate"],
        "endTime": picked["endTime"],
        "items": picked["items"],
        "itemNames": names,
        "message": msg,
    }
