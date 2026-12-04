#!/usr/bin/env bash
# 올해 자료를 받아 기준 분포와 비교하고 풍속계 건강도까지 다시 계산한다.
# 사용법: ./update_recent.sh [지점번호]   (기본 159 부산)
set -euo pipefail
cd "$(dirname "$0")"
STN="${1:-${KMA_STN:-159}}"
PY="${PYTHON:-python}"

echo "[1/5] 올해 자료 받기"
"$PY" collector/fetch_recent.py "$STN"
echo "[2/5] DB에 넣기"
"$PY" collector/load_asos_to_db.py "data/raw/asos_hourly_${STN}_recent.txt"
echo "[3/5] 결측 정리(R1~R6)"
"$PY" collector/clean_asos.py
echo "[4/5] 기준 분포와 비교"
"$PY" analysis/recent_compare.py "$STN"
echo "[5/5] 풍속계 건강도"
"$PY" analysis/sensor_health.py "$STN"
echo "완료: 대시보드(http://127.0.0.1:8000)에서 '최근 자료 비교'를 확인하세요."
