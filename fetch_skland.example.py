import hashlib
import hmac
import json
import os
import time
import requests

# ==========================================
# 請將你在森空島 Console 印出來的 cred 貼在這裡
# 注意：不要把這串字上傳到 GitHub 或分享給別人
# ==========================================
CRED = "貼在這裡"

BASE_URL = "https://zonai.skland.com"
USER_AGENT = "Skland/1.0.1 (com.hypergryph.skland; build:100001014; Android 31; ) Okhttp/4.11.0"


def get_token(cred: str) -> str:
    """用 cred 換取計算簽名用的臨時 token"""
    url = f"{BASE_URL}/api/v1/auth/refresh"
    headers = {
        "cred": cred,
        "User-Agent": USER_AGENT,
    }
    resp = requests.get(url, headers=headers, timeout=15)
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"取得 token 失敗，請檢查 cred 是否正確或過期：{data}")
    return data["data"]["token"]


def get_signed_headers(cred: str, token: str, path: str, query: str = "") -> dict:
    """依照森空島規則產生帶 sign 的請求標頭"""
    timestamp = str(int(time.time()))
    header_ca = {
        "platform": "1",
        "timestamp": timestamp,
        "dId": "",
        "vName": "1.0.0",
    }
    header_ca_str = json.dumps(header_ca, separators=(",", ":"))
    
    # 簽名原文：路徑 + 查詢參數 + 時間戳 + 壓縮後的 header_ca JSON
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
    """查詢帳號綁定的明日方舟 UID"""
    path = "/api/v1/game/player/binding"
    headers = get_signed_headers(cred, token, path)
    resp = requests.get(f"{BASE_URL}{path}", headers=headers, timeout=15)
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"取得綁定清單失敗：{data}")

    for app in data["data"]["list"]:
        if app.get("appCode") == "arknights":
            binding_list = app.get("bindingList", [])
            if binding_list:
                # 優先取預設綁定帳號，沒有就取第一個
                uid = app.get("defaultUid") or binding_list[0]["uid"]
                return str(uid)

    raise RuntimeError("找不到綁定的明日方舟帳號，請確認森空島已綁定遊戲角色。")


def fetch_cultivate_data(cred: str, token: str, uid: str) -> dict:
    """拉取養成計算器資料（包含所有幹員練度與即時倉庫材料）"""
    path = "/api/v1/game/cultivate/player"
    query = f"uid={uid}"
    headers = get_signed_headers(cred, token, path, query)
    resp = requests.get(f"{BASE_URL}{path}?{query}", headers=headers, timeout=15)
    data = resp.json()
    if data.get("code") != 0:
        raise RuntimeError(f"取得養成資料失敗：{data}")
    return data


def main():
    if not CRED or "貼在這裡" in CRED:
        print("錯誤：請先在程式第 11 行填入你的 CRED！")
        return

    print("1. 正在用 cred 換取 token...")
    token = get_token(CRED)

    print("2. 正在查詢明日方舟 UID...")
    uid = get_arknights_uid(CRED, token)
    print(f"   找到 UID：{uid}")

    print("3. 正在拉取幹員練度與倉庫材料...")
    cultivate_data = fetch_cultivate_data(CRED, token, uid)

    os.makedirs("data", exist_ok=True)
    output_path = os.path.join("data", "my_account.json")
    with open(output_path, "w", encoding="utf-8") as f:
        json.dump(cultivate_data, f, ensure_ascii=False, indent=2)

    chars_count = len(cultivate_data.get("data", {}).get("characters", []))
    items_count = len(cultivate_data.get("data", {}).get("items", []))
    print(f"完成！已儲存至 {output_path}")
    print(f"共抓到 {chars_count} 名幹員練度資料、{items_count} 種倉庫材料。")


if __name__ == "__main__":
    main()