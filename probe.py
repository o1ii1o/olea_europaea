"""Temporary: show what candidate daily sources return to a GitHub runner."""
import io, json, urllib.request
import pandas as pd
from concurrent.futures import ThreadPoolExecutor
UA={"User-Agent":"Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36","Accept":"application/json,text/csv,text/html,*/*","Accept-Language":"en-US,en;q=0.9"}
def get(a):
    n,u,head,tail=a; out=[f"\n=== {n}\n{u}"]
    try:
        with urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=25) as r:
            t=r.read().decode("utf-8","replace"); out.append(f"status {r.status} {r.headers.get('content-type')} {len(t)}")
        out+= ["  < "+t[:head].replace("\n","\\n"),"  > "+t[-tail:].replace("\n","\\n")]
    except Exception as e: out.append("  ERR "+str(e)[:200])
    return "\n".join(out)
J=[]
for s in ["UK10Y-GB","CH10Y-CH","DE10Y-DE","JP10Y-JP"]:
    J.append(("CNBC hist "+s,f"https://ts-api.cnbc.com/harmony/app/charts/1Y.json?symbol={s}",500,500))
J+=[("CNBC quote","https://quote.cnbc.com/quote-html-webservice/restQuote/symbolType/symbol?symbols=UK10Y-GB%7CCH10Y-CH%7CDE10Y-DE%7CJP10Y-JP&requestMethod=itv&noform=1&partnerId=2&fund=1&exthrs=1&output=json&events=1",3500,300),
("SIX saron csv","https://www.six-group.com/exchanges/downloads/indexdata/hsrron.csv",300,300),
("SIX fqs","https://www.six-group.com/fqs/ref.json?select=ShortName,ISIN,ValorId,ClosingPrice,ClosingDate,PreviousClosingPrice&where=ISIN=CH0049613687",500,100),
("SNB gwdzid meta","https://data.snb.ch/api/cube/snbgwdzid/data/csv/en?fromDate=2026-12-28",600,100),
("SNB rendoeid","https://data.snb.ch/api/cube/rendeidglfd/data/csv/en?fromDate=2026-12-20",400,300),
("BOE zc","https://www.bankofengland.co.uk/boeapps/database/_iadb-fromshowcolumns.asp?csv.x=yes&Datefrom=10/Dec/2026&Dateto=now&SeriesCodes=IUDMNZC,IUDMNPY,IUDSOIA&CSVF=TN&UsingCodes=Y&VPD=Y&VFD=N",500,300),
("Nasdaq100 api","https://api.nasdaq.com/api/quote/list-type/nasdaq100",500,300),
("QQQ holdings","https://dng-api.invesco.com/cache/v1/accounts/en_US/shareclasses/QQQ/holdings/fund?idType=ticker&productType=ETF",400,200),
]
with ThreadPoolExecutor(8) as ex: print("\n".join(ex.map(get,J)))
for k,u in {"DJIA":"https://en.wikipedia.org/wiki/Dow_Jones_Industrial_Average","NDX":"https://en.wikipedia.org/wiki/Nasdaq-100","NDXL":"https://en.wikipedia.org/wiki/List_of_Nasdaq-100_companies","DJL":"https://en.wikipedia.org/wiki/Historical_components_of_the_Dow_Jones_Industrial_Average"}.items():
    try:
        h=urllib.request.urlopen(urllib.request.Request(u,headers=UA),timeout=40).read().decode()
        print(k,len(h),"links:",sorted({x[:60] for x in __import__('re').findall(r'/wiki/([^"#]*(?:omponent|compan)[^"#]*)',h)})[:12])
        for i,t in enumerate(pd.read_html(io.StringIO(h))): print(" ",k,i,t.shape,[str(c)[:25] for c in t.columns][:6])
    except Exception as e: print(k,"ERR",str(e)[:200])
