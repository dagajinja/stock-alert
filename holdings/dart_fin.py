# 보유 종목 분기 실적(DART 정기보고서)과 실적 발표일을 모아 data/holdings_fin.json 에 저장합니다.
# GitHub Actions(holdings_fin.yml)에서 DART_API_KEY 시크릿으로 실행합니다.
import json, os, sys, time, datetime, urllib.request, urllib.parse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KEY = os.environ.get("DART_API_KEY", "")
if not KEY:
    sys.exit("DART_API_KEY 없음")

H = json.load(open(os.path.join(ROOT, "holdings", "holdings.json"), encoding="utf-8"))["stocks"]
OUT = os.path.join(ROOT, "data", "holdings_fin.json")


def get(url):
    for i in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"}), timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:
            print("재시도", e)
            time.sleep(3)
    return {}


amt = lambda s: float(s.replace(",", "")) / 1e8 if s not in (None, "", "-") else None
SN = ("매출액", "수익(매출액)", "영업수익", "매출")
QE = {"11013": "03", "11012": "06", "11014": "09"}


def pick(lst, stock):
    for fs in ("CFS", "OFS"):
        rows = [x for x in lst if x["stock_code"] == stock and x["fs_div"] == fs]
        s = next((x for x in rows if x["account_nm"] in SN), None)
        o = next((x for x in rows if x["account_nm"] == "영업이익"), None)
        if s:
            return fs, s, o
    return None, None, None


today = datetime.date.today()
codes = ",".join(h["corp_code"] for h in H)
raw = {}
for y in range(today.year - 5, today.year + 1):
    for rc in ("11013", "11012", "11014", "11011"):
        d = get(f"https://opendart.fss.or.kr/api/fnlttMultiAcnt.json?crtfc_key={KEY}&corp_code={codes}&bsns_year={y}&reprt_code={rc}")
        raw[(y, rc)] = d.get("list", []) if d.get("status") == "000" else []
        time.sleep(0.3)

bgn = (today - datetime.timedelta(days=5 * 366 + 120)).strftime("%Y%m%d")
out = {"asof": today.isoformat(), "stocks": {}}
for h in H:
    st = h["code"]; q = {}; fsu = set()
    for y in range(today.year - 5, today.year + 1):
        cum_s = cum_o = None
        for rc in ("11013", "11012", "11014"):
            fs, s, o = pick(raw[(y, rc)], st)
            if not s:
                continue
            fsu.add(fs)
            q[f"{y}/{QE[rc]}"] = {"s": amt(s["thstrm_amount"]), "o": amt(o["thstrm_amount"]) if o else None}
            if rc == "11014":
                cum_s = amt(s.get("thstrm_add_amount") or "")
                cum_o = amt(o.get("thstrm_add_amount") or "") if o else None
        fs, s, o = pick(raw[(y, "11011")], st)
        if s:
            A = amt(s["thstrm_amount"]); AO = amt(o["thstrm_amount"]) if o else None
            if cum_s is None and all(f"{y}/{m}" in q for m in ("03", "06", "09")):
                cum_s = sum(q[f"{y}/{m}"]["s"] for m in ("03", "06", "09"))
                try:
                    cum_o = sum(q[f"{y}/{m}"]["o"] for m in ("03", "06", "09"))
                except TypeError:
                    cum_o = None
            if cum_s is not None:
                q[f"{y}/12"] = {"s": A - cum_s, "o": (AO - cum_o) if AO is not None and cum_o is not None else None}
    # 발표일: 잠정실적(거래소공시)·정기보고서 접수일 중 분기말 이후 100일 안의 첫 날
    ev = []
    for ty in ("A", "I"):
        for p in range(1, 10):
            d = get(f"https://opendart.fss.or.kr/api/list.json?crtfc_key={KEY}&corp_code={h['corp_code']}&bgn_de={bgn}&end_de={today:%Y%m%d}&pblntf_ty={ty}&page_count=100&page_no={p}")
            for it in d.get("list", []):
                n = it["report_nm"]
                if ty == "A" and any(k in n for k in ("분기보고서", "반기보고서", "사업보고서")) and "첨부" not in n:
                    ev.append((it["rcept_dt"], "정기"))
                if ty == "I" and "잠정" in n and "실적" in n:
                    ev.append((it["rcept_dt"], "잠정"))
            if p >= int(d.get("total_page", 1) or 1):
                break
            time.sleep(0.3)
    ev = sorted(set(ev))
    for k, v in q.items():
        y, m = map(int, k.split("/"))
        qe = datetime.date(y, m, 28)
        c = [e for e in ev if 0 < (datetime.date(int(e[0][:4]), int(e[0][4:6]), int(e[0][6:])) - qe).days <= 100]
        if c:
            v["ann"] = f"{c[0][0][:4]}-{c[0][0][4:6]}-{c[0][0][6:]}"; v["annk"] = c[0][1]
    out["stocks"][st] = {"fs": "/".join(sorted(fsu)), "fin": [dict(p=k, **q[k]) for k in sorted(q) if q[k]["s"]]}
    print(h["name"], len(out["stocks"][st]["fin"]))

json.dump(out, open(OUT, "w", encoding="utf-8"), ensure_ascii=False)
