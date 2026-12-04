"""최근 자료 비교: 올해 1월 1일부터 전일까지의 일 값을 기준 분포(2015~2025)와 비교한다.

기준 분포는 anomaly_daily.py와 같은 방식(같은 날짜 앞뒤 7일, 중앙값·MAD 로버스트 z점수)이며,
기준 연도만 쓰므로 최근 자료를 몇 번 다시 넣어도 과거 결과(anomaly_daily)는 바뀌지 않는다.
결과는 anomaly_recent 테이블에 저장하고 /api/recent 와 대시보드 '최근 자료 비교'에서 보여준다.

사용법: python analysis/recent_compare.py [지점번호] [연도]
"""
import sqlite3
import sys
from datetime import date

import numpy as np
import pandas as pd

from anomaly_daily import (BASE_FIRST, BASE_LAST, LOG_ELEMENTS, MIN_BASE, STN, WINDOW, Z_LIMIT,
                           classify, day_of_year_365, load_hourly, to_daily)


def score_recent(target, base):
    """target(올해) 각 날을 base(기준 연도) 같은 날짜 앞뒤 WINDOW일 분포와 비교한다."""
    t_doy = day_of_year_365(target.index)
    b_doy = day_of_year_365(base.index)
    rows = []
    for name in target.columns:
        x = target[name].to_numpy()
        b = base[name].to_numpy()
        bvalid = ~np.isnan(b)
        tr = (lambda v: np.log(np.clip(v, 0.1, None))) if name in LOG_ELEMENTS else (lambda v: v)
        for i in np.where(~np.isnan(x))[0]:
            diff = np.abs(b_doy - t_doy[i])
            near = (np.minimum(diff, 365 - diff) <= WINDOW) & bvalid
            vals = b[near]
            if len(vals) < MIN_BASE:
                continue
            bt = tr(vals)
            medt = np.median(bt)
            mad = np.median(np.abs(bt - medt)) * 1.4826
            if mad == 0:
                continue
            rows.append((target.index[i].strftime("%Y-%m-%d"), name, x[i], np.median(vals),
                         (tr(x[i]) - medt) / mad, (vals < x[i]).mean() * 100))
    res = pd.DataFrame(rows, columns=["date", "element", "value", "median", "z", "pct"])
    res["flag"] = (res["z"].abs() >= Z_LIMIT).astype(int)
    return res.round({"value": 2, "median": 2, "z": 2, "pct": 1})


def main():
    stn = int(sys.argv[1]) if len(sys.argv) > 1 else STN
    year = int(sys.argv[2]) if len(sys.argv) > 2 else date.today().year
    if year <= BASE_LAST:
        raise SystemExit(f"비교 연도는 기준 기간({BASE_FIRST}~{BASE_LAST}) 이후여야 합니다.")

    base = to_daily(load_hourly(stn, BASE_FIRST, BASE_LAST))
    h = load_hourly(stn, year, year)
    if h.empty:
        raise SystemExit(f"{year}년 자료가 없습니다. collector/fetch_recent.py를 먼저 실행하세요.")
    target = to_daily(h)
    target = target[target.index.date < date.today()]   # 오늘은 하루가 끝나지 않아 제외

    res = score_recent(target, base)
    sus = h["WS_SUSPECT"].groupby(h.index.strftime("%Y-%m-%d")).sum()
    res.insert(0, "STN", stn)
    res["ws_suspect_hours"] = res["date"].map(sus).fillna(0).astype(int)
    res["category"] = classify(res) if len(res) else []
    res["baseline"] = f"{BASE_FIRST}-{BASE_LAST}"
    with sqlite3.connect("data/kma.db") as conn:
        res.to_sql("anomaly_recent", conn, if_exists="replace", index=False)

    days = res["date"].nunique()
    print(f"{year}년 {days}일 비교 (기준 {BASE_FIRST}~{BASE_LAST}), 기준 초과 {int(res['flag'].sum())}건")
    print(res["category"].value_counts().to_string())
    over = res[res["flag"] == 1].sort_values("z", key=abs, ascending=False)
    if len(over):
        print("\n=== 기준을 넘은 날 ===")
        print(over[["date", "element", "value", "median", "z", "category"]].to_string(index=False))


if __name__ == "__main__":
    main()
