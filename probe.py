"""Temporary: show what candidate daily sources return to a GitHub runner."""
import io, re, urllib.request
import pandas as pd, yfinance as yf
UA={"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"}
def get(n,u,tail=4,head=6):
    print(f"\n=== {n}\n{u}")
    try:
        with urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=40) as r:
            t=r.read().decode("utf-8","replace"); print("status",r.status,r.headers.get("content-type"),len(t))
        L=[x for x in t.splitlines() if x.strip()]
        for x in L[:head]+["..."]+L[-tail:]: print("  |",x[:230])
        return t
    except Exception as e: print("  ERR",str(e)[:200])
get("MOF cur","https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/jgbcme.csv")
get("MOF all","https://www.mof.go.jp/english/policy/jgbs/reference/interest_rate/historical/jgbcme_all.csv")
get("BOJ TONA","https://www.stat-search.boj.or.jp/api/v1/getDataCode?format=csv&lang=en&db=FM01&code=STRDCLUCON&startDate=202512")
get("BOE 10y","https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=01/Dec/2025&Dateto=now&SeriesCodes=IUDMNPY&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N")
get("ECB AAA 10y","https://data-api.ecb.europa.eu/service/data/YC/B.U2.EUR.4F.G_N_A.SV_C_YM.SR_10Y?startPeriod=2026-12-01&format=csvdata&detail=dataonly")
get("BUBA 10y bund","https://api.statistiken.bundesbank.de/rest/download/BBSSY/D.REN.EUR.A630.000000WT1010.A?format=csv&lang=en&startPeriod=2026-12-01")
get("BUBA 10y term","https://api.statistiken.bundesbank.de/rest/download/BBSIS/D.I.ZST.ZI.EUR.S1311.B.A604.R10XX.R.A.A._Z._Z.A?format=csv&lang=en&startPeriod=2026-12-01")
get("SNB zimoma","https://data.snb.ch/api/cube/zimoma/data/csv/en?fromDate=2026-10",tail=12)
get("SNB gwdzid","https://data.snb.ch/api/cube/snbgwdzid/data/csv/en?fromDate=2026-12-20",tail=12)
get("SNB gwdzid dims","https://data.snb.ch/api/cube/snbgwdzid/dimensions/en",head=60)
get("SNB rendoblid","https://data.snb.ch/api/cube/rendoblid/data/csv/en?fromDate=2026-12-20",tail=12)
get("SNB rendoblid dims","https://data.snb.ch/api/cube/rendoblid/dimensions/en",head=60)
get("Stooq","https://stooq.com/q/d/l/?s=10chy.b&i=d")
print("\n=== Yahoo")
for s in ["CC=F","CCH27.NYB","CCK27.NYB","CCN27.NYB","COCO.L","KC=F","TA35.TA","^TA35.TA","^TA125.TA","^TNX"]:
    try:
        h=yf.Ticker(s).history(period="2y",auto_adjust=False)["Close"].dropna()
        print(s,len(h),h.index[0].date() if len(h) else "-",[ (str(d.date()),round(float(v),2)) for d,v in h.tail(3).items()])
    except Exception as e: print(s,"ERR",str(e)[:150])
print("\n=== Wikipedia")
for k,u in {"DJIA":"https://en.wikipedia.org/wiki/Dow_Jones_Industrial_Average","SPX":"https://en.wikipedia.org/wiki/List_of_S%26P_500_companies","NDX":"https://en.wikipedia.org/wiki/Nasdaq-100"}.items():
    try:
        h=urllib.request.urlopen(urllib.request.Request(u,headers={"User-Agent":"Mozilla/5.0"}),timeout=40).read().decode()
        for i,t in enumerate(pd.read_html(io.StringIO(h))):
            if len(t)>=25: print(k,i,t.shape,[str(c) for c in t.columns][:8])
    except Exception as e: print(k,"ERR",str(e)[:200])
