import hashlib
import hmac
import json
import os
import time
import requests

# ==========================================
# 请将你在森空岛 Console 打印出来的 cred 贴在这里
# 注意：不要把这串字符上传到 GitHub 或分享给别人
# ==========================================
CRED = "贴在这里"

BASE_URL = "https://zonai.skland.com"
USER_AGENT = "Skland/1.0.1 (com.hypergryph.skland; build:100001014; Android 31; ) Okhttp/4.11.0"


def get_token(cred: str) -> str:
    """用 cred 换取计算签名用的临时 token"""
    url = f"{BASE_URL}/api/v1/auth/refresh"
    headers = {
        "cred": cred,
        "User-Agent": USER_AGENT,
    }
    resp = requests.get(url, headers=headers, timeout=15)
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"获取 token 失败，请检查 cred 是否正确或过期：{data}")
    return data["data"]["token"]


def get_signed_headers(cred: str, token: str, path: str, query: str = "") -> dict:
    """依照森空岛规则生成带 sign 的请求标头"""
    timestamp = str(int(time.time()))
    header_ca = {
        "platform": "1",
        "timestamp": timestamp,
        "dId": "",
        "vName": "1.0.0",
    }
    header_ca_str = json.dumps(header_ca, separators=(",", ":"))
    
    # 签名原文：路径 + 查询参数 + 时间戳 + 压缩后的 header_ca JSON
    sign_str = f"{path}{query}{timestamp}{header_ca_str}"
    hmac_hex = hmac.new(
        token.encode("utf-8"),
        sign_str.encode("utf-8"),
        hashlib.sha256
    ).hexdigest()
    sign = hashlib.md5(hmac_hex.encode("utf-8")).hexdigest()

    return {
        "cred": cred,
        "sign": sign,
        "User-Agent": USER_AGENT,
        **header_ca,
    }


def get_arknights_uid(cred: str, token: str) -> str:
    """查询账号绑定的明日方舟 UID"""
    path = "/api/v1/game/player/binding"
    headers = get_signed_headers(cred, token, path)
    resp = requests.get(f"{BASE_URL}{path}", headers=headers, timeout=15)
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"获取绑定清单失败：{data}")

    for app in data["data"]["list"]:
        if app.get("appCode") == "arknights":
            binding_list = app.get("bindingList", [])
            if binding_list:
                # 优先取默认绑定账号，没有就取第一个
                uid = app.get("defaultUid") or binding_list[0]["uid"]
                return str(uid)

    raise RuntimeError("找不到绑定的明日方舟账号，请确认森空岛已绑定游戏角色。")


def fetch_cultivate_data(cred: str, token: str, uid: str) -> dict:
    """拉取养成计算器数据（包含所有干员练度与实时仓库材料）"""
    path = "/api/v1/game/cultivate/player"
    query = f"uid={uid}"
    headers = get_signed_headers(cred, token, path, query)
    resp = requests.get(f"{BASE_URL}{path}?{query}", headers=headers, timeout=15)
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"获取养成数据失败：{data}")
    return data


def main():
    if not CRED or "贴在这里" in CRED or "貼在這裡" in CRED:
        print("错误：请先在程序第 12 行填入你的 CRED！")
        return

    print("1. 正在用 cred 换取 token...")
    token = get_token(CRED)

    print("2. 正在查询明日方舟 UID...")
    uid = get_arknights_uid(CRED, token)
    print(f"   找到 UID：{uid}")

    print("3. 正在拉取干员练度与仓库材料...")
    cultivate_data = fetch_cultivate_data(CRED, token, uid)

    os.makedirs("data", exist_ok=True)
    output_path = os.path.join("data", "my_account.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(cultivate_data, f, ensure_ascii=False, indent=2)

    chars_count = len(cultivate_data.get("data", {}).get("characters", []))
    items_count = len(cultivate_data.get("data", {}).get("items", []))
    print(f"完成！已保存至 {output_path}")
    print(f"共抓取到 {chars_count} 名干员练度数据、{items_count} 种仓库材料。")


if __name__ == "__main__":
    main()