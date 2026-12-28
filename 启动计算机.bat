@echo off
chcp 65001 >nul
echo [1/2] 正在同步森空岛最新仓库与练度...
python fetch_skland.py
echo [2/2] 正在启动材料计算器并打开浏览器...
start http://127.0.0.1:5000
python app.py
pause