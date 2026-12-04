"""KMA 이상 패턴 조회 API. 분석 결과(data/kma.db)를 읽기 전용으로 제공한다.

실행(저장소 최상위에서): uvicorn app.main:app --host 127.0.0.1 --port 8000
DB 위치는 공통 모듈 kmacore.asos (환경변수 KMA_DB로 바꿀 수 있음).
"""
import sqlite3
import sys
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from kmacore import asos, stations  # noqa: E402

WEB_DIR = ROOT / "web"
KMACORE_WEB = ROOT / "kmacore" / "web"
DATE_PATTERN = r"^\d{4}-\d{2}-\d{2}$"
ELEMENTS = {"TA_mean", "TA_max", "TA_min", "HM_mean", "WS_mean", "PS_mean"}
CATEGORIES = {"기상 이상", "관측 의심", "저풍속(정상 범위)", "정상"}
# 화면 보안 헤더: 다른 사이트에 끼워 넣기·외부 스크립트 실행 차단 (그래프 라이브러리도 이 서버에서 줌)
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                                "img-src 'self' data:; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"),
}

app = FastAPI(title="KMA Anomaly", description="기상청 관측자료 이상 패턴 탐지")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    resp = await call_next(request)
    for k, v in SECURITY_HEADERS.items():
        resp.headers.setdefault(k, v)
    return resp


def query(sql, params=()):
    """DB를 읽기 전용으로 열어 조회한 뒤 dict 목록으로 돌려준다."""
    if not asos.db_path().exists():
        raise HTTPException(503, "DB 파일이 없습니다. collector 스크립트를 먼저 실행하세요.")
    with asos.connect(readonly=True) as conn:
        conn.row_factory = sqlite3.Row
        try:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]
        except sqlite3.OperationalError:
            raise HTTPException(503, "분석 결과가 없습니다. analysis 스크립트를 먼저 실행하세요.")


def station_or_default(stn):
    """stn을 주지 않으면 분석 결과가 있는 첫 지점."""
    if stn is not None:
        return stn
    rows = query("SELECT DISTINCT STN FROM anomaly_daily ORDER BY STN LIMIT 1")
    return rows[0]["STN"] if rows else asos.default_station()


@app.get("/", include_in_schema=False)
def index():
    return FileResponse(WEB_DIR / "index.html")


@app.get("/app.js", include_in_schema=False)
def app_js():
    return FileResponse(WEB_DIR / "app.js", media_type="application/javascript")


@app.get("/kmacore/{name}", include_in_schema=False)
def kmacore_web(name: str):
    """공통 화면 파일(common.css, chart.umd.js)만 줌 — 이름을 정해 두어 다른 파일은 열 수 없음."""
    if name not in ("common.css", "chart.umd.js"):
        raise HTTPException(404)
    return FileResponse(KMACORE_WEB / name)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/stations")
def station_list():
    names = stations.load()
    return [{"stn": r["STN"], "name": stations.name_of(r["STN"], names)}
            for r in query("SELECT DISTINCT STN FROM anomaly_daily ORDER BY STN")]


@app.get("/api/summary")
def summary(stn: Optional[int] = Query(None, description="지점번호(빼면 첫 지점)")):
    stn = station_or_default(stn)
    return {
        "stn": stn,
        "name": stations.name_of(stn),
        "period": query("SELECT MIN(date) AS start, MAX(date) AS end FROM anomaly_daily WHERE STN = ?", (stn,))[0],
        "categories": query(
            "SELECT category, COUNT(*) AS n FROM anomaly_daily WHERE STN = ? GROUP BY category ORDER BY n DESC", (stn,)),
        "sensor_alert_days": query(
            "SELECT COUNT(*) AS n FROM sensor_health_daily WHERE STN = ? AND alert = 1", (stn,))[0]["n"],
    }


