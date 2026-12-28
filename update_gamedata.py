import json
import os
import requests

# Kengxxiao/ArknightsGameData 簡中服原始檔路徑
BASE_URL = "https://raw.githubusercontent.com/Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/excel"

FILES = [
    "character_table.json",
    "item_table.json",
    "uniequip_table.json",
    "building_data.json",
    "gamedata_const.json",
    "stage_table.json",
]

DATA_DIR = "data"


def download_and_verify(filename: str) -> bool:
    url = f"{BASE_URL}/{filename}"
    target_path = os.path.join(DATA_DIR, filename)
    temp_path = target_path + ".tmp"

    print(f"正在下載 {filename} ...", end=" ", flush=True)
    try:
        with requests.get(url, stream=True, timeout=60) as resp:
            resp.raise_for_status()
            total_bytes = 0
            with open(temp_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 64):
                    if chunk:
                        f.write(chunk)
                        total_bytes += len(chunk)

        # 驗證下載下來的是完整 JSON，避免網路中斷蓋壞舊檔
        with open(temp_path, "r", encoding="utf-8") as f:
            json.load(f)

        # 驗證通過，安全覆蓋正式檔
        os.replace(temp_path, target_path)
        size_mb = total_bytes / (1024 * 1024)
        print(f"完成！({size_mb:.2f} MB)")
        return True

    except Exception as e:
        print(f"失敗：{e}")
        if os.path.exists(temp_path):
            os.remove(temp_path)
        return False


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    print("==========================================")
    print("  開始從 GitHub 更新明日方舟遊戲規則檔")
    print("==========================================\n")

    success_cnt = 0
    for fname in FILES:
        if download_and_verify(fname):
            success_cnt += 1

    print("\n==========================================")
    if success_cnt == len(FILES):
        print(f"全部 {success_cnt} 個檔案更新完成！重開 app.py 就會套用新版本資料。")
    else:
        print(f"更新結束：成功 {success_cnt}/{len(FILES)} 個，失敗的檔案已保留舊版未覆蓋。")
    print("==========================================")


if __name__ == "__main__":
    main()