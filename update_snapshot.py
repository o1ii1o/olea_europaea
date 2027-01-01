#!/usr/bin/env python3
"""Fetch live market data and update the Market Snapshot in index.html.

Data sources (every one of them publishes daily):
  * yfinance – currencies, commodities, equity indices
  * FRED     – SOFR, US Treasury curve, €STR, SONIA (needs FRED_API_KEY)
  * CNBC     – Japanese, Swiss, German and UK 10-year benchmark yields
  * BoJ      – JPY overnight call rate (TONA)
  * SNB      – CHF SARON
Each row shows Last, Chg, Chg%, YTD% and the date of its own data point.  If a
source fails, the row already on the page is kept, with its own (older) date; a
different rate is never substituted under the same name.
"""

import csv
import io
import json
import os
from zoneinfo import ZoneInfo
import re
import urllib.request
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yfinance as yf

HTML_FILE = Path(__file__).parent / "index.html"
FRED_API_KEY = os.environ.get("FRED_API_KEY", "")

# Each section: (title, source, [(display_name, key), ...])
#   source "yf"   -> key is a yfinance ticker
#   source "rates" -> key is "<source>:<series>", see RATE_FETCHERS


def cocoa_contract(today=None):
    """Yahoo ticker of the active ICE cocoa contract.

    Yahoo's continuous "CC=F" returns no history, so we use the individual
    contract and roll to the next one a month before its delivery month.
    """
    today = today or datetime.now(timezone.utc).date()
    ahead = today + timedelta(days=30)
    for year in (ahead.year, ahead.year + 1):
        for month, code in ((3, "H"), (5, "K"), (7, "N"), (9, "U"), (12, "Z")):
            if (year, month) > (ahead.year, ahead.month):
                return f"CC{code}{year % 100:02d}.NYB"
    raise AssertionError("unreachable")


SECTIONS = [
    ("Currencies", "yf", [
        ("US Dollar Index", "DX-Y.NYB"),
        ("AUD/USD", "AUDUSD=X"),
        ("USD/JPY", "JPY=X"),
        ("USD/CHF", "CHF=X"),
        ("USD/ILS", "ILS=X"),
        ("EUR/CHF", "EURCHF=X"),
        ("EUR/USD", "EURUSD=X"),
        ("EUR/GBP", "EURGBP=X"),
        ("GBP/CHF", "GBPCHF=X"),
        ("GBP/USD", "GBPUSD=X"),
        ("USD/CAD", "CAD=X"),
        ("USD/MXN", "MXN=X"),
        ("USD/BRL", "BRL=X"),
        ("BTC/USD", "BTC-USD"),
        ("ETH/USD", "ETH-USD"),
    ]),
    ("Commodities", "yf", [
        ("S&amp;P GSCI", "^SPGSCI"),
        ("XAU/USD", "GC=F"),
        ("XAG/USD", "SI=F"),
        ("Platinum", "PL=F"),
        ("Palladium", "PA=F"),
        ("Crude Oil WTI", "CL=F"),
        ("Brent Oil", "BZ=F"),
        ("Natural Gas", "NG=F"),
        ("Copper", "HG=F"),
        ("Aluminum", "ALI=F"),
        ("Uranium", "SRUUF"),
        ("Cocoa", cocoa_contract()),
        ("Coffee", "KC=F"),
    ]),
    ("Rates", "rates", [
        ("USD SOFR", "fred:SOFR"),
        ("U.S. 3M", "fred:DGS3MO"),
        ("U.S. 1Y", "fred:DGS1"),
        ("U.S. 2Y", "fred:DGS2"),
        ("U.S. 5Y", "fred:DGS5"),
        ("U.S. 10Y", "fred:DGS10"),
        ("U.S. 30Y", "fred:DGS30"),
        ("JPY TONA", "boj:STRDCLUCON"),
        ("Japan 10Y", "cnbc:JP10Y-JP"),
        ("CHF SARON", "snb:SARON"),
        ("Swiss 10Y", "cnbc:CH10Y-CH"),
        ("EUR &euro;STR", "fred:ECBESTRVOLWGTTRMDMNRT"),
        # German Bund: the benchmark 10-year yield for the euro.
        ("Euro 10Y", "cnbc:DE10Y-DE"),
        ("BoE SONIA", "fred:IUDSOIA"),
        ("UK 10Y", "cnbc:UK10Y-GB"),
    ]),
    ("Global Market Indices", "yf", [
        ("MSCI World", "URTH"),
        ("Nikkei 225", "^N225"),
        ("Shanghai", "000001.SS"),
        ("Hang Seng", "^HSI"),
        ("Nifty 50", "^NSEI"),
        ("TA 35", "TA35.TA"),
        ("Euro Stoxx 50", "^STOXX50E"),
        ("SMI", "^SSMI"),
        ("DAX", "^GDAXI"),
        ("CAC 40", "^FCHI"),
        ("S&amp;P 500", "^GSPC"),
        ("Dow Jones", "^DJI"),
        ("Nasdaq 100", "^NDX"),
        ("S&amp;P 500 VIX", "^VIX"),
    ]),
]

