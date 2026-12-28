import statistics
import yfinance as yf
from providers.fmp import _extract_yf_extras, _record_ntm_pe_snapshot


def _get_series(df, row_names: list[str]) -> list[float]:
    if df is None or df.empty:
        return []
    for name in row_names:
        if name in df.index:
            vals = df.loc[name].dropna().tolist()
            if vals:
                return [float(v) for v in vals]
    return []


def get_market_pe(benchmark: str = "SPY") -> float:
    try:
        info = yf.Ticker(benchmark).info or {}
        return float(info.get("forwardPE") or info.get("trailingPE") or 22.0)
    except Exception:
        return 22.0


def fetch_stock_data(symbol: str) -> dict:
    ticker = yf.Ticker(symbol)
    info = ticker.info or {}
    hist_5y = ticker.history(period="5y")

    if hist_5y.empty:
        raise ValueError(f"Немає історії цін для {symbol}")

    closes = hist_5y["Close"].dropna().tolist()
    price_now = float(closes[-1])
    price_1w = float(closes[-6]) if len(closes) >= 6 else float(closes[0])
    price_1m = float(closes[-22]) if len(closes) >= 22 else float(closes[0])

    inc = ticker.income_stmt
    bal = ticker.balance_sheet
    cf = ticker.cashflow

    revenues = _get_series(inc, ["Total Revenue", "Operating Revenue"])
    net_incomes = _get_series(inc, ["Net Income", "Net Income Common Stockholders"])
    op_incomes = _get_series(inc, ["Operating Income", "EBIT"])
    pretax_incomes = _get_series(inc, ["Pretax Income"])
    tax_provisions = _get_series(inc, ["Tax Provision"])
    shares = _get_series(inc, ["Basic Average Shares", "Diluted Average Shares"])

    ocfs = _get_series(cf, ["Operating Cash Flow", "Cash Flow From Continuing Operating Activities"])
    capexs = _get_series(cf, ["Capital Expenditure"])
    fcfs = _get_series(cf, ["Free Cash Flow"])
    sbcs = _get_series(cf, ["Stock Based Compensation"])
    debt_iss = _get_series(cf, ["Issuance Of Debt", "Net Issuance Payments Of Debt"])
    stock_iss = _get_series(cf, ["Issuance Of Capital Stock", "Common Stock Issuance"])

    total_debt_s = _get_series(bal, ["Total Debt"])
    cash_s = _get_series(bal, ["Cash Cash Equivalents And Short Term Investments", "Cash And Cash Equivalents"])
    equity_s = _get_series(bal, ["Stockholders Equity", "Total Equity Gross Minority Interest"])

    trailing_eps = info.get("trailingEps")
    trailing_pe = info.get("trailingPE")
    forward_pe = info.get("forwardPE")
    ntm_pe_days = _record_ntm_pe_snapshot(symbol, forward_pe)

    pe_avg = trailing_pe
    pe_5y_min = None
    pe_3y_max = None
    pe_history_years = round(len(closes) / 252.0, 1)

    if trailing_eps and trailing_eps > 0 and len(closes) > 60:
        pe_5y = [p / trailing_eps for p in closes[::21] if p > 0]
        pe_3y = [p / trailing_eps for p in closes[-756::21] if p > 0]
        if pe_5y:
            pe_avg = round(statistics.median(pe_5y), 2)
            pe_5y_min = round(min(pe_5y), 2)
        if pe_3y:
            pe_3y_max = round(max(pe_3y), 2)

    extras = _extract_yf_extras(ticker, info)

    eff_tax_rate = None
    if pretax_incomes and tax_provisions and pretax_incomes[0] > 0:
        eff_tax_rate = max(0.0, min(0.5, tax_provisions[0] / pretax_incomes[0]))

    total_debt = total_debt_s[0] if total_debt_s else float(info.get("totalDebt") or 0.0)
    total_cash = cash_s[0] if cash_s else float(info.get("totalCash") or 0.0)

    roic = None
    if op_incomes and equity_s:
        inv_cap = equity_s[0] + total_debt - total_cash
        if inv_cap > 0 and op_incomes[0] > 0:
            nopat = op_incomes[0] * (1.0 - (eff_tax_rate or 0.21))
            roic = round(nopat / inv_cap, 4)

    ocf = ocfs[0] if ocfs else float(info.get("operatingCashflow") or 0.0)
    capex = abs(capexs[0]) if capexs else 0.0
    fcf = fcfs[0] if fcfs else (float(info.get("freeCashflow")) if info.get("freeCashflow") else (ocf - capex))
    sbc = abs(sbcs[0]) if sbcs else 0.0
    ext_fin = max(0.0, (debt_iss[0] if debt_iss else 0.0) + (stock_iss[0] if stock_iss else 0.0))

    raw_news = getattr(ticker, "news", None) or []
    headlines = []
    for item in raw_news[:3]:
        content = item.get("content") if isinstance(item.get("content"), dict) else item
        title = content.get("title")
        if title:
            headlines.append(title)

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
        "ttm_eps_growth": info.get("earningsQuarterlyGrowth"),
        "net_margin": info.get("profitMargins"),
        "op_margin": info.get("operatingMargins"),
        "eff_tax_rate": eff_tax_rate,
        "roic": roic,
        "ocf": ocf,
        "capex": capex,
        "fcf": fcf,
        "quarterly_fcf": extras["quarterly_fcf"],
        "sbc": sbc,
        "external_financing": ext_fin,
        "market_cap": info.get("marketCap") or 1,
        "total_debt": total_debt,
        "total_cash": total_cash,
        "ebitda": info.get("ebitda"),
        "revenues_hist": revenues,
        "net_incomes_hist": net_incomes,
        "shares_hist": shares,
        "earnings_beats": extras["earnings_beats"],
        "earnings_total": extras["earnings_total"],
        "insider_summary": extras["insider_summary"],
        "headlines": headlines,
    }
