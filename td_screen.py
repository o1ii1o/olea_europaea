#!/usr/bin/env python3
"""Daily TD Sequential screen for Dow Jones, S&P 500 and Nasdaq 100 stocks.

For every constituent of the three indices we pull ~1y of daily bars from
yfinance and compute Tom DeMark's TD Sequential:

  * TD Setup   — 9 consecutive closes below (buy) / above (sell) the close 4
                 bars earlier.  Completion at count 9.
  * TD Countdown — after a completed setup, count bars whose close is <= the
                 low 2 bars earlier (buy) / >= the high 2 bars earlier (sell).
                 Completion at count 13.

The screen reports the signals that COMPLETED on the most recent daily bar,
split into Bullish (buy setup / buy countdown) and Bearish (sell setup /
sell countdown), and injects them into index.html between marker comments.

Countdown here uses the standard aggregation (close vs low[-2] / high[-2]);
the finer deferral/cancellation nuances are not modelled.
"""

import io
import re
import sys
import time
import urllib.request
from zoneinfo import ZoneInfo
from datetime import datetime

import pandas as pd
import yfinance as yf

from pathlib import Path

HTML_FILE = Path(__file__).parent / "index.html"

# Wikipedia constituent pages.  (url, minimum plausible row count for the
# components table — used to pick the right table on the page.)
INDEX_SOURCES = {
    "DJIA": ("https://en.wikipedia.org/wiki/List_of_Dow_Jones_Industrial_Average_companies", 25),
    "SPX":  ("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", 400),
    "NDX":  ("https://en.wikipedia.org/wiki/List_of_NASDAQ-100_companies", 90),
}

# Short badge letters shown next to each ticker.
INDEX_BADGE = {"DJIA": "D", "SPX": "S", "NDX": "N"}

# Stable fallback for the Dow 30 if Wikipedia scraping fails.
DJIA_FALLBACK = [
    "AAPL", "AMGN", "AMZN", "AXP", "BA", "CAT", "CRM", "CSCO", "CVX", "DIS",
    "GS", "HD", "HON", "IBM", "JNJ", "JPM", "KO", "MCD", "MMM", "MRK",
    "MSFT", "NKE", "NVDA", "PG", "SHW", "TRV", "UNH", "V", "VZ", "WMT",
]


# ── Constituents ────────────────────────────────────────────────────────────

def _norm(sym):
    """Normalise a Wikipedia ticker to the yfinance form (BRK.B -> BRK-B)."""
    return str(sym).strip().upper().replace(".", "-")


def _members_from_html(html, min_rows):
    """Return the ticker column of the largest Symbol/Ticker table on a page."""
    best = []
    for table in pd.read_html(io.StringIO(html)):
        col = next((c for c in table.columns
                    if str(c).strip() in ("Symbol", "Ticker", "Ticker symbol")), None)
        if col is None:
            continue
        syms = [_norm(s) for s in table[col].tolist()
                if isinstance(s, str) or not pd.isna(s)]
        syms = [s for s in syms if re.fullmatch(r"[A-Z][A-Z0-9-]{0,6}", s)]
        if len(syms) >= min_rows and len(syms) > len(best):
            best = syms
    return best


def get_index_members():
    """Return {ticker: set(index_keys)} across DJIA / SPX / NDX."""
    members = {}
    for key, (url, min_rows) in INDEX_SOURCES.items():
        syms = []
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=45) as resp:
                html = resp.read().decode("utf-8", "replace")
            syms = _members_from_html(html, min_rows)
        except Exception as exc:  # noqa: BLE001
            print(f"  {key}: fetch/parse failed ({str(exc)[:200]})")
        if not syms and key == "DJIA":
            syms = DJIA_FALLBACK
            print(f"  {key}: using hardcoded fallback ({len(syms)} names)")
        print(f"  {key}: {len(syms)} names")
        if not syms:
            print(f"::warning::{key}: no constituents found, index not screened")
        for s in syms:
            members.setdefault(s, set()).add(key)
    return members


# ── Prices ──────────────────────────────────────────────────────────────────

