# "보유 종목 한눈에" 페이지를 만듭니다. Claude 평일 16:00 예약 작업이 실행합니다.
#  - 시세·수급: 다음금융 (정규장 종가)   - 컨센서스: FnGuide 연결(없으면 별도)
#  - 분기 실적·발표일: data/holdings_fin.json (GitHub Actions가 DART에서 15:35에 갱신)
#  - 컨센 스냅샷: data/consensus_snapshots.json (발표 전 컨센을 남겨 실적과 겹쳐 그림)
# 결과: holdings/out/index.html  /  실행 요약은 표준출력
import json, os, sys, subprocess, time, datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = lambda *a: os.path.join(ROOT, *a)
CFG = json.load(open(P("holdings", "holdings.json"), encoding="utf-8"))
HS = CFG["stocks"]
DH = ["-H", "Referer: https://finance.daum.net/", "-A", "Mozilla/5.0"]
TODAY = datetime.date.today().isoformat()


def get(url, hdr=DH):
    for i in range(4):
        o = subprocess.run(["curl", "-s", "--max-time", "40", *hdr, url], capture_output=True, text=True).stdout
        try:
            return json.loads(o)
        except Exception:
            time.sleep(2 + i * 2)
    return {}


def daum_days(code, pages):
    out = []
    for p in range(1, pages + 1):
        x = get(f"https://finance.daum.net/api/quote/A{code}/days?symbolCode=A{code}&page={p}&perPage=100&pagination=true").get("data", [])
        out += [(y["date"][:10], y["tradePrice"]) for y in x]
        if len(x) < 100:
            break
    return out[::-1]  # 오래된 순


def merge_px(code):
    """캐시된 일별 종가(액면 변경 보정본)에 최근 100일을 덧붙입니다."""
    f = P("data", "holdings_px", f"{code}.json")
    old = json.load(open(f)) if os.path.exists(f) else []
    new = daum_days(code, 1 if len(old) > 300 else 14)
    if not new:
        return old, False
    if old:
        od = dict(old)
        # 겹치는 날로 보정 배율 확인(액면분할 등으로 과거 가격이 바뀐 경우)
        common = [d for d, _ in new if d in od]
        if common:
            ratio = dict(new)[common[0]] / od[common[0]]
            if abs(ratio - 1) > 0.02:
                old = [[d, round(v * ratio)] for d, v in old]
        cut = new[0][0]
        merged = [x for x in old if x[0] < cut] + [[d, round(v)] for d, v in new]
    else:
        merged, f2 = [], 1.0
        for i in range(len(new) - 1, -1, -1):
            if i < len(new) - 1:
                q = new[i + 1][1] / new[i][1]
                if q < 0.68 or q > 1.47:
                    f2 *= q
            merged.append([new[i][0], round(new[i][1] * f2)])
        merged = merged[::-1]
    merged = merged[-1500:]
    json.dump(merged, open(f, "w"))
    return merged, True


def fn_cons(code):
    """FnGuide 분기 실적·컨센 추이: {분기: {s, o, sc%, oc%, est}}"""
    num = lambda s: float(s) if s not in (None, "") and s.replace(".", "", 1).replace("-", "", 1).isdigit() else None
    for ct in ("C", "P"):
        f = get(f"https://wcomp.fnguide.com/CompanyInfo/getCnsPerforTrend?cmp_cd={code}&consol_typ={ct}&freq_typ=Q&data_typ=1", ["-A", "Mozilla/5.0"]).get("dataset")
        if not f or not f.get("data"):
            continue
        dat, hd = f["data"], f["header"]
        names = [x["NAME"].strip() for x in dat]
        if "매출액" not in names or "영업이익" not in names:
            continue
        si, oi = names.index("매출액"), names.index("영업이익")
        if all(dat[si]["VAL" + str(i)] in (None, "") for i in range(1, len(hd) + 1)):
            continue
        out = {}
        for i, h in enumerate(hd, 1):
            V = "VAL" + str(i)
            s, o = num(dat[si][V]), num(dat[oi][V])
            if s is None and o is None:
                continue
            out[h["YYMM"]] = dict(s=s, o=o, est=h["EP_CHK"].strip() == "E", sc=num(dat[si + 2][V]), oc=num(dat[oi + 2][V]))
        return out
    return {}