URLS = {
    "US Dollar Index": "https://www.investing.com/currencies/us-dollar-index",
    "AUD/USD": "https://www.investing.com/currencies/aud-usd",
    "USD/JPY": "https://www.investing.com/currencies/usd-jpy",
    "USD/CHF": "https://www.investing.com/currencies/usd-chf",
    "USD/ILS": "https://www.investing.com/currencies/usd-ils",
    "EUR/CHF": "https://www.investing.com/currencies/eur-chf",
    "EUR/USD": "https://www.investing.com/currencies/eur-usd",
    "EUR/GBP": "https://www.investing.com/currencies/eur-gbp",
    "GBP/CHF": "https://www.investing.com/currencies/gbp-chf",
    "GBP/USD": "https://www.investing.com/currencies/gbp-usd",
    "USD/CAD": "https://www.investing.com/currencies/usd-cad",
    "USD/MXN": "https://www.investing.com/currencies/usd-mxn",
    "USD/BRL": "https://www.investing.com/currencies/usd-brl",
    "S&amp;P GSCI": "https://www.investing.com/commodities/real-time-futures",
    "XAU/USD": "https://www.investing.com/commodities/gold",
    "XAG/USD": "https://www.investing.com/commodities/silver",
    "Palladium": "https://www.investing.com/commodities/palladium",
    "Cocoa": "https://www.investing.com/commodities/us-cocoa",
    "Coffee": "https://www.investing.com/commodities/us-coffee-c",
    "BTC/USD": "https://www.investing.com/crypto/bitcoin",
    "ETH/USD": "https://www.investing.com/crypto/ethereum",
    "Platinum": "https://www.investing.com/commodities/platinum",
    "Crude Oil WTI": "https://www.investing.com/commodities/crude-oil",
    "Brent Oil": "https://www.investing.com/commodities/brent-oil",
    "Natural Gas": "https://www.investing.com/commodities/natural-gas",
    "Copper": "https://www.investing.com/commodities/copper",
    "Aluminum": "https://www.investing.com/commodities/aluminum",
    "Steel": "https://www.investing.com/commodities/us-steel-coil",
    "Uranium": "https://www.investing.com/commodities/uranium",
    "MSCI World": "https://www.investing.com/etfs/ishares-msci-world",
    "Nikkei 225": "https://www.investing.com/indices/japan-ni225",
    "Shanghai": "https://www.investing.com/indices/shanghai-composite",
    "Hang Seng": "https://www.investing.com/indices/hang-sen-40",
    "Nifty 50": "https://www.investing.com/indices/s-p-cnx-nifty",
    "TA 35": "https://www.investing.com/indices/ta-35",
    "Euro Stoxx 50": "https://www.investing.com/indices/eu-stoxx50",
    "SMI": "https://www.investing.com/indices/switzerland-20",
    "DAX": "https://www.investing.com/indices/germany-30",
    "CAC 40": "https://www.investing.com/indices/france-40",
    "S&amp;P 500": "https://www.investing.com/indices/us-spx-500",
    "Dow Jones": "https://www.investing.com/indices/us-30",
    "Nasdaq 100": "https://www.investing.com/indices/nq-100",
    "S&amp;P 500 VIX": "https://www.investing.com/indices/volatility-s-p-500",
}