def _download(chunk, period, attempts=3):
    """yf.download one chunk with retries (Yahoo rate-limits bulk pulls)."""
    for a in range(attempts):
        try:
            data = yf.download(chunk, period=period, group_by="ticker",
                               auto_adjust=False, progress=False, threads=True)
            if data is not None and not data.empty:
                return data
        except Exception as exc:  # noqa: BLE001
            print(f"    download attempt {a + 1}/{attempts}: {exc}")
        time.sleep(3 * (a + 1))
    return None


def fetch_history(tickers, period="1y", batch=50, retry=True):
    """Return {ticker: (dates, highs, lows, closes)} chronological."""
    out = {}
    for k in range(0, len(tickers), batch):
        chunk = tickers[k:k + batch]
        data = _download(chunk, period)
        if data is None:
            print(f"  price batch {k // batch}: no data after retries")
            continue
        for t in chunk:
            try:
                df = data[t] if isinstance(data.columns, pd.MultiIndex) else data
                df = df[["High", "Low", "Close"]].dropna()
                if len(df) < 20:
                    continue
                out[t] = (
                    list(df.index),
                    [float(v) for v in df["High"]],
                    [float(v) for v in df["Low"]],
                    [float(v) for v in df["Close"]],
                )
            except (KeyError, IndexError, TypeError, ValueError):
                continue
    missing = [t for t in tickers if t not in out]
    if missing and retry:  # a bulk download can drop a ticker at random
        print(f"  retrying {len(missing)} tickers: {' '.join(missing[:20])}")
        out.update(fetch_history(missing, period, batch, retry=False))
    return out


# ── TD Sequential ─────────────────────────────────────────────────────────────

def td_last_bar_signals(highs, lows, closes):
    """Return the set of TD signals COMPLETED on the last bar.

    Elements are among: 'buy_setup', 'sell_setup', 'buy_countdown',
    'sell_countdown'.
    """
    n = len(closes)
    if n < 13:          # need 4-bar lookback + a 9-count to complete a setup
        return set()
    buy = sell = 0
    cd_dir, cd_count = None, 0
    last = n - 1
    signals = set()
    for i in range(n):
        buy = buy + 1 if (i >= 4 and closes[i] < closes[i - 4]) else 0
        sell = sell + 1 if (i >= 4 and closes[i] > closes[i - 4]) else 0

        if buy == 9:
            if i == last:
                signals.add("buy_setup")
            cd_dir, cd_count = "buy", 0            # start / restart buy countdown
        if sell == 9:
            if i == last:
                signals.add("sell_setup")
            cd_dir, cd_count = "sell", 0           # start / restart sell countdown

        if cd_dir == "buy" and i >= 2 and closes[i] <= lows[i - 2]:
            cd_count += 1
            if cd_count == 13:
                if i == last:
                    signals.add("buy_countdown")
                cd_dir, cd_count = None, 0
        elif cd_dir == "sell" and i >= 2 and closes[i] >= highs[i - 2]:
            cd_count += 1
            if cd_count == 13:
                if i == last:
                    signals.add("sell_countdown")
                cd_dir, cd_count = None, 0
    return signals


def rsi(closes, period=14):
    """Wilder's RSI on the last bar; None if not enough data."""
    if len(closes) < period + 1:
        return None
    gains = losses = 0.0
    for i in range(1, period + 1):
        d = closes[i] - closes[i - 1]
        gains += d if d > 0 else 0.0
        losses += -d if d < 0 else 0.0
    avg_gain, avg_loss = gains / period, losses / period
    for i in range(period + 1, len(closes)):
        d = closes[i] - closes[i - 1]
        avg_gain = (avg_gain * (period - 1) + (d if d > 0 else 0.0)) / period
        avg_loss = (avg_loss * (period - 1) + (-d if d < 0 else 0.0)) / period
    if avg_loss == 0:
        return 100.0
    return 100.0 - 100.0 / (1.0 + avg_gain / avg_loss)


def sma_series(vals, period):
    """Simple moving average as a list (None until enough data)."""
    out = [None] * len(vals)
    s = 0.0
    for i, v in enumerate(vals):
        s += v
        if i >= period:
            s -= vals[i - period]
        if i >= period - 1:
            out[i] = s / period
    return out


