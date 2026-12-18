# -*- coding: utf-8 -*-
"""결과 보고서(model/report.html)의 '모의 운용 현황' 칸을 paper/state.json으로 다시 그린다.
평일 09:10 Claude 예약 작업이 실행 → 아티팩트로 다시 올린다. 표시만 바꾸고 계산은 하지 않는다(계산은 live.py)."""
import os, json, math, re, datetime as dt, html

HERE = os.path.dirname(os.path.abspath(__file__))
KST = dt.timezone(dt.timedelta(hours=9))
E = html.escape


def wdays(a, b):
    """a(포함)~b(포함) 평일 수"""
    n, d = 0, a
    while d <= b:
        n += d.weekday() < 5; d += dt.timedelta(days=1)
    return n


def won(x): return f"{x:,.0f}원"


def live_paths(trades):
    """모의 운용 종목 차트 자료: 다음금융 일별 시세(정규장) 80일, 진입 시가 = 1.0으로 맞춤"""
    import requests
    H = {"Referer": "https://finance.daum.net/", "User-Agent": "Mozilla/5.0"}
    out = []
    for t in sorted(trades, key=lambda x: x["signal_date"], reverse=True)[:40]:
        if t["status"] == "skipped": continue
        try:
            d = requests.get(f"https://finance.daum.net/api/quote/A{t['code']}/days?symbolCode=A{t['code']}&page=1&perPage=80&pagination=true",
                             headers=H, timeout=15).json()["data"][::-1]
        except Exception:
            continue
        ymd = lambda s: s.replace("-", "")[2:8]
        ed, sd = ymd(t["entry_date"]), ymd(t["signal_date"])
        ent = next((x["openingPrice"] for x in d if ymd(x["date"][:10]) == ed), None) or t.get("signal_close")
        if not ent: continue
        b = [[ymd(x["date"][:10]), round(x["openingPrice"] / ent, 4), round(x["highPrice"] / ent, 4), round(x["lowPrice"] / ent, 4),
              round(x["tradePrice"] / ent, 4)] for x in d if x.get("openingPrice")]
        b = b[-70:]
        out.append({"c": t["code"], "n": t["name"], "sd": sd, "ed": ed, "xd": ymd(t["exit_date"]) if t.get("exit_date") else None,
                    "ret": t.get("ret"), "p": t.get("p"), "px": round(ent), "up": t["up"], "dn": t["dn"], "b": b})
    return out


