"""일 단위 이상탐지: 같은 날짜 앞뒤 7일, 다른 해들의 분포(중앙값·MAD)와 비교한다.

사용법: python analysis/anomaly_daily.py [지점번호]   (빼면 .env의 KMA_STN, 없으면 159)
"""
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from kmacore import asos  # noqa: E402

STN = asos.default_station()
WINDOW = 7             # 같은 날짜 앞뒤 며칠을 기준 구간으로 쓸지
MIN_VALID_HOURS = 20   # 하루 중 유효 시간이 이보다 적으면 그날은 제외
MIN_BASE = 30          # 기준 표본이 이보다 적으면 점수를 내지 않음
Z_LIMIT = 3.0          # |z|가 이 값 이상이면 이상
BASE_FIRST, BASE_LAST = 2015, 2025   # 기준 분포 연도. 최근 자료를 넣어도 기준(과거 결과)은 바뀌지 않음
LOG_ELEMENTS = {"WS_mean"}  # 오른쪽으로 치우친 분포라 로그를 취해서 비교
SPECS = {
    "TA_mean": ("TA", "mean"), "TA_max": ("TA", "max"), "TA_min": ("TA", "min"),
    "HM_mean": ("HM", "mean"), "WS_mean": ("WS", "mean"), "PS_mean": ("PS", "mean"),
}
# 대표 사례로 기억하는 날짜입니다. 실제 기록과 직접 대조해 보세요.
CHECK_DAYS = ["2018-01-25", "2018-08-01", "2020-09-03", "2020-09-07", "2022-09-06"]


def load_hourly(stn, first_year=None, last_year=None):
    """정리된 시간자료를 읽는다. 연도를 주면 그 기간만 읽는다."""
    sql = "SELECT TM, TA, HM, WS, PS, WS_SUSPECT FROM asos_hourly_clean WHERE STN = ?"
    params = [stn]
    if first_year:
        sql += " AND TM >= ?"
        params.append(f"{first_year}-01-01 00:00:00")
    if last_year:
        sql += " AND TM <= ?"
        params.append(f"{last_year}-12-31 23:59:59")
    with asos.connect(readonly=True) as conn:
        df = pd.read_sql(sql, conn, params=params)
    df["TM"] = pd.to_datetime(df["TM"])
    return df.set_index("TM").sort_index()


def to_daily(h):
    g = h.groupby(h.index.date)
    out = {}
    for name, (col, fn) in SPECS.items():
        s = g[col].agg(fn)
        s[g[col].count() < MIN_VALID_HOURS] = np.nan
        out[name] = s
    d = pd.DataFrame(out)
    d.index = pd.to_datetime(d.index)
    return d


def day_of_year_365(idx):
    """윤년 3월 이후를 하루 당겨 1~365 체계로 맞춘다."""
    doy = idx.day_of_year.to_numpy()
    return np.where(idx.is_leap_year & (idx.month > 2), doy - 1, doy)


def score(d):
    years = d.index.year.to_numpy()
    doy = day_of_year_365(d.index)
    rows = []
    for name in d.columns:
        x = d[name].to_numpy()
        valid = ~np.isnan(x)
        xt = np.log(np.clip(x, 0.1, None)) if name in LOG_ELEMENTS else x
        for i in np.where(valid)[0]:
            diff = np.abs(doy - doy[i])
            near = np.minimum(diff, 365 - diff) <= WINDOW   # 연말·연초도 이어서 계산
            base = x[near & valid & (years != years[i])]
            if len(base) < MIN_BASE:
                continue
            med = np.median(base)                      # 표시용(원래 단위)
            bt = xt[near & valid & (years != years[i])]
            medt = np.median(bt)
            mad = np.median(np.abs(bt - medt)) * 1.4826
            if mad == 0:
                continue
            rows.append((d.index[i].strftime("%Y-%m-%d"), name, x[i], med,
                         (xt[i] - medt) / mad, (base < x[i]).mean() * 100))
    res = pd.DataFrame(rows, columns=["date", "element", "value", "median", "z", "pct"])
    res["flag"] = (res["z"].abs() >= Z_LIMIT).astype(int)
    return res.round({"value": 2, "median": 2, "z": 2, "pct": 1})


def classify(res):
    """풍속이 낮아서 이상인 날은 관측 의심 시각이 있으면 '관측 의심', 없으면 '저풍속(정상 범위)'."""
    cat = np.where(res["flag"] == 1, "기상 이상", "정상")
    low = (res["element"] == "WS_mean") & (res["z"] < 0) & (res["flag"] == 1)
    cat = np.where(low & (res["ws_suspect_hours"] > 0), "관측 의심", cat)
    cat = np.where(low & (res["ws_suspect_hours"] == 0), "저풍속(정상 범위)", cat)
    return cat


def save_station(df, table, stn):
    """한 지점 결과만 바꿔 넣음 (다른 지점 결과는 그대로)."""
    with asos.connect() as conn:
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
            conn.execute(f"DELETE FROM {table} WHERE STN = ?", (int(stn),))
        df.to_sql(table, conn, if_exists="append", index=False)
        conn.commit()


def main():
    stn = int(sys.argv[1]) if len(sys.argv) > 1 else STN
    h = load_hourly(stn, BASE_FIRST, BASE_LAST)
    if h.empty:
        raise SystemExit(f"지점 {stn} 자료가 없습니다. collector 스크립트를 먼저 실행하세요.")
    d = to_daily(h)
    sus = h["WS_SUSPECT"].groupby(h.index.strftime("%Y-%m-%d")).sum()
    print(f"일 자료 {len(d)}일 (유효 시간 {MIN_VALID_HOURS}시간 미만인 날은 해당 요소에서 제외)")
    res = score(d)
    res.insert(0, "STN", stn)
    res["ws_suspect_hours"] = res["date"].map(sus).fillna(0).astype(int)
    res["category"] = classify(res)
    save_station(res, "anomaly_daily", stn)

    print(f"점수 계산 {len(res)}건, 이상(|z|>={Z_LIMIT}) {int(res['flag'].sum())}건")

    print("\n=== 요소별 이상 건수 ===")
    t = res.groupby("element")["flag"].agg(["sum", "count"])
    t["비율(%)"] = (t["sum"] / t["count"] * 100).round(1)
    print(t.to_string())

    print("\n=== 구분별 건수 ===")
    print(res["category"].value_counts().to_string())

    print("\n=== 기상 이상 |z| 상위 20건 ===")
    real = res[res["category"] == "기상 이상"]
    top = real.reindex(real["z"].abs().sort_values(ascending=False).index).head(20)
    print(top[["date", "element", "value", "median", "z", "pct"]].to_string(index=False))

    print("\n=== 관측 의심으로 분류된 날(풍속) ===")
    print(res[res["category"] == "관측 의심"][["date", "value", "ws_suspect_hours"]].to_string(index=False))

    print("\n=== 확인용 날짜 ===")
    chk = res[res["date"].isin(CHECK_DAYS)].sort_values(["date", "element"])
    print(chk[["date", "element", "value", "median", "z", "pct"]].to_string(index=False))


if __name__ == "__main__":
    main()