# Rate rows link to the page of the source they come from.
RATE_LINKS = {
    "fred": "https://fred.stlouisfed.org/series/{}",
    "cnbc": "https://www.cnbc.com/quotes/{}",
    "boj": "https://www.stat-search.boj.or.jp/index_en.html",
    "snb": "https://www.snb.ch/en/srv/current_interest_exchange_rates",
}
for _section_title, _src, _instruments in SECTIONS:
    if _src == "rates":
        for _name, _key in _instruments:
            _kind, _series = _key.split(":", 1)
            URLS[_name] = RATE_LINKS[_kind].format(_series)


# ── Helpers ───────────────────────────────────────────────────────────────────

def ytd_from_series(dates, values):
    """YTD % using the prior year's final value as the baseline.

    dates/values are chronological (oldest first).  Returns None if no
    prior-year baseline is available.
    """
    if not values:
        return None
    last = values[-1]
    cur_year = dates[-1].year
    baseline = None
    for d, v in zip(dates, values):
        if d.year < cur_year:
            baseline = v  # keep the latest prior-year value
    if baseline is None:
        # No prior-year data: fall back to first value of the current year.
        for d, v in zip(dates, values):
            if d.year == cur_year:
                baseline = v
                break
    if not baseline:
        return None
    return (last - baseline) / abs(baseline) * 100


def fetch_yf(instruments):
    """Fetch yfinance instruments; return {name: dict(last, chg, chg_pct, ytd)}."""
    tickers = [k for _, k in instruments]
    print(f"Downloading {len(tickers)} yfinance tickers ...")
    data = yf.download(tickers, period="2y", progress=False)
    out = {}
    for name, ticker in instruments:
        try:
            closes = data["Close"][ticker].dropna()
            if len(closes) < 2:  # a bulk download can drop a ticker at random
                closes = yf.Ticker(ticker).history(
                    period="2y", auto_adjust=False)["Close"].dropna()
            if len(closes) < 2:
                print(f"  skip {ticker} ({name}): <2 points")
                continue
            last = float(closes.iloc[-1])
            prev = float(closes.iloc[-2])
            chg = last - prev
            chg_pct = (chg / prev) * 100 if prev else 0.0
            ytd = ytd_from_series(list(closes.index), [float(v) for v in closes])
            out[name] = dict(
                last=last, chg=chg, chg_pct=chg_pct, ytd=ytd,
                time=closes.index[-1].to_pydatetime(),
            )
        except (KeyError, IndexError, TypeError) as exc:
            print(f"  skip {ticker} ({name}): {exc}")
    return out


def fred_observations(series_id, limit=800):
    """Return (dates, values) chronological for a FRED series, or ([], []).

    Requests the most recent `limit` observations (sort_order=desc) so long
    daily histories don't return an old first page, then sorts ascending.
    `limit` (default 800) comfortably reaches back past the prior year-end
    needed for YTD on daily, weekly, or monthly series.
    """
    if not FRED_API_KEY:
        return [], []
    url = (
        "https://api.stlouisfed.org/fred/series/observations"
        f"?series_id={series_id}&api_key={FRED_API_KEY}&file_type=json"
        f"&sort_order=desc&limit={limit}"
    )
    try:
        with urllib.request.urlopen(url, timeout=30) as resp:
            payload = json.load(resp)
    except Exception as exc:  # noqa: BLE001 - network/JSON errors all skip
        print(f"  FRED error {series_id}: {exc}")
        return [], []
    pairs = []
    for obs in payload.get("observations", []):
        raw = obs.get("value")
        if raw in (None, "", "."):
            continue
        try:
            pairs.append((datetime.strptime(obs["date"], "%Y-%m-%d"), float(raw)))
        except (ValueError, KeyError):
            continue
    pairs.sort(key=lambda p: p[0])  # chronological (oldest first)
    dates = [d for d, _ in pairs]
    values = [v for _, v in pairs]
    return dates, values