def acct19():
    """가상 2억 계좌(연 19% 방식) 칸"""
    try: a = json.load(open(os.path.join(HERE, "paper", "acct19.json"), encoding="utf-8"))
    except Exception:
        return "<h3>가상 2억 계좌 (연 19% 방식)</h3><p class='mut'>첫 실행 전입니다(평일 아침 08:10~08:55 시작). 규칙: 급락반등+실적 종목 하루 1개·계좌 10%·20거래일 보유, 남는 돈은 코스피 60일선 위면 KODEX 200.</p>"
    hist = a.get("hist") or []
    eq = hist[-1][1] if hist else 200_000_000
    peak = max([h[1] for h in hist] + [200_000_000])
    kpi = [("평가액", f"{eq/1e8:.3f}억"), ("수익률", f"{(eq/2e8-1)*100:+.1f}%"), ("고점 대비", f"{(eq/peak-1)*100:+.1f}%"),
           ("보유 종목", f"{len(a.get('pos', []))}/10"), ("KODEX 200", f"{(hist[-1][3] if hist else 0)/1e4:,.0f}만"),
           ("청산", f"{len(a.get('closed', []))}건" + (f" · 평균 {sum(c['ret'] for c in a['closed'])/len(a['closed'])*100:+.1f}%" if a.get('closed') else ""))]
    h = ["<h3>가상 2억 계좌 (연 19% 방식)</h3>", '<div class="kpi">' + "".join(f'<div class="{"r" if i == 1 else ""}"><b>{E(v)}</b><span>{E(k)}</span></div>' for i, (k, v) in enumerate(kpi)) + "</div>"]
    if len(hist) >= 2:
        w, hh = 600, 90; vals = [x[1] for x in hist]; lo, hi = min(vals), max(vals); rng = (hi - lo) or 1
        pts = " ".join(f"{i/(len(vals)-1)*w:.1f},{hh-(v-lo)/rng*(hh-10)-5:.1f}" for i, v in enumerate(vals))
        h.append(f'<svg viewBox="0 0 {w} {hh}" style="width:100%;height:90px" role="img" aria-label="계좌 평가액 추이"><polyline points="{pts}" fill="none" stroke="#e3120b" stroke-width="2"/></svg>'
                 f"<p class='mut'>{E(hist[0][0])} ~ {E(hist[-1][0])} 평가액 추이(최저 {lo/1e8:.3f}억 · 최고 {hi/1e8:.3f}억)</p>")
    if a.get("pending"):
        p = a["pending"]; h.append(f"<p><b>오늘 시가 매수 예정:</b> {E(p['name'])}({E(p['code'])}) {p['amt']/1e4:,.0f}만 원 — {E(p['why'])}</p>")
    if a.get("pos"):
        rows = "".join(f"<tr><td style='text-align:left'><b>{E(q['name'])}</b> {E(q['code'])}</td><td>{E(q['entry'][4:6])}/{E(q['entry'][6:])}</td><td>{won(q['px'])}</td>"
                       f"<td>{won(q.get('last_px', q['px']))}</td><td class='{'p' if q.get('last_px', q['px']) > q['px'] else ''}'>{(q.get('last_px', q['px'])/q['px']-1)*100:+.1f}%</td>"
                       f"<td>{max(0, 20 - q.get('held', 1))}일</td><td>{q['amt']/1e4:,.0f}만</td></tr>" for q in a["pos"])
        h.append("<div class='scroll'><table><thead><tr><th style='text-align:left'>보유 종목</th><th>진입</th><th>진입가</th><th>어제 종가</th><th>수익률</th><th>남은 거래일</th><th>금액</th></tr></thead><tbody>" + rows + "</tbody></table></div>")
    if a.get("closed"):
        rows = "".join(f"<tr><td style='text-align:left'>{E(c['name'])}</td><td>{E(c['entry'][4:6])}/{E(c['entry'][6:])}</td><td>{E(c['exit'][4:6])}/{E(c['exit'][6:])}</td>"
                       f"<td class='{'p' if c['ret'] > 0 else ''}'>{c['ret']*100:+.1f}%</td></tr>" for c in a["closed"][::-1][:20])
        h.append("<div class='scroll'><table><thead><tr><th style='text-align:left'>청산 종목</th><th>진입</th><th>청산</th><th>수익률(비용 후)</th></tr></thead><tbody>" + rows + "</tbody></table></div>")
    h.append("<p class='mut'>규칙 전문: 저장소 model/STRATEGY19.md. 손절·목표가 없음, 20거래일째 종가 매도. 계좌 고점 대비 −25%면 신규 매수 중단.</p>")
    return "\n".join(h)


