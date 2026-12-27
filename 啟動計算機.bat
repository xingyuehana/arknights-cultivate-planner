@echo off
chcp 65001 >nul
echo [1/2] 正在同步森空島最新倉庫與練度...
python fetch_skland.py
echo [2/2] 正在啟動材料計算機並開啟瀏覽器...
start http://127.0.0.1:5000
python app.py
pause