@app.get("/api/anomalies")
def anomalies(
    stn: Optional[int] = Query(None, description="지점번호(빼면 첫 지점)"),
    start: Optional[str] = Query(None, pattern=DATE_PATTERN, description="시작일 YYYY-MM-DD"),
    end: Optional[str] = Query(None, pattern=DATE_PATTERN, description="종료일 YYYY-MM-DD"),
    element: Optional[str] = Query(None, description="TA_mean, TA_max, TA_min, HM_mean, WS_mean, PS_mean"),
    category: str = Query("기상 이상", description="기상 이상, 관측 의심, 저풍속(정상 범위), 정상"),
    limit: int = Query(100, ge=1, le=1000),
):
    if element and element not in ELEMENTS:
        raise HTTPException(422, f"element는 {sorted(ELEMENTS)} 중 하나여야 합니다.")
    if category not in CATEGORIES:
        raise HTTPException(422, f"category는 {sorted(CATEGORIES)} 중 하나여야 합니다.")
    sql = ("SELECT date, element, value, median, z, pct, category, ws_suspect_hours "
           "FROM anomaly_daily WHERE STN = ? AND category = ?")
    params = [station_or_default(stn), category]
    if start:
        sql += " AND date >= ?"
        params.append(start)
    if end:
        sql += " AND date <= ?"
        params.append(end)
    if element:
        sql += " AND element = ?"
        params.append(element)
    sql += " ORDER BY ABS(z) DESC LIMIT ?"
    params.append(limit)
    return query(sql, params)


@app.get("/api/anomalies/{date}")
def anomalies_of_day(date: str, stn: Optional[int] = Query(None)):
    if len(date) != 10:
        raise HTTPException(422, "날짜는 YYYY-MM-DD 형식이어야 합니다.")
    stn = station_or_default(stn)
    sql = ("SELECT date, element, value, median, z, pct, category, ws_suspect_hours "
           "FROM {t} WHERE STN = ? AND date = ? ORDER BY element")
    rows = query(sql.format(t="anomaly_daily"), (stn, date))
    if not rows and query("SELECT name FROM sqlite_master WHERE type='table' AND name='anomaly_recent'"):
        rows = query(sql.format(t="anomaly_recent"), (stn, date))      # 올해 날짜는 최근 자료 비교 결과에서
    if not rows:
        raise HTTPException(404, f"{date} 자료가 없습니다. (유효 시간이 부족한 날은 제외됩니다)")
    return rows


@app.get("/api/sensor-health")
def sensor_health(
    stn: Optional[int] = Query(None),
    start: Optional[str] = Query(None, pattern=DATE_PATTERN),
    end: Optional[str] = Query(None, pattern=DATE_PATTERN),
    only_alert: bool = Query(False, description="센서 이상 징후 판정일만 보기"),
    limit: int = Query(366, ge=1, le=5000),
):
    sql = ("SELECT date, zero_ratio_7d, mean_ws_7d, over_limit, alert "
           "FROM sensor_health_daily WHERE STN = ?")
    params = [station_or_default(stn)]
    if start:
        sql += " AND date >= ?"
        params.append(start)
    if end:
        sql += " AND date <= ?"
        params.append(end)
    if only_alert:
        sql += " AND alert = 1"
    sql += " ORDER BY date LIMIT ?"
    params.append(limit)
    return query(sql, params)


@app.get("/api/recent")
def recent(stn: Optional[int] = Query(None),
           days: int = Query(30, ge=1, le=366, description="최근 며칠을 볼지(가장 최근 자료일 기준)")):
    """올해 자료를 기준 분포(2015~2025)와 비교한 요소별 점수. analysis/recent_compare.py 결과."""
    if not query("SELECT name FROM sqlite_master WHERE type='table' AND name='anomaly_recent'"):
        raise HTTPException(503, "최근 자료가 없습니다. ./update_recent.sh 를 먼저 실행하세요.")
    stn = station_or_default(stn)
    info = query("SELECT MIN(date) AS start, MAX(date) AS latest, MAX(baseline) AS baseline "
                 "FROM anomaly_recent WHERE STN = ?", (stn,))[0]
    if not info["latest"]:
        raise HTTPException(503, "이 지점의 최근 자료 비교 결과가 없습니다. ./update_recent.sh 를 실행하세요.")
    rows = query(
        "SELECT date, element, value, median, z, pct, category FROM anomaly_recent "
        "WHERE STN = ? AND date > date(?, ?) ORDER BY date DESC, element",
        (stn, info["latest"], f"-{days} days"))
    first = rows[-1]["date"] if rows else info["latest"]
    return {"start": first, "latest": info["latest"], "baseline": info["baseline"], "rows": rows}
