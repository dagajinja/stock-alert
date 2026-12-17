# -*- coding: utf-8 -*-
"""12주 모의 운용 (PREREG §7). 평일 아침 08:10~08:55에 장중 감시 릴레이(intraday.py)가 하루 한 번 부른다.
1) 어제까지 KRX 일별 자료를 캐시(model/live_cache, GitHub Actions 캐시로 보존)에 이어 붙인다
2) 열린 가상 거래를 어제까지의 일봉으로 정산(시가 진입·트리플 배리어, 연구와 같은 규칙)
3) 자동 중단 규칙 점검 → 중단이면 신규 신호를 멈추고 알림
4) 어제 종가 기준 신호 계산 → 오늘 시가 가상 진입 → 텔레그램"""
import os, sys, json, math, time, datetime as dt
import numpy as np, pandas as pd, requests, lightgbm as lgb

HERE = os.path.dirname(os.path.abspath(__file__)); os.chdir(HERE)
sys.path.insert(0, HERE)
CACHE = "live_cache"; os.makedirs(CACHE, exist_ok=True); os.makedirs("paper", exist_ok=True)
os.environ["MODEL_DATA"] = CACHE
import panel, collect_krx  # noqa: E402
from labels import scenes, COMBOS, COST  # noqa: E402

KST = dt.timezone(dt.timedelta(hours=9))
STATE = "paper/state.json"
WEEKS = 12


def tg(msg):
    tok, chat = os.environ.get("TELEGRAM_BOT_TOKEN"), os.environ.get("TELEGRAM_CHAT_ID")
    print(msg)
    if tok and chat:
        try: requests.post(f"https://api.telegram.org/bot{tok}/sendMessage", data={"chat_id": chat, "text": msg}, timeout=20)
        except Exception as e: print("텔레그램 실패", e)


def update_cache(today):
    """최근 400일 KRX 원자료를 유지. 처음이면 model-data 브랜치 연간 파일에서 가져오고, 빈 날만 API로 채운다."""
    p = f"{CACHE}/krx_live.parquet"
    if os.path.exists(p):
        df = pd.read_parquet(p)
    else:
        os.system("git fetch -q --depth 1 origin model-data && git show FETCH_HEAD:data/krx_%d.parquet > /tmp/a.parquet && git show FETCH_HEAD:data/krx_%d.parquet > /tmp/b.parquet" % (today.year - 1, today.year))
        df = pd.concat([pd.read_parquet(f) for f in ("/tmp/a.parquet", "/tmp/b.parquet") if os.path.exists(f) and os.path.getsize(f) > 0])
    have = set(df["date"].astype(str))
    d = today - dt.timedelta(days=1); start = today - dt.timedelta(days=20)
    new = []
    while d >= start:
        ds = d.strftime("%Y%m%d")
        if d.weekday() < 5 and ds not in have:
            for mkt, url in collect_krx.EPS:
                for r in collect_krx.get(url, ds):
                    n = collect_krx.num
                    new.append({"date": ds, "code": str(r.get("ISU_CD", "")).strip(), "name": r.get("ISU_NM"), "market": mkt,
                                "sect": r.get("SECT_TP_NM"), "open": n(r.get("TDD_OPNPRC")), "high": n(r.get("TDD_HGPRC")),
                                "low": n(r.get("TDD_LWPRC")), "close": n(r.get("TDD_CLSPRC")), "chg": n(r.get("CMPPREVDD_PRC")),
                                "fluc": n(r.get("FLUC_RT")), "vol": n(r.get("ACC_TRDVOL")), "val": n(r.get("ACC_TRDVAL")),
                                "cap": n(r.get("MKTCAP")), "shares": n(r.get("LIST_SHRS"))})
        d -= dt.timedelta(days=1)
    if new: df = pd.concat([df, pd.DataFrame(new)])
    df["date"] = df["date"].astype(str)
    keep = sorted(df["date"].unique())[-400:]
    df = df[df["date"].isin(keep)].drop_duplicates(["code", "date"])
    df.to_parquet(p, index=False)
    return df["date"].max()


def update_dart(today):
    p = f"{CACHE}/dart_fin.parquet"
    if os.path.exists(p) and time.time() - os.path.getmtime(p) < 20 * 3600: return
    import collect_dart
    os.system("git fetch -q --depth 1 origin model-data && git show FETCH_HEAD:data/dart_fin.parquet > /tmp/df.parquet && git show FETCH_HEAD:data/dart_corp.parquet > %s/dart_corp.parquet" % CACHE)
    old = pd.read_parquet("/tmp/df.parquet")
    old = old[old["year"] < today.year - 1]
    cwd = os.getcwd(); os.chdir("/tmp")
    try:
        collect_dart.YEARS = [today.year - 1, today.year]; collect_dart.main()
        new = pd.read_parquet("/tmp/out/dart_fin.parquet")
    finally:
        os.chdir(cwd)
    pd.concat([old, new]).to_parquet(p, index=False)


