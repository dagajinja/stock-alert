# -*- coding: utf-8 -*-
"""KRX OpenAPI 일별 전 종목 시세 수집 (상장폐지 종목 포함 — 그날 상장돼 있던 모든 종목).
사용: python collect_krx.py 2015   -> out/krx_2015.parquet
수정주가는 여기서 만들지 않는다(build_panel.py에서 전일대비로 수정계수 산출)."""
import os, sys, time, datetime as dt
import requests, pandas as pd

API = "https://data-dbg.krx.co.kr/svc/apis"
EPS = [("KOSPI", f"{API}/sto/stk_bydd_trd"), ("KOSDAQ", f"{API}/sto/ksq_bydd_trd")]
KEY = os.environ.get("KRX_API_KEY", "").strip()
S = requests.Session(); S.headers.update({"AUTH_KEY": KEY, "Accept": "application/json"})

def num(v):
    s = str(v or "").replace(",", "").strip()
    try: return float(s)
    except ValueError: return float("nan")

def get(url, d):
    for i in range(4):
        try:
            r = S.get(url, params={"basDd": d}, timeout=40)
            if r.status_code == 200:
                return r.json().get("OutBlock_1") or []
            print(d, url[-14:], r.status_code, r.text[:120], flush=True)
        except Exception as e:
            print(d, "예외", e, flush=True)
        time.sleep(2 * (i + 1))
    raise RuntimeError(f"{d} {url} 실패")

def main(year):
    """이미 받은 날(prev/krx_YEAR.parquet, model-data 브랜치)은 건너뛴다 → 끊겨도 다시 돌리면 이어서 받는다."""
    os.makedirs("out", exist_ok=True)
    d = dt.date(year, 1, 1); end = min(dt.date(year, 12, 31), dt.date.today() - dt.timedelta(days=1))
    prev = pd.read_parquet(f"prev/krx_{year}.parquet") if os.path.exists(f"prev/krx_{year}.parquet") else pd.DataFrame()
    have = set(prev["date"].astype(str)) if len(prev) else set()
    tried = set(open(f"prev/empty_{year}.txt").read().split()) if os.path.exists(f"prev/empty_{year}.txt") else set()
    rows, empty = [], set(tried)
    stop = False
    while d <= end and not stop:
        ds = d.strftime("%Y%m%d")
        if d.weekday() < 5 and ds not in have and ds not in tried:
            got = 0
            for mkt, url in EPS:
                try:
                    data = get(url, ds)
                except RuntimeError as e:
                    print("중단(한도·오류) — 받은 데까지 저장", e); stop = True; break
                got += len(data)
                for r in data:
                    rows.append({"date": ds, "code": str(r.get("ISU_CD", "")).strip(), "name": r.get("ISU_NM"),
                                 "market": mkt, "sect": r.get("SECT_TP_NM"),
                                 "open": num(r.get("TDD_OPNPRC")), "high": num(r.get("TDD_HGPRC")),
                                 "low": num(r.get("TDD_LWPRC")), "close": num(r.get("TDD_CLSPRC")),
                                 "chg": num(r.get("CMPPREVDD_PRC")), "fluc": num(r.get("FLUC_RT")),
                                 "vol": num(r.get("ACC_TRDVOL")), "val": num(r.get("ACC_TRDVAL")),
                                 "cap": num(r.get("MKTCAP")), "shares": num(r.get("LIST_SHRS"))})
            if got == 0 and not stop: empty.add(ds)      # 휴장일
            if d.weekday() == 0: print(ds, len(rows), flush=True)
        d += dt.timedelta(days=1)
    df = pd.concat([prev, pd.DataFrame(rows)], ignore_index=True) if rows else prev
    df.to_parquet(f"out/krx_{year}.parquet", index=False)
    open(f"out/empty_{year}.txt", "w").write(" ".join(sorted(empty)))
    print("완료" if not stop else "부분 저장", year, len(df), df["date"].nunique() if len(df) else 0, "거래일")

if __name__ == "__main__":
    main(int(sys.argv[1]))