def hl_break(closes, window=252):
    """'high' / 'low' if the latest close is a fresh closing high/low, else None."""
    n = len(closes)
    if n < 30:
        return None
    prior = (closes[-window:] if n > window else closes)[:-1]
    if not prior:
        return None
    if closes[-1] > max(prior):
        return "high"
    if closes[-1] < min(prior):
        return "low"
    return None


def ma_cross(closes, fast=50, slow=200, recent=5):
    """('golden'|'death', days_ago) if a 50/200 SMA cross happened in the last
    `recent` sessions, else None."""
    n = len(closes)
    if n < slow + recent + 1:
        return None
    f, s = sma_series(closes, fast), sma_series(closes, slow)
    for i in range(n - 1, n - 1 - recent, -1):
        if None in (f[i], s[i], f[i - 1], s[i - 1]):
            continue
        if f[i - 1] <= s[i - 1] and f[i] > s[i]:
            return ("golden", n - 1 - i)
        if f[i - 1] >= s[i - 1] and f[i] < s[i]:
            return ("death", n - 1 - i)
    return None


def bb_squeeze(closes, period=20, lookback=120, mult=2.0):
    """Return the current Bollinger bandwidth if it is the tightest over the
    last `lookback` sessions (a squeeze), else None."""
    n = len(closes)
    if n < period + 20:
        return None
    bw = [None] * n
    for i in range(period - 1, n):
        w = closes[i - period + 1:i + 1]
        m = sum(w) / period
        if not m:
            continue
        sd = (sum((x - m) ** 2 for x in w) / period) ** 0.5
        bw[i] = (2 * mult * sd) / m           # (upper - lower) / middle
    vals = [b for b in bw[-lookback:] if b is not None]
    if len(vals) < 20 or bw[-1] is None:
        return None
    return bw[-1] if bw[-1] <= min(vals) else None


# ── HTML rendering ────────────────────────────────────────────────────────────

def _badges(idx_set):
    return "".join(INDEX_BADGE[k] for k in ("DJIA", "SPX", "NDX") if k in idx_set)


# Names shown per list before the rest folds into a "+N more" toggle.
MAX_SHOWN = 12


def render_items(rows):
    """rows: pre-sorted list of dict(ticker, badges, tag, tag_cls, px).

    Returns the match count followed by one chip per stock.  `tag` is optional.
    """
    chips = []
    for r in rows:
        tag = f'<span class="td-sig {r["tag_cls"]}">{r["tag"]}</span>' if r.get("tag") else ""
        chips.append(
            f'<a class="td-item" href="https://finviz.com/quote.ashx?t={r["ticker"]}" '
            f'target="_blank" rel="noopener noreferrer">'
            f'<span class="td-tkr">{r["ticker"]}</span>'
            f'<span class="td-idx">{r["badges"]}</span>{tag}'
            f'<span class="td-px">{r["px"]}</span></a>'
        )
    if not chips:
        return '<span class="td-count td-none">none</span>'
    out = [f'<span class="td-count">{len(chips)}</span>'] + chips[:MAX_SHOWN]
    if len(chips) > MAX_SHOWN:
        out += [f'<details class="td-more"><summary>+{len(chips) - MAX_SHOWN} more</summary>'
                '<div class="td-list">'] + chips[MAX_SHOWN:] + ["</div></details>"]
    return "\n".join(out)


def replace_marker(content, name, inner):
    start, end = f"<!--{name}_START-->", f"<!--{name}_END-->"
    i = content.index(start) + len(start)
    j = content.index(end, i)
    return content[:i] + inner + content[j:]