def load_state():
    try: return json.load(open(STATE, encoding="utf-8"))
    except Exception: return {"started": None, "status": "running", "trades": [], "equity": [], "log": []}


def settle(st, df):
    """열린 거래를 일봉으로 정산(연구 labels.py와 같은 규칙)."""
    g = {c: x.set_index("date") for c, x in df.groupby("code")}
    for t in st["trades"]:
        if t["status"] != "open": continue
        x = g.get(t["code"])
        if x is None: continue
        x = x[x.index >= pd.Timestamp(t["entry_date"])]
        if len(x) == 0: continue
        if t.get("entry_px") is None:
            px = float(x["aopen"].iloc[0])
            if px >= t["signal_close"] * 1.25: t["status"] = "skipped"; t["note"] = "상한가 근처 시가, 미체결"; continue
            t["entry_px"] = px
        px, U, D = t["entry_px"], t["entry_px"] * (1 + t["up"]), t["entry_px"] * (1 - t["dn"])
        res = None
        for n, (day, r) in enumerate(x.iloc[:t["H"]].iterrows()):
            if n > 0 and r.aopen >= U: res = (r.aopen / px - 1, "목표(갭)", day); break
            if n > 0 and r.aopen <= D: res = (r.aopen / px - 1, "손절(갭)", day); break
            if r.alow <= D: res = (-t["dn"], "손절", day); break
            if r.ahigh >= U: res = (t["up"], "목표", day); break
        if res is None and len(x) >= t["H"]:
            res = (float(x["aclose"].iloc[t["H"] - 1] / px - 1), "기간 만료", x.index[t["H"] - 1])
        if res:
            t["status"] = "closed"; t["ret"] = float(res[0] - COST); t["exit"] = res[1]; t["exit_date"] = str(res[2])[:10]
            st["log"].append(f"{t['exit_date']} 청산 {t['name']} {t['exit']} {t['ret']*100:+.1f}%")
            st.setdefault("_new_closed", []).append(t)


def check_stop(st, dev):
    c = [t for t in st["trades"] if t["status"] == "closed"]
    if not c: return None
    r = np.array([t["ret"] for t in sorted(c, key=lambda t: t["exit_date"])])
    cum = r.sum() / max(1, dev["n_week"] * math.ceil(dev["H"] / 5))      # 동시 보유 슬롯 수로 나눈 자산 기준
    eq = np.cumsum(r) / max(1, dev["n_week"] * math.ceil(dev["H"] / 5))
    dd = (eq - np.maximum.accumulate(np.maximum(eq, 0))).min()
    if cum <= -0.08: return f"누적 손익 {cum*100:.1f}% (기준 −8%)"
    if dd <= -0.15: return f"자산 고점 대비 {dd*100:.1f}% (기준 −15%)"
    if len(r) >= 20 and r.mean() < 0 and (r > 0).mean() < dev["hit"] - 0.15:
        return f"청산 {len(r)}건 기대값 {r.mean()*100:.2f}%, 적중률 {(r>0).mean()*100:.0f}% (개발 {dev['hit']*100:.0f}%보다 15%p 넘게 낮음)"
    return None


def signals(df, meta, last_date):
    """연구(research.select_signals)와 같은 규칙: 직전 60거래일 후보 확률 분포에서 주당 n개 분위수 → 그날 후보 중 그 이상,
    시장 필터, 확률 상위 ceil(n/2)개. (PREREG_CHANGES 6)"""
    from labels import SCENES
    sel = meta["selected"]; n = sel["n_week"]; f = sel["filter"]
    df["kosdaq"] = (df["market"] == "KOSDAQ").astype(int)
    s = scenes(df)
    for c in s.columns: df[c] = s[c].values
    df["nscene"] = s.sum(axis=1).values
    days = np.sort(df["date"].unique())
    li = int(np.searchsorted(days, np.datetime64(last_date)))
    recent = set(days[max(0, li - 60):li + 1])
    cand = df[df["univ"] & (df["nscene"] > 0) & df["date"].isin(recent)].copy()
    if cand.empty: return cand, sel
    m = lgb.Booster(model_file="models/final.txt")
    cand["p"] = m.predict(cand[meta["features"]].astype(np.float32))
    past = cand[cand["date"] < last_date]["p"].values
    ndays = cand.loc[cand["date"] < last_date, "date"].nunique()
    if ndays < 20 or len(past) == 0: return cand.iloc[0:0], sel
    thr = float(np.quantile(past, 1 - min(1.0, n * (ndays / 5) / len(past))))
    today = cand[cand["date"] == last_date]
    if f == "idx_ma20": today = today[today["m_d20"] > 0]
    if f == "idx_ma60": today = today[today["m_d60"] > 0]
    if f == "breadth50": today = today[today["breadth"] >= 0.5]
    today = today[today["p"] >= thr].copy()
    today["why"] = [", ".join(SCENES[int(c[1:])] for c in s.columns if r[c]) for _, r in today[list(s.columns)].iterrows()]
    return today.sort_values("p", ascending=False).head(math.ceil(n / 2)), sel


