import os, time, requests, json
K = os.environ["KRX_API_KEY"].strip(); H = {"AUTH_KEY": K}
out = {}
for name, url in [("kospi", "https://data-dbg.krx.co.kr/svc/apis/sto/stk_bydd_trd"),
                  ("idx", "https://data-dbg.krx.co.kr/svc/apis/idx/kospi_dd_trd")]:
    for d in ("20150105", "20240105"):
        t = time.time(); r = requests.get(url, headers=H, params={"basDd": d}, timeout=60)
        out[f"{name}_{d}"] = {"status": r.status_code, "sec": round(time.time() - t, 2), "len": len(r.text), "head": r.text[:150]}
DK = os.environ.get("DART_API_KEY", "").strip()
t = time.time(); r = requests.get("https://opendart.fss.or.kr/api/corpCode.xml", params={"crtfc_key": DK}, timeout=120)
out["dart_corp"] = {"status": r.status_code, "len": len(r.content), "sec": round(time.time() - t, 1), "head": r.content[:80].decode("latin1")}
r = requests.get("https://opendart.fss.or.kr/api/fnlttMultiAcnt.json", params={"crtfc_key": DK, "corp_code": "00126380", "bsns_year": 2016, "reprt_code": "11013"}, timeout=60)
j = r.json(); out["dart_multi"] = {"status": j.get("status"), "msg": j.get("message"), "n": len(j.get("list", [])),
    "sample": [(x.get("account_nm"), x.get("fs_div"), x.get("sj_div"), x.get("thstrm_amount"), x.get("rcept_no")) for x in j.get("list", [])[:12]]}
print(json.dumps(out, ensure_ascii=False, indent=1))
json.dump(out, open("model/diag.json", "w"), ensure_ascii=False, indent=1)
# Thu Dec 17 03:02:15 KST 2026
# Thu Dec 17 06:34:57 KST 2026
