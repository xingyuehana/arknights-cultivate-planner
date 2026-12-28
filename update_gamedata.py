import json
import os
import requests

# Kengxxiao/ArknightsGameData 国服（简中）原始文件路径
BASE_URL = "https://raw.githubusercontent.com/Kengxxiao/ArknightsGameData/master/zh_CN/gamedata/excel"

FILES = [
    "character_table.json",
    "item_table.json",
    "uniequip_table.json",
    "building_data.json",
    "gamedata_const.json",
    "stage_table.json",
    "activity_table.json",
]

DATA_DIR = "data"


def download_and_verify(filename: str) -> bool:
    url = f"{BASE_URL}/{filename}"
    target_path = os.path.join(DATA_DIR, filename)
    temp_path = target_path + ".tmp"

    print(f"正在下载 {filename} ...", end=" ", flush=True)
    try:
        with requests.get(url, stream=True, timeout=60) as resp:
            resp.raise_for_status()
            total_bytes = 0
            with open(temp_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=1024 * 64):
                    if chunk:
                        f.write(chunk)
                        total_bytes += len(chunk)

        # 验证下载下来的文件是完整 JSON，避免网络中断覆盖损坏旧文件
        with open(temp_path, "r", encoding="utf-8") as f:
            json.load(f)

        # 验证通过，安全覆盖正式文件
        os.replace(temp_path, target_path)
        size_mb = total_bytes / (1024 * 1024)
        print(f"完成！({size_mb:.2f} MB)")
        return True

    except Exception as e:
        print(f"失败：{e}")
        if os.path.exists(temp_path):
            os.remove(temp_path)
        return False


def main():
    os.makedirs(DATA_DIR, exist_ok=True)
    print("==========================================")
    print("  开始从 GitHub 更新明日方舟游戏规则文件")
    print("==========================================\n")

    success_cnt = 0
    for fname in FILES:
        if download_and_verify(fname):
            success_cnt += 1

    print("\n==========================================")
    if success_cnt == len(FILES):
        print(f"全部 {success_cnt} 个文件更新完成！重启 app.py 就会应用新版本数据。")
    else:
        print(f"更新结束：成功 {success_cnt}/{len(FILES)} 个，失败的文件已保留旧版未覆盖。")
    print("==========================================")


if __name__ == "__main__":
    main()