def fmt_px(v):
    return f"{v:,.2f}" if v >= 10 else f"{v:.3f}"


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    print("Fetching index constituents ...")
    members = get_index_members()
    tickers = sorted(members)
    if not tickers:
        print("No constituents resolved — index.html left unchanged.")
        return
    print(f"Screening {len(tickers)} unique tickers ...")

    prices = fetch_history(tickers)
    print(f"Got price history for {len(prices)} / {len(tickers)} tickers.")
    if not prices:
        sys.exit("No price history — index.html left unchanged.")

    bullish, bearish, oversold, overbought = [], [], [], []
    new_highs, new_lows, golden, death, squeeze = [], [], [], [], []
    data_date = None
    for t in tickers:
        hist = prices.get(t)
        if not hist:
            continue
        dates, highs, lows, closes = hist
        if data_date is None or dates[-1] > data_date:
            data_date = dates[-1]
        row = dict(ticker=t, badges=_badges(members[t]), px=fmt_px(closes[-1]))

        sig = td_last_bar_signals(highs, lows, closes)
        if "buy_countdown" in sig:
            bullish.append({**row, "tag": "C13", "tag_cls": "td-c13", "sort": (0, t)})
        elif "buy_setup" in sig:
            bullish.append({**row, "tag": "S9", "tag_cls": "td-s9", "sort": (1, t)})
        if "sell_countdown" in sig:
            bearish.append({**row, "tag": "C13", "tag_cls": "td-c13", "sort": (0, t)})
        elif "sell_setup" in sig:
            bearish.append({**row, "tag": "S9", "tag_cls": "td-s9", "sort": (1, t)})

        r = rsi(closes)
        if r is not None and r < 30:
            oversold.append({**row, "tag": f"{r:.1f}", "tag_cls": "td-rsi", "sort": r})
        elif r is not None and r > 70:
            overbought.append({**row, "tag": f"{r:.1f}", "tag_cls": "td-rsi-ob", "sort": -r})

        hl = hl_break(closes)
        if hl == "high":
            new_highs.append({**row, "sort": t})
        elif hl == "low":
            new_lows.append({**row, "sort": t})

        cr = ma_cross(closes)
        if cr:
            kind, days = cr
            ago = "today" if days == 0 else f"{days}d ago"
            if kind == "golden":
                golden.append({**row, "tag": ago, "tag_cls": "td-gc", "sort": days})
            else:
                death.append({**row, "tag": ago, "tag_cls": "td-dc", "sort": days})

        bw = bb_squeeze(closes)
        if bw is not None:
            squeeze.append({**row, "tag": f"{bw * 100:.1f}%", "tag_cls": "td-sq", "sort": bw})

    print(f"Bullish: {len(bullish)}  |  Bearish: {len(bearish)}  |  "
          f"RSI<30: {len(oversold)}  |  RSI>70: {len(overbought)}  |  "
          f"52wH: {len(new_highs)}  |  52wL: {len(new_lows)}  |  "
          f"Golden: {len(golden)}  |  Death: {len(death)}  |  Squeeze: {len(squeeze)}")

    now_zurich = datetime.now(ZoneInfo("Europe/Zurich")).strftime("%d/%m %H:%M")
    dstr = data_date.strftime("%d/%m/%Y") if data_date is not None else "—"
    # Coverage is on the page so that a failed index list cannot go unnoticed.
    cover = " · ".join(f"{label} {sum(key in members[t] for t in prices)}"
                       for key, label in (("DJIA", "Dow"), ("SPX", "S&amp;P"), ("NDX", "Nasdaq")))
    stamp = (f"{len(prices)} stocks screened ({cover}) · close {dstr} · "
             f"updated {now_zurich} Zurich")

    content = HTML_FILE.read_text()
    content = replace_marker(content, "SCREENS_UPDATED", stamp)
    for marker, rows in (
        ("TD_BULLISH", bullish), ("TD_BEARISH", bearish),
        ("RSI_LIST", oversold), ("RSI_OB_LIST", overbought),
        ("HL_HIGH", new_highs), ("HL_LOW", new_lows),
        ("CROSS_GOLDEN", golden), ("CROSS_DEATH", death),
        ("SQZ_LIST", squeeze),
    ):
        rows = sorted(rows, key=lambda r: r["sort"])
        content = replace_marker(content, marker, "\n" + render_items(rows) + "\n")
    HTML_FILE.write_text(content)
    print(f"Wrote {HTML_FILE}")


if __name__ == "__main__":
    sys.exit(main())