def render():
    now = dt.datetime.now(KST)
    try: st = json.load(open(os.path.join(HERE, "paper", "state.json"), encoding="utf-8"))
    except Exception: st = {"started": None, "status": "running", "trades": []}
    try: hb = json.load(open(os.path.join(HERE, "..", "jobs_state.json"), encoding="utf-8")).get("heartbeat", "기록 없음")
    except Exception: hb = "기록 없음"
    meta = json.load(open(os.path.join(HERE, "models", "final.json"), encoding="utf-8"))["selected"]
    dev_hit = json.load(open(os.path.join(HERE, "results", "selection.json"), encoding="utf-8"))["dev"]["hit"]
    tr = st.get("trades", [])
    op = [t for t in tr if t["status"] == "open"]
    cl = sorted([t for t in tr if t["status"] == "closed"], key=lambda t: t["exit_date"], reverse=True)
    sk = [t for t in tr if t["status"] == "skipped"]
    slots = max(1, meta["n_week"] * math.ceil(meta["H"] / 5))
    r = [t["ret"] for t in sorted(cl, key=lambda t: t["exit_date"])]
    cum = sum(r) / slots if r else 0.0
    eq, peak, dd = 0.0, 0.0, 0.0
    for x in r:
        eq += x / slots; peak = max(peak, eq); dd = min(dd, eq - peak)
    week = (int((now.date() - dt.date.fromisoformat(st["started"])).days / 7) + 1) if st.get("started") else 0
    status = {"running": "운용 중", "stopped": "자동 중단", "finished": "12주 종료"}.get(st.get("status"), st.get("status"))
    try:
        hbt = dt.datetime.strptime(hb, "%Y-%m-%d %H:%M").replace(tzinfo=KST)
        alive = (now - hbt).total_seconds() < 3 * 3600
    except Exception:
        alive = False
    kpi = [("상태", status + (f" · {week}/12주차" if week else " · 첫 신호 대기")), ("열린 가상 거래", f"{len(op)}건"),
           ("청산", f"{len(cl)}건" + (f" · 적중 {sum(x > 0 for x in r)/len(r)*100:.0f}%" if r else "")),
           ("건당 평균", f"{sum(r)/len(r)*100:+.2f}%" if r else "-"), ("누적(자산 기준)", f"{cum*100:+.2f}%"),
           ("감시 릴레이", ("정상 " if alive else "⚠ 멈춤 의심 ") + hb)]
    h = [acct19(), "<h3>예측모델 12주 모의 운용</h3>", '<div class="kpi">' + "".join(f'<div class="{"r" if i == 0 else ""}"><b>{E(v)}</b><span>{E(k)}</span></div>' for i, (k, v) in enumerate(kpi)) + "</div>"]
    if st.get("status") == "stopped":
        h.append(f'<div class="box"><h3>자동 중단됨</h3><p>{E(st.get("stop_reason", ""))}</p></div>')
    pv = st.get("preview") or {}
    if pv.get("date"):
        h.append(f"<p class='mut'>최근 예비 신호({E(pv['date'][5:])} 저녁, 다음 날 아침 KRX로 확정): "
                 + (", ".join(E(n) for n in pv.get("names", [])) or "없음") + "</p>")
    # 열린 거래
    if op:
        rows = []
        for t in op:
            ed = dt.date.fromisoformat(t["entry_date"])
            used = wdays(ed, now.date() - dt.timedelta(days=1)) if now.date() > ed else 0
            px = t.get("entry_px")
            rows.append(f"<tr><td style='text-align:left'><b>{E(t['name'])}</b> {E(t['code'])}</td><td>{E(t['signal_date'][5:])}</td><td>{E(t['entry_date'][5:])}</td>"
                        f"<td>{won(px) if px else '오늘 시가'}</td><td>{won(px*(1+t['up'])) if px else '+' + str(int(t['up']*100)) + '%'}</td>"
                        f"<td>{won(px*(1-t['dn'])) if px else '−' + str(int(t['dn']*100)) + '%'}</td><td>{max(0, t['H']-used)}일</td>"
                        f"<td>{t['p']*100:.0f}%</td><td style='text-align:left;white-space:normal'>{E(t.get('why',''))}</td></tr>")
        h.append("<h3>열린 가상 거래</h3><div class='scroll'><table><thead><tr><th style='text-align:left'>종목</th><th>신호일</th><th>진입일</th><th>진입가</th>"
                 "<th>목표가</th><th>손절가</th><th>남은 기간</th><th>확률</th><th style='text-align:left'>근거 장면</th></tr></thead><tbody>" + "".join(rows) + "</tbody></table></div>")
    else:
        h.append("<p class='mut'>열린 가상 거래가 없습니다. 신호는 급락 직후 몰려 나오고 몇 주씩 없을 수 있습니다.</p>")
    if cl:
        rows = "".join(f"<tr><td style='text-align:left'>{E(t['name'])} {E(t['code'])}</td><td>{E(t['entry_date'][5:])}</td><td>{E(t['exit_date'][5:])}</td>"
                       f"<td>{E(t['exit'])}</td><td class='{'p' if t['ret'] > 0 else ''}'>{t['ret']*100:+.1f}%</td></tr>" for t in cl[:30])
        h.append("<h3>청산 기록(최근 30건)</h3><div class='scroll'><table><thead><tr><th style='text-align:left'>종목</th><th>진입</th><th>청산</th><th>사유</th><th>손익(비용 후)</th></tr></thead><tbody>" + rows + "</tbody></table></div>")
    if sk:
        h.append(f"<p class='mut'>미체결 {len(sk)}건(상한가 근처 시가): " + ", ".join(E(t['name']) for t in sk[-10:]) + "</p>")
    hit = sum(x > 0 for x in r) / len(r) if r else None
    try: rs = json.load(open(os.path.join(HERE, "paper", "run_status.json"), encoding="utf-8"))
    except Exception: rs = {}
    if rs and not rs.get("ok") and rs.get("date") == str(now.date()):
        h.append(f"<p class='mut'>⚠ 오늘 아침 계산 미완료({E(rs.get('last_try',''))}, {rs.get('tries',0)}회 시도): {E(rs.get('message',''))}. 11:30까지 10분마다 다시 시도합니다.</p>")
    h.append("<h3>자동 중단까지 남은 여유</h3><div class='bars'>"
             f"<div class='row'><span>누적 손익 (기준 −8%)</span><div class='trk'><div class='bar' style='left:{50 if cum>=0 else 50-min(50,-cum/0.16*100)}%;width:{min(50,abs(cum)/0.16*100)}%'></div></div><span class='v'>{cum*100:+.1f}%</span></div>"
             f"<div class='row'><span>고점 대비 (기준 −15%)</span><div class='trk'><div class='bar' style='left:{50-min(50,-dd/0.30*100)}%;width:{min(50,-dd/0.30*100)}%'></div></div><span class='v'>{dd*100:+.1f}%</span></div>"
             "</div>" + f"<p class='mut'>세 번째 기준: 청산 20건 이상에서 기대값이 마이너스이고 적중률이 {max(0,(dev_hit-0.15)*100):.0f}% 미만이면 중단"
             + (f" (현재 {len(r)}건, 적중률 {hit*100:.0f}%)" if r else "") + f". 갱신 {now:%m/%d %H:%M}.</p>")
    lp = json.dumps(live_paths(tr), ensure_ascii=False).replace("</", "<\\/")
    h.append(f'<script id="livepaths" type="application/json">{lp}</script>')
    h.append("<p class='mut'>종목별 차트는 아래 '신호 뒤 주가 흐름'의 '모의 운용 종목' 탭에서 봅니다.</p>" if tr else "")
    return "\n".join(h)


