import json
import os
import statistics
import time
from datetime import datetime, timezone
import requests
import yfinance as yf

FMP_HOST = "https://financialmodelingprep.com"
BASE_URLS = [
    FMP_HOST + "/stable",
    FMP_HOST + "/api/v3",
]
CACHE_PATH = "data/fmp_cache.json"
PE_HIST_PATH = "data/pe_history.json"
CACHE_TTL_SECONDS = 7 * 24 * 3600


def _load_json_file(path: str) -> dict:
    if os.path.exists(path):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            return {}
    return {}


def _save_json_file(path: str, payload: dict) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)


def _record_ntm_pe_snapshot(symbol: str, forward_pe: float | None) -> int:
    hist = _load_json_file(PE_HIST_PATH)
    snapshots = hist.get(symbol, {})
    if forward_pe and 0 < forward_pe < 500:
        today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        snapshots[today_str] = round(float(forward_pe), 2)
        if len(snapshots) > 365:
            for old_key in sorted(snapshots.keys())[:-365]:
                del snapshots[old_key]
        hist[symbol] = snapshots
        _save_json_file(PE_HIST_PATH, hist)
    return len(snapshots)


def _fmp_get(endpoint: str, symbol: str, api_key: str, limit: int | None = None) -> list:
    for base in BASE_URLS:
        is_stable = base.endswith("/stable")
        url = f"{base}/{endpoint}" if is_stable else f"{base}/{endpoint}/{symbol}"
        params = {"symbol": symbol, "apikey": api_key} if is_stable else {"apikey": api_key}
        if limit is not None:
            params["limit"] = limit

        try:
            resp = requests.get(url, params=params, timeout=15)
            if resp.status_code != 200:
                print(f"[FMP] {endpoint} ({base.split('/')[-1]}): HTTP {resp.status_code}")
                continue
            data = resp.json()
            if isinstance(data, list) and data:
                return data
            print(f"[FMP] {endpoint}: неочікувана відповідь {str(data)[:120]}")
        except Exception as e:
            print(f"[FMP] {endpoint} помилка: {e}")
    return []

def _fetch_fmp_fundamentals(symbol: str, api_key: str) -> dict:
    inc_list = _fmp_get("income-statement", symbol, api_key, limit=5)
    if not inc_list:
        inc_list = _fmp_get("income-statement", symbol, api_key, limit=None)
    print(f"[FMP] {symbol}: отримано {len(inc_list)} річних звітів")
    if not inc_list:
        return {}

    bal_list = _fmp_get("balance-sheet-statement", symbol, api_key, limit=2)
    cf_list = _fmp_get("cash-flow-statement", symbol, api_key, limit=2)
    km_list = _fmp_get("key-metrics", symbol, api_key, limit=5)

    if not inc_list:
        return {}

    revenues = [float(x["revenue"]) for x in inc_list if x.get("revenue") is not None]
    net_incomes = [float(x["netIncome"]) for x in inc_list if x.get("netIncome") is not None]
    shares = [
        float(x.get("weightedAverageShsOutDil") or x.get("weightedAverageShsOut"))
        for x in inc_list
        if (x.get("weightedAverageShsOutDil") or x.get("weightedAverageShsOut")) is not None
    ]

    latest_inc = inc_list[0]
    prev_inc = inc_list[1] if len(inc_list) > 1 else {}

    rev_0 = float(latest_inc.get("revenue") or 0.0)
    ni_0 = float(latest_inc.get("netIncome") or 0.0)
    op_0 = float(latest_inc.get("operatingIncome") or 0.0)
    ebt_0 = float(latest_inc.get("incomeBeforeTax") or 0.0)
    tax_0 = float(latest_inc.get("incomeTaxExpense") or 0.0)
    ebitda_0 = float(latest_inc.get("ebitda") or 0.0)

    net_margin = (ni_0 / rev_0) if rev_0 > 0 else None
    op_margin = (op_0 / rev_0) if rev_0 > 0 else None
    eff_tax_rate = max(0.0, min(0.5, tax_0 / ebt_0)) if ebt_0 > 0 else None

    eps_0 = latest_inc.get("epsDiluted") or latest_inc.get("eps")
    eps_1 = prev_inc.get("epsDiluted") or prev_inc.get("eps")
    ttm_eps_growth = None
    if eps_0 is not None and eps_1 is not None and abs(float(eps_1)) > 0:
        ttm_eps_growth = (float(eps_0) - float(eps_1)) / abs(float(eps_1))

    latest_bal = bal_list[0] if bal_list else {}
    total_debt = float(latest_bal.get("totalDebt") or 0.0) if bal_list else None
    total_cash = (
        float(
            latest_bal.get("cashAndShortTermInvestments")
            or latest_bal.get("cashAndCashEquivalents")
            or 0.0
        )
        if bal_list
        else None
    )

    latest_cf = cf_list[0] if cf_list else {}
    ocf = float(latest_cf.get("operatingCashFlow") or 0.0) if cf_list else None
    capex = abs(float(latest_cf.get("capitalExpenditure") or 0.0)) if cf_list else None
    fcf = (
        float(latest_cf.get("freeCashFlow") or ((ocf or 0.0) - (capex or 0.0)))
        if cf_list
        else None
    )
    sbc = abs(float(latest_cf.get("stockBasedCompensation") or 0.0)) if cf_list else None

    debt_issued = float(latest_cf.get("netDebtIssuance") or latest_cf.get("longTermNetDebtIssuance") or 0.0)
    stock_issued = float(latest_cf.get("commonStockIssuance") or 0.0)
    external_financing = max(0.0, debt_issued + stock_issued)

    roic = None
    pe_hist = []
    for km in km_list:
        if roic is None:
            r_val = km.get("returnOnInvestedCapital") or km.get("roic")
            if r_val is not None:
                roic = float(r_val)
        pe_val = km.get("peRatio")
        if not pe_val and km.get("earningsYield") and float(km["earningsYield"]) > 0:
            pe_val = 1.0 / float(km["earningsYield"])
        if pe_val and 0 < float(pe_val) < 250:
            pe_hist.append(float(pe_val))

    if roic is None and latest_bal:
        equity = float(latest_bal.get("totalStockholdersEquity") or 0.0)
        inv_cap = equity + (total_debt or 0.0) - (total_cash or 0.0)
        if inv_cap > 0 and op_0 > 0:
            nopat = op_0 * (1.0 - (eff_tax_rate or 0.21))
            roic = nopat / inv_cap

    return {
        "revenues_hist": revenues,
        "net_incomes_hist": net_incomes,
        "shares_hist": shares,
        "net_margin": round(net_margin, 4) if net_margin is not None else None,
        "op_margin": round(op_margin, 4) if op_margin is not None else None,
        "eff_tax_rate": round(eff_tax_rate, 4) if eff_tax_rate is not None else None,
        "ttm_eps_growth": round(ttm_eps_growth, 4) if ttm_eps_growth is not None else None,
        "total_debt": total_debt,
        "total_cash": total_cash,
        "ebitda": ebitda_0 if ebitda_0 > 0 else None,
        "ocf": ocf,
        "capex": capex,
        "fcf": fcf,
        "sbc": sbc,
        "external_financing": external_financing,
        "roic": round(roic, 4) if roic is not None else None,
        "fmp_pe_hist": pe_hist,
    }