def main():
    finD = json.load(open(P("data", "holdings_fin.json"), encoding="utf-8"))
    snapf = P("data", "consensus_snapshots.json")
    snap = json.load(open(snapf, encoding="utf-8"))
    idx = {}
    for m in ("KOSPI", "KOSDAQ"):
        r = get(f"https://finance.daum.net/api/market_index/days?page=1&perPage=100&market={m}&pagination=true").get("data", [])
        idx[m] = [(x["date"][:10], x["tradePrice"]) for x in r]
    rows, problems = [], []
    for h in HS:
        c = h["code"]
        daily, ok = merge_px(c)
        if not ok:
            problems.append(f"{h['name']} 시세 갱신 실패(캐시 사용)")
        q = get(f"https://finance.daum.net/api/quotes/A{c}?summary=false&changeStatistics=true")
        inv = get(f"https://finance.daum.net/api/investor/days?symbolCode=A{c}&page=1&perPage=20").get("data", [])[::-1]
        cl = daily[-1][1]
        fl = [dict(d=x["date"][:10], f=round((x.get("foreignStraightPurchaseVolume") or 0) * (x.get("tradePrice") or cl) / 1e8, 1),
                   i=round((x.get("institutionStraightPurchaseVolume") or 0) * (x.get("tradePrice") or cl) / 1e8, 1), fr=x.get("foreignOwnSharesRate")) for x in inv]
        # 분기: DART 실적 + FnGuide 컨센 + 스냅샷
        fq = {x["p"]: dict(x) for x in finD["stocks"].get(c, {}).get("fin", [])}
        fn = fn_cons(c)
        sn = snap["snapshots"].setdefault(c, {"name": h["name"]})
        for k, v in fn.items():
            if v["est"]:
                fq.setdefault(k, {"p": k, "s": None, "o": None})
                fq[k]["cs"], fq[k]["co"] = v["s"], v["o"]
                hist = sn.setdefault(k, {})
                last = hist[sorted(hist)[-1]] if hist else None
                if not last or last.get("co") != (round(v["o"], 1) if v["o"] is not None else None) or last.get("cs") != (round(v["s"], 1) if v["s"] else None):
                    hist[TODAY] = {"cs": round(v["s"], 1) if v["s"] else None, "co": round(v["o"], 1) if v["o"] is not None else None, "kind": "발표 전 컨센"}
            else:
                x = fq.setdefault(k, {"p": k, "s": v["s"], "o": v["o"], "src": "FnGuide"})
                x["sc"], x["oc"] = v["sc"], v["oc"]
                if x.get("s") is None:
                    x["s"], x["o"] = v["s"], v["o"]
        for k, x in fq.items():
            if x.get("s") is None:
                continue
            hist = sn.get(k, {})
            ann = x.get("ann") or "9999"
            before = [d for d in sorted(hist) if d < ann]
            if before:
                x["cs"], x["co"] = hist[before[-1]].get("cs"), hist[before[-1]].get("co")
            elif x.get("oc") is not None and x.get("o"):
                x["co"] = x["o"] / (1 + x["oc"] / 100)
                if x.get("sc") is not None and x.get("s"):
                    x["cs"] = x["s"] / (1 + x["sc"] / 100)
        fin = [fq[k] for k in sorted(fq) if k >= f"{int(TODAY[:4]) - 5}/12"]
        mkt = h["mkt"]; ix = idx[mkt]
        ret = lambda a, n: a[-1][1] / a[-1 - n][1] - 1 if len(a) > n else None
        ixa = ix[::-1]
        ma = lambda n: sum(x[1] for x in daily[-n:]) / n if len(daily) >= n else None
        hi = max(daily[-250:], key=lambda x: x[1])
        rows.append(dict(code=c, name=h["name"], acct=h["acct"], mkt=mkt, grp=h["grp"], close=cl, date=daily[-1][0],
                         d1=ret(daily, 1), w1=ret(daily, 5), m1=ret(daily, 20), m3=ret(daily, 60), m6=ret(daily, 120),
                         iw1=ret(ixa, 5), im1=ret(ixa, 20), im3=ret(ixa, 60),
                         ma5=ma(5), ma20=ma(20), ma60=ma(60), ma120=ma(120), hi=hi[1], hid=hi[0],
                         pma20=sum(x[1] for x in daily[-21:-1]) / 20 if len(daily) > 21 else None, pclose=daily[-2][1] if len(daily) > 1 else cl,
                         cap=q.get("marketCap"), per=q.get("per"), pbr=q.get("pbr"),
                         f5=round(sum(x["f"] for x in fl[-5:])), i5=round(sum(x["i"] for x in fl[-5:])), f20=round(sum(x["f"] for x in fl)), i20=round(sum(x["i"] for x in fl)),
                         fr=fl[-1]["fr"] if fl else None, fr0=fl[0]["fr"] if fl else None, fd=fl[-1]["d"] if fl else "", flows=fl,
                         daily=daily, fin=fin, note=h["note"], cav=h.get("cav", ""), buy_le=h.get("buy_le"), stop=h.get("stop")))
    json.dump(snap, open(snapf, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    see = insights(rows)
    data = dict(rows=rows, idx={m: [idx[m][0][0], idx[m][0][1], round((idx[m][0][1] / idx[m][1][1] - 1) * 100, 2), round((idx[m][0][1] / idx[m][20][1] - 1) * 100, 1)] for m in idx})
    t = open(P("holdings", "template.html"), encoding="utf-8").read()
    html = t.replace("__DATA__", json.dumps(data, ensure_ascii=False, separators=(",", ":"))).replace("__SEE__", json.dumps(see, ensure_ascii=False))
    os.makedirs(P("holdings", "out"), exist_ok=True)
    open(P("holdings", "out", "index.html"), "w", encoding="utf-8").write(html)
    dates = sorted(set(r["date"] for r in rows))
    print(json.dumps(dict(price_dates=dates, problems=problems, see=see), ensure_ascii=False, indent=1))


def pct(x, d=1):
    return f"{x * 100:+.{d}f}%"


def insights(rows):
    """오늘 먼저 볼 것: 규칙으로 뽑은 신호. 점수 높은 순 최대 6개."""
    L = []
    for r in rows:
        n, c = r["name"], r["close"]
        # 1) 최근 5거래일 안 실적 발표: 컨센 대비
        for x in r["fin"]:
            if x.get("ann") and x.get("o") is not None and x.get("co"):
                days = (datetime.date.fromisoformat(r["date"]) - datetime.date.fromisoformat(x["ann"])).days
                if 0 <= days <= 7:
                    v = x["o"] / x["co"] - 1
                    L.append((90, f"<span class=\"imp\"><b>{n} 실적 발표({x['ann'][5:]})</b></span> — 영업이익 {x['o']:,.0f}억, 컨센 {x['co']:,.0f}억 대비 {pct(v,0)}. 발표 뒤 주가 {pct(c / r['pclose'] - 1)}(오늘)."))
        # 2) 검토가·손절선
        if r.get("buy_le") and c <= r["buy_le"]:
            L.append((95, f"<span class=\"imp\"><b>{n} 매수 검토가 {r['buy_le']:,}원 도달</b></span> — 종가 {c:,.0f}원. 메모 조건을 다시 확인하세요."))
        elif r.get("buy_le") and c <= r["buy_le"] * 1.05:
            L.append((60, f"<b>{n} 매수 검토가 근접</b> — 종가 {c:,.0f}원, 검토가 {r['buy_le']:,}원까지 {pct(r['buy_le'] / c - 1)}."))
        if r.get("stop") and c <= r["stop"] * 1.07:
            L.append((92, f"<span class=\"imp\"><b>{n} 손절 감시선 {r['stop']:,}원 근접</b></span> — 종가 {c:,.0f}원({pct(r['stop'] / c - 1)} 남음)."))
        # 3) 20일선 돌파·이탈
        if r.get("pma20") and r["ma20"]:
            if r["pclose"] < r["pma20"] and c >= r["ma20"]:
                L.append((70, f"<b>{n} 20일선 회복</b> — 종가 {c:,.0f}원, 20일선 {r['ma20']:,.0f}원. 1개월 {pct(r['m1'])}(지수 {pct(r['im1'])})."))
            if r["pclose"] >= r["pma20"] and c < r["ma20"]:
                L.append((75, f"<b>{n} 20일선 이탈</b> — 종가 {c:,.0f}원, 20일선 {r['ma20']:,.0f}원. 외국인 5일 {r['f5']:+,}억."))
        # 4) 큰 하루 등락
        if r["d1"] is not None and abs(r["d1"]) >= 0.07:
            L.append((65, f"<b>{n} 오늘 {pct(r['d1'])}</b> — 외국인 5일 {r['f5']:+,}억·기관 5일 {r['i5']:+,}억(수급은 전 거래일까지)."))
        # 5) 외국인 보유율 급변
        if r.get("fr") is not None and r.get("fr0") is not None and abs(r["fr"] - r["fr0"]) >= 0.02:
            L.append((55, f"<b>{n} 외국인 보유율 20일 {r['fr0'] * 100:.1f}% → {r['fr'] * 100:.1f}%</b> — 금액 {r['f20']:+,}억, 기관 {r['i20']:+,}억."))
    # 6) 상대강도 최강·최약
    rs = sorted([r for r in rows if r["m1"] is not None and r["im1"] is not None], key=lambda r: r["m1"] - r["im1"])
    if rs:
        a, b = rs[-1], rs[0]
        L.append((40, f"상대강도(1개월, 지수 대비) 최강 <b>{a['name']}</b> {pct(a['m1'] - a['im1'])}p · 최약 <b>{b['name']}</b> {pct(b['m1'] - b['im1'])}p."))
    nm = [r["name"] for r in rows if r["note"]["cls"] == "none"]
    if nm:
        L.append((20, f"판단 메모가 없는 보유 종목 {len(nm)}개: {'·'.join(nm)}. 손절·매도 기준이 없습니다."))
    L.sort(key=lambda x: -x[0])
    return [s for _, s in L[:6]]


if __name__ == "__main__":
    main()
