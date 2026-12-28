import os
import statistics
import requests

BASE_URL = "https://financialmodelingprep.com/stable"


def _get_json(endpoint: str, params: dict) -> list | dict:
    try:
        resp = requests.get(f"{BASE_URL}/{endpoint}", params=params, timeout=15)
        if resp.status_code in (402, 403, 404):
            return []
        resp.raise_for_status()
        return resp.json()
    except Exception:
        return []


def get_market_pe(benchmark: str = "SPY") -> float:
    api_key = os.environ.get("FMP_API_KEY")
    if not api_key:
        return 22.0
    data = _get_json("quote", {"symbol": benchmark, "apikey": api_key})
    if isinstance(data, list) and data:
        pe = data[0].get("pe")
        if pe and pe > 0:
            return float(pe)
    return 22.0


def fetch_stock_data(symbol: str) -> dict:
    api_key = os.environ.get("FMP_API_KEY")
    if not api_key:
        raise RuntimeError("Не задано змінну середовища FMP_API_KEY")

    auth = {"symbol": symbol, "apikey": api_key}

    profile_list = _get_json("profile", auth)
    if not profile_list:
        raise ValueError(f"Не вдалося отримати профіль {symbol} з FMP")
    profile = profile_list[0]

    quote_list = _get_json("quote", auth)
    quote = quote_list[0] if isinstance(quote_list, list) and quote_list else {}

    inc_list = _get_json("income-statement", {**auth, "limit": 6}) or []
    bal_list = _get_json("balance-sheet-statement", {**auth, "limit": 2}) or []
    cf_list = _get_json("cash-flow-statement", {**auth, "limit": 2}) or []
    km_list = _get_json("key-metrics", {**auth, "limit": 5}) or []
    est_list = _get_json("analyst-estimates", {**auth, "limit": 3}) or []
    news_list = _get_json("stock-news", {"symbols": symbol, "limit": 3, "apikey": api_key}) or []

    price_now = float(quote.get("price") or profile.get("price") or 0.0)
    mcap = float(quote.get("marketCap") or profile.get("marketCap") or profile.get("mktCap") or 1.0)

    # Зміна ціни за 1 тиждень і 1 місяць
    hist_raw = _get_json("historical-price-eod/full", auth)
    hist_prices = hist_raw.get("historical", []) if isinstance(hist_raw, dict) else (hist_raw if isinstance(hist_raw, list) else [])
    closes = [float(d["close"]) for d in hist_prices if d.get("close")]
    if not price_now and closes:
        price_now = closes[0]

    price_1w = closes[5] if len(closes) > 5 else (closes[-1] if closes else price_now)
    price_1m = closes[21] if len(closes) > 21 else (closes[-1] if closes else price_now)
    chg_1w = round((price_now - price_1w) / price_1w * 100, 2) if price_1w else 0.0
    chg_1m = round((price_now - price_1m) / price_1m * 100, 2) if price_1m else 0.0

    # Звіт про прибутки та збитки (від найновішого року до старішого)
    revenues = [float(x["revenue"]) for x in inc_list if x.get("revenue") is not None]
    net_incomes = [float(x["netIncome"]) for x in inc_list if x.get("netIncome") is not None]
    shares = [
        float(x.get("weightedAverageShsOutDil") or x.get("weightedAverageShsOut"))
        for x in inc_list
        if (x.get("weightedAverageShsOutDil") or x.get("weightedAverageShsOut")) is not None
    ]

    latest_inc = inc_list[0] if inc_list else {}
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

    # Баланс і грошові потоки
    latest_bal = bal_list[0] if bal_list else {}
    total_debt = float(latest_bal.get("totalDebt") or 0.0)
    total_cash = float(
        latest_bal.get("cashAndShortTermInvestments")
        or latest_bal.get("cashAndCashEquivalents")
        or 0.0
    )

    latest_cf = cf_list[0] if cf_list else {}
    ocf = float(latest_cf.get("operatingCashFlow") or 0.0)
    capex = abs(float(latest_cf.get("capitalExpenditure") or 0.0))
    fcf = float(latest_cf.get("freeCashFlow") or (ocf - capex))
    sbc = abs(float(latest_cf.get("stockBasedCompensation") or 0.0))

    debt_issued = float(latest_cf.get("netDebtIssuance") or latest_cf.get("longTermNetDebtIssuance") or 0.0)
    stock_issued = float(latest_cf.get("commonStockIssuance") or 0.0)
    external_financing = max(0.0, debt_issued + stock_issued)

    # ROIC та історичні P/E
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

    # Фолбек для ROIC із балансу та звіту про прибутки
    if roic is None and latest_bal:
        equity = float(latest_bal.get("totalStockholdersEquity") or 0.0)
        inv_cap = equity + total_debt - total_cash
        if inv_cap > 0 and op_0 > 0:
            nopat = op_0 * (1.0 - (eff_tax_rate or 0.21))
            roic = nopat / inv_cap

    trailing_pe = float(quote["pe"]) if quote.get("pe") and float(quote["pe"]) > 0 else (pe_hist[0] if pe_hist else None)
    pe_avg = round(statistics.mean(pe_hist), 2) if pe_hist else trailing_pe
    pe_5y_min = round(min(pe_hist), 2) if pe_hist else None
    pe_3y_max = round(max(pe_hist[:3]), 2) if pe_hist else None
    pe_history_years = float(len(pe_hist))

    # Прогнози аналітиків (Forward EPS / Revenue growth / Forward P/E)
    rev_growth = None
    eps_growth = None
    forward_pe = None
    if est_list:
        est_sorted = sorted(est_list, key=lambda x: x.get("date", ""))
        nxt = est_sorted[0]
        est_rev = nxt.get("revenueAvg") or nxt.get("estimatedRevenueAvg")
        est_eps = nxt.get("epsAvg") or nxt.get("estimatedEpsAvg")
        if est_rev and rev_0 > 0:
            rev_growth = (float(est_rev) - rev_0) / rev_0
        if est_eps and float(est_eps) > 0:
            forward_pe = round(price_now / float(est_eps), 2)
            if eps_0 and float(eps_0) > 0:
                eps_growth = (float(est_eps) - float(eps_0)) / abs(float(eps_0))

    # Якщо прогнозів немає на поточному тарифі FMP — беремо темпи росту за останній рік
    if rev_growth is None and len(revenues) >= 2 and revenues[1] > 0:
        rev_growth = (revenues[0] - revenues[1]) / revenues[1]
    if eps_growth is None and ttm_eps_growth is not None:
        eps_growth = ttm_eps_growth

    peg = None
    basis_pe = forward_pe or trailing_pe
    if basis_pe and eps_growth and eps_growth > 0:
        peg = round(basis_pe / (eps_growth * 100), 2)

    country_raw = profile.get("country") or ""
    country = "United States" if country_raw in ("US", "USA", "United States") else country_raw

    headlines = [n["title"] for n in news_list[:3] if isinstance(n, dict) and n.get("title")]

    return {
        "ticker": symbol,
        "name": profile.get("companyName") or quote.get("name") or symbol,
        "sector": profile.get("sector") or "N/A",
        "country": country,
        "price": round(price_now, 2),
        "change_1w_pct": chg_1w,
        "change_1m_pct": chg_1m,
        "forward_pe": forward_pe,
        "trailing_pe": round(trailing_pe, 2) if trailing_pe else None,
        "pe_avg": pe_avg,
        "pe_5y_min": pe_5y_min,
        "pe_3y_max": pe_3y_max,
        "pe_history_years": pe_history_years,
        "peg": peg,
        "rev_growth": round(rev_growth, 4) if rev_growth is not None else None,
        "eps_growth": round(eps_growth, 4) if eps_growth is not None else None,
        "ttm_eps_growth": round(ttm_eps_growth, 4) if ttm_eps_growth is not None else None,
        "net_margin": round(net_margin, 4) if net_margin is not None else None,
        "op_margin": round(op_margin, 4) if op_margin is not None else None,
        "eff_tax_rate": round(eff_tax_rate, 4) if eff_tax_rate is not None else None,
        "roic": round(roic, 4) if roic is not None else None,
        "ocf": ocf,
        "capex": capex,
        "fcf": fcf,
        "sbc": sbc,
        "external_financing": external_financing,
        "market_cap": mcap,
        "total_debt": total_debt,
        "total_cash": total_cash,
        "ebitda": ebitda_0,
        "revenues_hist": revenues,
        "net_incomes_hist": net_incomes,
        "shares_hist": shares,
        "headlines": headlines,
    }