def _get_cached_fundamentals(symbol: str) -> dict:
    api_key = os.environ.get("FMP_API_KEY")
    cache = _load_json_file(CACHE_PATH)
    entry = cache.get(symbol)
    now = time.time()

    if entry and (now - entry.get("fetched_at", 0)) < CACHE_TTL_SECONDS and entry.get("data"):
        return entry["data"]

    if not api_key:
        return entry.get("data", {}) if entry else {}

    fresh = _fetch_fmp_fundamentals(symbol, api_key)
    if fresh:
        cache[symbol] = {"fetched_at": int(now), "data": fresh}
        _save_json_file(CACHE_PATH, cache)
        return fresh

    return entry.get("data", {}) if entry else {}

def _extract_yf_extras(ticker: yf.Ticker, info: dict) -> dict:
    rev_g = info.get("revenueGrowth")
    eps_y1 = info.get("earningsGrowth")
    eps_y2 = None

    try:
        ee = ticker.earnings_estimate
        if ee is not None and not ee.empty and "growth" in ee.columns:
            if "0y" in ee.index and ee.loc["0y", "growth"] is not None:
                v1 = float(ee.loc["0y", "growth"])
                if v1 == v1:
                    eps_y1 = v1
            if "+1y" in ee.index and ee.loc["+1y", "growth"] is not None:
                v2 = float(ee.loc["+1y", "growth"])
                if v2 == v2:
                    eps_y2 = v2
    except Exception:
        pass

    try:
        re = ticker.revenue_estimate
        if re is not None and not re.empty and "growth" in re.columns:
            if "0y" in re.index and re.loc["0y", "growth"] is not None:
                rv = float(re.loc["0y", "growth"])
                if rv == rv:
                    rev_g = rv
    except Exception:
        pass

    quarterly_fcf = list()
    ttm_fcf = None
    try:
        qcf = ticker.quarterly_cashflow
        if qcf is not None and not qcf.empty and "Free Cash Flow" in qcf.index:
            vals = [float(x) for x in qcf.loc["Free Cash Flow"].dropna().tolist()]
            quarterly_fcf = vals[:4]
            if len(vals) >= 4:
                ttm_fcf = sum(vals[:4])
    except Exception:
        pass

    ttm_eps_g = None
    try:
        qinc = ticker.quarterly_income_stmt
        if qinc is not None and not qinc.empty and "Net Income" in qinc.index:
            q_ni = [float(x) for x in qinc.loc["Net Income"].dropna().tolist()]
            if len(q_ni) >= 8 and abs(sum(q_ni[4:8])) > 0:
                ttm_eps_g = (sum(q_ni[:4]) - sum(q_ni[4:8])) / abs(sum(q_ni[4:8]))
            elif len(q_ni) >= 5 and abs(q_ni[4]) > 0:
                ttm_eps_g = (q_ni[0] - q_ni[4]) / abs(q_ni[4])
    except Exception:
        pass

    earnings_beats = None
    earnings_total = 0
    try:
        eh = ticker.earnings_history
        if eh is not None and not eh.empty and "epsActual" in eh.columns and "epsEstimate" in eh.columns:
            recent = eh.dropna(subset=["epsActual", "epsEstimate"]).tail(4)
            earnings_total = len(recent)
            if earnings_total > 0:
                earnings_beats = int((recent["epsActual"] >= recent["epsEstimate"]).sum())
    except Exception:
        pass

    insider_buys = 0
    insider_sales = 0
    try:
        it = ticker.insider_transactions
        if it is not None and not it.empty and "Text" in it.columns:
            for txt in it["Text"].dropna().astype(str).tolist()[:30]:
                low = txt.lower()
                if "purchase" in low or "buy" in low:
                    insider_buys += 1
                elif "sale" in low or "sold" in low:
                    insider_sales += 1
    except Exception:
        pass

    return {
        "rev_growth": rev_g,
        "eps_growth": eps_y1,
        "eps_growth_y2": eps_y2,
        "quarterly_fcf": quarterly_fcf,
        "ttm_fcf": ttm_fcf,
        "ttm_eps_g": ttm_eps_g,
        "earnings_beats": earnings_beats,
        "earnings_total": earnings_total,
        "insider_summary": {"buys": insider_buys, "sales": insider_sales},
    }