def main():
    now = dt.datetime.now(KST); today = now.date()
    if not os.path.exists("models/final.txt"): print("최종 모델 없음 — 대기"); return
    meta = json.load(open("models/final.json", encoding="utf-8"))
    hold = json.load(open("results/holdout.json", encoding="utf-8")) if os.path.exists("results/holdout.json") else {}
    dev = {**meta["selected"], "hit": json.load(open("results/selection.json", encoding="utf-8"))["dev"]["hit"]}
    st = load_state()
    if st.get("last_run") == str(today): print("오늘 이미 실행"); return
    last = update_cache(today)
    if pd.Timestamp(last) < pd.Timestamp(today) - pd.Timedelta(days=4):
        print("KRX 어제 자료 아직 없음", last); return
    if not os.path.exists(f"{CACHE}/dart_fin.parquet"):      # 첫날만: 과거 실적은 model-data에서 바로
        os.system("git fetch -q --depth 1 origin model-data && git show FETCH_HEAD:data/dart_fin.parquet > %s/dart_fin.parquet && git show FETCH_HEAD:data/dart_corp.parquet > %s/dart_corp.parquet" % (CACHE, CACHE))
    df = panel.build()
    if st["started"] is None: st["started"] = str(today)
    settle(st, df)
    weeks = (today - dt.date.fromisoformat(st["started"])).days / 7
    reason = check_stop(st, dev) if st["status"] == "running" else None
    msg = []
    tag = "" if hold.get("adopt") else " [관찰용: 봉인 평가 미통과]"
    if reason:
        st["status"] = "stopped"; st["stop_reason"] = reason
        msg.append(f"⛔ 예측모델 모의 운용 자동 중단{tag}\n이유: {reason}\n신규 신호를 멈춥니다. 열린 가상 거래는 끝까지 정산합니다.")
    if st["status"] == "running" and weeks >= WEEKS:
        st["status"] = "finished"
    for t in st.pop("_new_closed", []):
        msg.append(f"청산 {t['name']}({t['code']}) {t['exit']} {t['ret']*100:+.1f}% (진입 {t['entry_date']})")
    if st["status"] == "running":
        sig, sel = signals(df, meta, pd.Timestamp(last))
        hz = sel["H"]
        held = {t["code"] for t in st["trades"] if t["status"] == "open"
                or (pd.Timestamp(today) - pd.Timestamp(t["signal_date"])).days <= hz * 1.5}   # 최근 H거래일 안에 고른 종목 제외
        lines = []
        for _, r in sig.iterrows():
            if r.code in held: continue
            st["trades"].append({"code": r.code, "name": r["name"], "signal_date": str(last)[:10], "entry_date": str(today),
                                 "signal_close": float(r.aclose), "entry_px": None, "up": sel["up"], "dn": sel["dn"], "H": sel["H"],
                                 "p": float(r.p), "why": r.why, "status": "open"})
            lines.append(f"• {r['name']}({r.code}) 확률 {r.p*100:.0f}% | 어제 종가 {r.raw_close:,.0f}원\n  근거: {r.why}")
        if lines:
            msg.insert(0, f"📈 예측모델 신호 {today:%m/%d}{tag} ({int(weeks)+1}/{WEEKS}주차)\n오늘 시가 진입 · 목표 +{sel['up']*100:.0f}% / 손절 −{sel['dn']*100:.0f}% / 최대 {sel['H']}거래일\n" + "\n".join(lines))
    c = [t for t in st["trades"] if t["status"] == "closed"]
    if c and (now.weekday() == 4 or st["status"] != "running"):
        r = np.array([t["ret"] for t in c])
        msg.append(f"모의 운용 누적: 청산 {len(c)}건, 적중 {np.mean(r>0)*100:.0f}%, 평균 {r.mean()*100:+.2f}%/건, 열린 거래 {sum(t['status']=='open' for t in st['trades'])}건")
    if st["status"] == "finished" and not st.get("final_sent"):
        st["final_sent"] = True; msg.append("12주 모의 운용 종료 — 최종 성적표를 확인해 계속 여부를 판단하세요.")
    st["last_run"] = str(today)
    json.dump(st, open(STATE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    if msg: tg("\n\n".join(msg))


if __name__ == "__main__":
    if sys.argv[1:] == ["dart"]:      # 장 마감 뒤(16~17시) 하루 한 번: 올해·작년 실적 새로 받기
        update_dart(dt.datetime.now(KST).date())
    else:
        main()
