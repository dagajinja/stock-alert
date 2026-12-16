# -*- coding: utf-8 -*-
"""KRX OpenAPI 일별 전 종목 시세 수집 (상장폐지 종목 포함 — 그날 상장돼 있던 모든 종목).
사용: python collect_krx.py 2015   -> out/krx_2015.parquet
수정주가는 여기서 만들지 않는다(build_panel.py에서 전일대비로 수정계수 산출)."""
import os, sys, time, datetime as dt
import requests, pandas as pd

API = "https://data-dbg.krx.co.kr/svc/apis"
EPS = [("KOSPI", f"{API}/sto/stk_bydd_trd"), ("KOSDAQ", f"{API}/sto/ksq_bydd_trd")]
IDX = [("KOSPI", f"{API}/idx/kospi_dd_trd"), ("KOSDAQ", f"{API}/idx/kosdaq_dd_trd")]
KEY = os.environ.get("KRX_API_KEY", "").strip()
S = requests.Session(); S.headers.update({"AUTH_KEY": KEY, "Accept": "application/json"})

def num(v):
    s = str(v or "").replace(",", "").strip()
    try: return float(s)
    except ValueError: return float("nan")

def get(url, d):
    for i in range(5):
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
    os.makedirs("out", exist_ok=True)
    d = dt.date(year, 1, 1); end = min(dt.date(year, 12, 31), dt.date.today())
    rows, irows = [], []
    while d <= end:
        if d.weekday() < 5:
            ds = d.strftime("%Y%m%d")
            for mkt, url in EPS:
                for r in get(url, ds):
                    rows.append({"date": ds, "code": str(r.get("ISU_CD", "")).strip(), "name": r.get("ISU_NM"),
                                 "market": mkt, "sect": r.get("SECT_TP_NM"),
                                 "open": num(r.get("TDD_OPNPRC")), "high": num(r.get("TDD_HGPRC")),
                                 "low": num(r.get("TDD_LWPRC")), "close": num(r.get("TDD_CLSPRC")),
                                 "chg": num(r.get("CMPPREVDD_PRC")), "fluc": num(r.get("FLUC_RT")),
                                 "vol": num(r.get("ACC_TRDVOL")), "val": num(r.get("ACC_TRDVAL")),
                                 "cap": num(r.get("MKTCAP")), "shares": num(r.get("LIST_SHRS"))})
            for mkt, url in IDX:
                try:
                    for r in get(url, ds):
                        if r.get("IDX_NM") in ("코스피", "코스닥"):
                            irows.append({"date": ds, "index": mkt, "open": num(r.get("OPNPRC_IDX")),
                                          "high": num(r.get("HGPRC_IDX")), "low": num(r.get("LWPRC_IDX")),
                                          "close": num(r.get("CLSPRC_IDX")), "val": num(r.get("ACC_TRDVAL"))})
                except Exception as e:
                    print("지수 실패(무시)", e)
            if d.day == 1 or d.weekday() == 0: print(ds, len(rows), flush=True)
        d += dt.timedelta(days=1)
    df = pd.DataFrame(rows)
    df.to_parquet(f"out/krx_{year}.parquet", index=False)
    pd.DataFrame(irows).to_parquet(f"out/idx_{year}.parquet", index=False)
    print("완료", year, len(df), df["date"].nunique() if len(df) else 0, "거래일, 지수", len(irows))

if __name__ == "__main__":
    main(int(sys.argv[1]))
