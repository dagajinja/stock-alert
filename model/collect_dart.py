# -*- coding: utf-8 -*-
"""OpenDART 분기 실적(매출·영업이익·지배순이익) 2015~ 수집. 공시 접수일(rcept_no 앞 8자리) = 시장이 알게 된 날.
연결(CFS) 우선, 없으면 별도(OFS). 4분기는 사업보고서 연간값 - 3분기 누적으로 만든다(build 단계).
상장폐지 회사도 넣기 위해 corpCode.xml 전체를 받고, 종목코드가 비어 있는 회사는 KRX 이름으로 매칭한다(build 단계)."""
import os, io, sys, time, zipfile, xml.etree.ElementTree as ET
import requests, pandas as pd

KEY = os.environ.get("DART_API_KEY", "").strip()
B = "https://opendart.fss.or.kr/api"
YEARS = list(range(2015, 2027))

def corp_codes():
    z = zipfile.ZipFile(io.BytesIO(requests.get(f"{B}/corpCode.xml", params={"crtfc_key": KEY}, timeout=120).content))
    root = ET.fromstring(z.read(z.namelist()[0]))
    return pd.DataFrame([{k: (e.findtext(k) or "").strip() for k in ("corp_code", "corp_name", "stock_code", "modify_date")}
                         for e in root.iter("list")])

ACC = {"매출액": "rev", "수익(매출액)": "rev", "영업수익": "rev", "매출": "rev",
       "영업이익": "op", "영업이익(손실)": "op", "당기순이익": "ni", "당기순이익(손실)": "ni"}

def main():
    """사용: python collect_dart.py [--year 2019] krx 파일들...  (연도를 주면 그 해만 → out/dart_fin_2019.parquet)"""
    global YEARS
    args = sys.argv[1:]; tag = ""
    if args[:1] == ["--year"]:
        YEARS = [int(args[1])]; tag = f"_{args[1]}"; sys.argv = [sys.argv[0]] + args[2:]
    os.makedirs("out", exist_ok=True)
    cc = corp_codes(); cc.to_parquet("out/dart_corp.parquet", index=False)
    files = [f for f in sys.argv[1:] if os.path.exists(f)]
    names = set(pd.concat([pd.read_parquet(f) for f in files])["name"]) if files else set()
    pick = cc[(cc.stock_code != "") | (cc.corp_name.isin(names))]
    codes = list(pick.corp_code.unique()); print("대상 회사", len(codes), flush=True)
    rows, calls, fails = [], 0, []
    for y in YEARS:
        for rc in ("11013", "11012", "11014", "11011"):
            for i in range(0, len(codes), 100):
                p = {"crtfc_key": KEY, "corp_code": ",".join(codes[i:i+100]), "bsns_year": y, "reprt_code": rc}
                j = None
                for t in range(8):
                    try:
                        j = requests.get(f"{B}/fnlttMultiAcnt.json", params=p, timeout=60).json()
                    except Exception as e:
                        print("재시도", e); time.sleep(5); continue
                    if j.get("status") == "020":          # 요청 한도 → 기다렸다가 같은 요청을 다시
                        print("한도, 대기 후 재시도", y, rc, i, flush=True); time.sleep(30 * (t + 1)); j = None; continue
                    break
                calls += 1
                if j is None:
                    fails.append((y, rc, i)); continue
                for r in j.get("list", []):
                    k = ACC.get(r.get("account_nm", "").replace(" ", ""))
                    if not k or r.get("sj_div") not in ("IS", "CIS"): continue
                    rows.append({"corp_code": r["corp_code"], "year": y, "rc": rc, "fs": r.get("fs_div"),
                                 "acc": k, "rcept_no": r.get("rcept_no"),
                                 "cur": r.get("thstrm_amount"), "cum": r.get("thstrm_add_amount")})
            print(y, rc, len(rows), "calls", calls, flush=True)
    print("실패 묶음", fails)
    df = pd.DataFrame(rows)
    df.to_parquet(f"out/dart_fin{tag}.parquet", index=False); print("완료", len(df))

if __name__ == "__main__":
    main()
