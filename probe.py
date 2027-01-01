"""Temporary: show what candidate daily sources return to a GitHub runner."""
import io, json, re, urllib.request
import pandas as pd
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
UA={"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"}
def raw(u): return urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=25).read().decode("utf-8","replace")
def saron(u):
    try:
        t=raw(u); return f"\n=== {u} {len(t)}\n"+"\n".join("  "+re.sub(r"\s+"," ",t[max(0,m.start()-250):m.end()+450]) for m in list(re.finditer("SARON",t))[:3])+"\nHEAD "+t[:300]
    except Exception as e: return f"\n=== {u} ERR {str(e)[:150]}"
def wiki(p):
    try: return f"\n=== {p}\n"+"\n".join(f"  {i} {t.shape} {[str(c)[:20] for c in t.columns][:6]} {t.iloc[0].astype(str).str[:20].tolist()[:5]}" for i,t in enumerate(pd.read_html(io.StringIO(raw("https://en.wikipedia.org/wiki/"+p)))) if len(t)>=20)
    except Exception as e: return f"\n=== {p} ERR {str(e)[:150]}"
def qqq(_):
    h=json.loads(raw("https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/QQQ/holdings/fund?idType=ticker&productType=ETF"))["holdings"]
    return f"\n=== QQQ {Counter((x['securityTypeCode'],x['securityTypeName']) for x in h)}\n"+str([x['ticker'] for x in h])
def cube(_):
    return "\n=== SARON daily rows\n"+"\n".join(l for l in raw("https://data.snb.ch/api/cube/snbgwdzid/data/csv/en?fromDate=2026-12-01").splitlines() if "SARON" in l)
def boj(_):
    return "\n=== BOJ tail\n"+"\n".join(raw("https://www.stat-search.boj.or.jp/api/v1/getDataCode?format=csv&lang=en&db=FM01&code=STRDCLUCON&startDate=202612").splitlines()[-34:])
jobs=[(saron,u) for u in ["https://www.snb.ch/public/en/rss/interestRates","https://www.snb.ch/en/the-snb/mandates-goals/statistics/statistics-pub/current_interest_exchange_rates"]]
jobs+=[(wiki,p) for p in ["List_of_NASDAQ-100_companies","List_of_Dow_Jones_Industrial_Average_companies"]]+[(qqq,0),(cube,0),(boj,0)]
def run(j):
    try: return j[0](j[1])
    except Exception as e: return f"\n=== {j[0].__name__} ERR {str(e)[:200]}"
with ThreadPoolExecutor(8) as ex: print("\n".join(ex.map(run,jobs)))