def get_market_pe(benchmark: str = "SPY") -> float:
    try:
        info = yf.Ticker(benchmark).info or {}
        return float(info.get("forwardPE") or info.get("trailingPE") or 22.0)
    except Exception:
        return 22.0


def fetch_stock_data(symbol: str) -> dict:
    fmp_data = _get_cached_fundamentals(symbol)

    ticker = yf.Ticker(symbol)
    info = ticker.info or {}
    hist_5y = ticker.history(period="5y")

    if hist_5y.empty:
        raise ValueError(f"Немає історії цін для {symbol}")

    closes = hist_5y["Close"].dropna().tolist()
    price_now = float(closes[-1])
    price_1w = float(closes[-6]) if len(closes) >= 6 else float(closes[0])
    price_1m = float(closes[-22]) if len(closes) >= 22 else float(closes[0])

    trailing_eps = info.get("trailingEps")
    trailing_pe = info.get("trailingPE")
    forward_pe = info.get("forwardPE")
    ntm_pe_days = _record_ntm_pe_snapshot(symbol, forward_pe)

    fmp_pe_hist = fmp_data.get("fmp_pe_hist") or []
    pe_avg = trailing_pe
    pe_5y_min = None
    pe_3y_max = None
    pe_history_years = round(len(closes) / 252.0, 1)

    if fmp_pe_hist:
        pe_avg = round(statistics.mean(fmp_pe_hist), 2)
        pe_5y_min = round(min(fmp_pe_hist), 2)
        pe_3y_max = round(max(fmp_pe_hist[:3]), 2)
        pe_history_years = max(pe_history_years, float(len(fmp_pe_hist)))
    elif trailing_eps and trailing_eps > 0 and len(closes) > 60:
        pe_5y = [p / trailing_eps for p in closes[::21] if p > 0]
        pe_3y = [p / trailing_eps for p in closes[-756::21] if p > 0]
        if pe_5y:
            pe_avg = round(statistics.median(pe_5y), 2)
            pe_5y_min = round(min(pe_5y), 2)
        if pe_3y:
            pe_3y_max = round(max(pe_3y), 2)

    extras = _extract_yf_extras(ticker, info)

    raw_news = getattr(ticker, "news", None) or []
    headlines = []
    for item in raw_news[:3]:
        content = item.get("content") if isinstance(item.get("content"), dict) else item
        title = content.get("title")
        if title:
            headlines.append(title)

    inc_yf = ticker.income_stmt
    ni_yf = (
        [float(x) for x in inc_yf.loc["Net Income"].dropna().tolist()]
        if (inc_yf is not None and not inc_yf.empty and "Net Income" in inc_yf.index)
        else []
    )
    rev_yf = (
        [float(x) for x in inc_yf.loc["Total Revenue"].dropna().tolist()]
        if (inc_yf is not None and not inc_yf.empty and "Total Revenue" in inc_yf.index)
        else []
    )
    shares_yf = (
        [float(x) for x in inc_yf.loc["Basic Average Shares"].dropna().tolist()]
        if (inc_yf is not None and not inc_yf.empty and "Basic Average Shares" in inc_yf.index)
        else []
    )

    roic_val = fmp_data.get("roic")
    if roic_val is None and info.get("sector") == "Financial Services" and info.get("returnOnEquity"):
        roic_val = round(float(info["returnOnEquity"]), 4)
    if roic_val is None:
        try:
            bal_yf = ticker.balance_sheet
            if inc_yf is not None and not inc_yf.empty and bal_yf is not None and not bal_yf.empty:
                op_inc = None
                for r_name in ("Operating Income", "EBIT"):
                    if r_name in inc_yf.index and not inc_yf.loc[r_name].dropna().empty:
                        op_inc = float(inc_yf.loc[r_name].dropna().iloc[0])
                        break

                eq = None
                for e_name in ("Stockholders Equity", "Total Equity Gross Minority Interest", "Common Stock Equity"):
                    if e_name in bal_yf.index and not bal_yf.loc[e_name].dropna().empty:
                        eq = float(bal_yf.loc[e_name].dropna().iloc[0])
                        break

                if op_inc is not None and eq is not None:
                    td = float(info.get("totalDebt") or 0.0)
                    tc = float(info.get("totalCash") or 0.0)
                    inv_cap = eq + td - tc
                    if inv_cap > 0 and op_inc > 0:
                        roic_val = round((op_inc * 0.79) / inv_cap, 4)
                    elif inv_cap <= 0 and op_inc > 0:
                        roic_val = 0.35
        except Exception:
            pass

    return {
        "ticker": symbol,
        "name": info.get("shortName", symbol),
        "sector": info.get("sector", "N/A"),
        "country": info.get("country"),
        "price": round(price_now, 2),
        "change_1w_pct": round((price_now - price_1w) / price_1w * 100, 2),
        "change_1m_pct": round((price_now - price_1m) / price_1m * 100, 2),
        "forward_pe": round(forward_pe, 2) if forward_pe else None,
        "trailing_pe": round(trailing_pe, 2) if trailing_pe else None,
        "ntm_pe_days": ntm_pe_days,
        "pe_avg": pe_avg,
        "pe_5y_min": pe_5y_min,
        "pe_3y_max": pe_3y_max,
        "pe_history_years": pe_history_years,
        "peg": info.get("trailingPegRatio") or info.get("pegRatio"),
        "rev_growth": extras["rev_growth"],
        "eps_growth": extras["eps_growth"],
        "eps_growth_y2": extras["eps_growth_y2"],
        "eps_step_1": extras["eps_growth_y2"],
        "ttm_eps_growth": extras["ttm_eps_g"] if extras["ttm_eps_g"] is not None else (fmp_data.get("ttm_eps_growth") or info.get("earningsQuarterlyGrowth")),
        "fcf": extras["ttm_fcf"] if extras["ttm_fcf"] is not None else (fmp_data.get("fcf") if fmp_data.get("fcf") is not None else info.get("freeCashflow")),
        "net_margin": fmp_data.get("net_margin") if fmp_data.get("net_margin") is not None else info.get("profitMargins"),
        "op_margin": fmp_data.get("op_margin") if fmp_data.get("op_margin") is not None else info.get("operatingMargins"),
        "eff_tax_rate": fmp_data.get("eff_tax_rate"),
        "roic": roic_val,
        "ocf": fmp_data.get("ocf") if fmp_data.get("ocf") is not None else info.get("operatingCashflow"),
        "capex": fmp_data.get("capex") or 0.0,
        "quarterly_fcf": extras["quarterly_fcf"],
        "sbc": fmp_data.get("sbc") or 0.0,
        "external_financing": fmp_data.get("external_financing") or 0.0,
        "market_cap": info.get("marketCap") or 1,
        "total_debt": fmp_data.get("total_debt") if fmp_data.get("total_debt") is not None else info.get("totalDebt"),
        "total_cash": fmp_data.get("total_cash") if fmp_data.get("total_cash") is not None else info.get("totalCash"),
        "ebitda": fmp_data.get("ebitda") or info.get("ebitda"),
        "revenues_hist": fmp_data.get("revenues_hist") or rev_yf,
        "net_incomes_hist": fmp_data.get("net_incomes_hist") or ni_yf,
        "shares_hist": fmp_data.get("shares_hist") or shares_yf,
        "earnings_beats": extras["earnings_beats"],
        "earnings_total": extras["earnings_total"],
        "insider_summary": extras["insider_summary"],
        "headlines": headlines,
    }