def row_from_series(dates, values):
    """Build a snapshot row dict from an unordered (dates, values) series."""
    pairs = sorted(zip(dates, values), key=lambda p: p[0])
    dates = [d for d, _ in pairs]
    values = [v for _, v in pairs]
    last, prev = values[-1], values[-2]
    chg = last - prev
    return dict(
        last=last, chg=chg, chg_pct=(chg / abs(prev) * 100 if prev else 0.0),
        ytd=ytd_from_series(dates, values), time=dates[-1],
    )


def http_text(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read().decode("utf-8-sig", "replace")


def cnbc_observations(symbol):
    """Daily closes of a government-bond yield from CNBC's chart feed."""
    url = f"https://ts-api.cnbc.com/harmony/app/charts/1Y.json?symbol={symbol}"
    dates, values = [], []
    for bar in json.loads(http_text(url))["barData"]["priceBars"]:
        day = datetime.strptime(bar["tradeTime"][:8], "%Y%m%d")
        if day.weekday() < 5:  # the feed has a few stray weekend bars
            dates.append(day)
            values.append(float(bar["close"]))
    return dates, values


def boj_observations(code):
    """A daily money-market series from the Bank of Japan's statistics API."""
    start = datetime.now(timezone.utc).year - 1
    text = http_text(
        "https://www.stat-search.boj.or.jp/api/v1/getDataCode"
        f"?format=csv&lang=en&db=FM01&code={code}&startDate={start}01"
    )
    dates, values = [], []
    for row in csv.reader(io.StringIO(text)):
        # code, name, unit, frequency, category, last update, date, value
        if len(row) == 8 and row[0] == code and row[7] not in ("", "null"):
            dates.append(datetime.strptime(row[6], "%Y%m%d"))
            values.append(float(row[7]))
    return dates, values


def snb_observations(code):
    """SARON: history from the SNB data portal plus the SNB's daily RSS feed.

    The portal table is only refreshed about once a week; the RSS feed carries
    the latest fixing.
    """
    start = datetime.now(timezone.utc).year - 1
    text = http_text(
        "https://data.snb.ch/api/cube/snbgwdzid/data/csv/en"
        f"?dimSel=D0({code})&fromDate={start}-01-01"
    )
    series = {}
    for row in csv.reader(io.StringIO(text), delimiter=";"):
        if len(row) == 3 and row[1] == code and row[2]:
            series[datetime.strptime(row[0], "%Y-%m-%d")] = float(row[2])
    try:
        root = ET.fromstring(http_text("https://www.snb.ch/public/en/rss/interestRates"))
        for item in root.iter("item"):
            # e.g. "CH: -0.04 SARH 2026-12-30 SNB SARON"
            m = re.match(r"CH: (-?[\d.]+) SARH (\d{4}-\d\d-\d\d) ", item.findtext("title") or "")
            if m:
                series[datetime.strptime(m[2], "%Y-%m-%d")] = float(m[1])
    except Exception as exc:  # noqa: BLE001 - the portal history still stands
        print(f"::warning::SNB RSS feed failed, SARON may be a few days old: {str(exc)[:200]}")
    return list(series), list(series.values())


RATE_FETCHERS = {
    "fred": fred_observations,
    "cnbc": cnbc_observations,
    "boj": boj_observations,
    "snb": snb_observations,
}


def fetch_rates(instruments):
    """Fetch the rate series; return {name: dict(last, chg, chg_pct, ytd, time)}."""
    if not FRED_API_KEY:
        print("  FRED_API_KEY not set – FRED rates left unchanged.")
    out = {}
    for name, key in instruments:
        kind, series = key.split(":", 1)
        try:
            dates, values = RATE_FETCHERS[kind](series)
        except Exception as exc:  # noqa: BLE001 - one bad source must not stop the rest
            print(f"  {name}: {str(exc)[:200]}")
            continue
        if len(values) < 2:
            print(f"  {name}: <2 observations from {key}")
            continue
        out[name] = row_from_series(dates, values)
        print(f"  {name}: {out[name]['last']:.4f} ({fmt_data_time(out[name]['time'])}) from {kind}")
    return out


# ── Formatting ────────────────────────────────────────────────────────────────

def fmt_price(val):
    a = abs(val)
    if a >= 10:
        return f"{val:,.2f}"
    if a >= 1:
        return f"{val:.3f}"
    return f"{val:.4f}"


def fmt_change(val, ref):
    sign = "+" if val >= 0 else ""
    a = abs(ref)
    if a >= 10:
        return f"{sign}{val:,.2f}"
    if a >= 1:
        return f"{sign}{val:.3f}"
    return f"{sign}{val:.4f}"


def fmt_pct(val):
    if val is None:
        return "—", ""
    cls = "chg-pos" if val >= 0 else "chg-neg"
    sign = "+" if val >= 0 else ""
    return f"{sign}{val:.2f}%", cls


def fmt_data_time(dt):
    """Format the date a data point is valid for as DD/MM."""
    if dt is None:
        return "—"
    return dt.strftime("%d/%m")


# ── HTML generation ───────────────────────────────────────────────────────────

SECTION_TBODY = {
    "Rates": "snap-rates",
    "Commodities": "snap-commodities",
    "Global Market Indices": "snap-equities",
    "Currencies": "snap-currencies",
}


def build_rows(instruments, results, current=""):
    """Return the inner HTML rows (Name, Last, Chg, Chg%, YTD%, Time).

    The Time cell is each data point's own valid date/time, not the run time.
    `current` is the tbody now on the page: an instrument without fresh data
    keeps its row from there, provided that row links to the same source.
    """
    lines = []
    for name, _key in instruments:
        d = results.get(name)
        url = URLS.get(name)
        name_cell = f'<a href="{url}" target="_blank">{name}</a>' if url else name
        if not d:
            kept = next((ln for ln in current.splitlines()
                         if f"<td>{name_cell}</td>" in ln), None)
            print(f"::warning::{name}: no fresh data, "
                  + ("keeping the previous row" if kept else "row left out"))
            if kept:
                lines.append(kept)
            continue
        cls = "chg-pos" if d["chg"] >= 0 else "chg-neg"
        ytd_txt, ytd_cls = fmt_pct(d.get("ytd"))
        lines.append(
            f'                <tr>'
            f'<td>{name_cell}</td>'
            f'<td>{fmt_price(d["last"])}</td>'
            f'<td class="{cls}">{fmt_change(d["chg"], d["last"])}</td>'
            f'<td class="{cls}">{fmt_change(d["chg_pct"], 100)}%</td>'
            f'<td class="{ytd_cls}">{ytd_txt}</td>'
            f'<td class="snap-time">{fmt_data_time(d.get("time"))}</td>'
            f'</tr>'
        )
    return "\n".join(lines)


def get_tbody(content, tbody_id):
    open_tag = f'<tbody id="{tbody_id}">'
    i = content.index(open_tag) + len(open_tag)
    return content[i:content.index("</tbody>", i)]


def replace_tbody(content, tbody_id, rows_html):
    open_tag = f'<tbody id="{tbody_id}">'
    i = content.index(open_tag) + len(open_tag)
    j = content.index("</tbody>", i)
    return content[:i] + "\n" + rows_html + "\n              " + content[j:]


def update_html(results):
    content = HTML_FILE.read_text()
    now_zurich = datetime.now(ZoneInfo("Europe/Zurich"))
    stamp = now_zurich.strftime("%d/%m %H:%M")

    for section_title, _src, instruments in SECTIONS:
        tbody_id = SECTION_TBODY.get(section_title)
        if not tbody_id:
            continue
        rows = build_rows(instruments, results, get_tbody(content, tbody_id))
        if rows.strip():
            content = replace_tbody(content, tbody_id, rows)

    content = re.sub(
        r'(<span[^>]*id="snapshot-live-status"[^>]*>)[^<]*(</span>)',
        rf"\1Updated {stamp} Zurich\2",
        content,
    )
    HTML_FILE.write_text(content)
    print(f"Wrote {HTML_FILE}")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    results = {}
    for _title, src, instruments in SECTIONS:
        if src == "yf":
            results.update(fetch_yf(instruments))
        elif src == "rates":
            results.update(fetch_rates(instruments))

    total = sum(len(instr) for _, _, instr in SECTIONS)
    print(f"Fetched data for {len(results)} / {total} instruments.")
    if not results:
        print("No data fetched – index.html left unchanged.")
        return
    update_html(results)
    print("Done – open index.html in a browser to see the update.")


if __name__ == "__main__":
    main()