def main():
    p = os.path.join(HERE, "report.html")
    s = open(p, encoding="utf-8").read()
    body = render()
    s = re.sub(r"<!--PAPER-->.*?<!--/PAPER-->", lambda m: "<!--PAPER-->" + body + "<!--/PAPER-->", s, flags=re.S)
    open(p, "w", encoding="utf-8").write(s)
    # 예약 작업이 읽는 상태 한 줄(감시용)
    now = dt.datetime.now(KST)
    try: hb = json.load(open(os.path.join(HERE, "..", "jobs_state.json"), encoding="utf-8")).get("heartbeat", "")
    except Exception: hb = ""
    try: lr = json.load(open(os.path.join(HERE, "paper", "state.json"), encoding="utf-8")).get("last_run")
    except Exception: lr = None
    try: age = (now - dt.datetime.strptime(hb, "%Y-%m-%d %H:%M").replace(tzinfo=KST)).total_seconds() / 3600
    except Exception: age = 99
    try: rs = json.load(open(os.path.join(HERE, "paper", "run_status.json"), encoding="utf-8"))
    except Exception: rs = {}
    print(json.dumps({"heartbeat": hb, "heartbeat_age_h": round(age, 1), "relay_ok": age < 3,
                      "paper_ran_today": lr == str(now.date()), "weekday": now.weekday() < 5,
                      "paper_last_try": rs.get("last_try"), "paper_tries": rs.get("tries"),
                      "paper_message": rs.get("message")}, ensure_ascii=False))


if __name__ == "__main__":
    main()
