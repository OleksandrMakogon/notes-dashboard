def score_company(raw: dict, market_pe: float) -> dict:
    # 1. Якість бізнесу (0 - 100 балів)
    quality = 0
    rev_g = raw["rev_growth"] or 0
    op_m = raw["op_margin"] or 0
    gross_m = raw["gross_margin"] or 0
    roe = raw["roe"] or 0

    quality += 25 if rev_g >= 0.20 else (18 if rev_g >= 0.10 else (10 if rev_g > 0 else 0))
    quality += 20 if op_m >= 0.25 else (14 if op_m >= 0.15 else (7 if op_m > 0 else 0))
    quality += 15 if gross_m >= 0.60 else (10 if gross_m >= 0.40 else 5)
    quality += 20 if roe >= 0.20 else (12 if roe >= 0.10 else 5)
    quality += 20 if raw["total_cash"] >= raw["total_debt"] else 10

    grade = "A" if quality >= 80 else ("B" if quality >= 70 else ("C" if quality >= 55 else "D"))

    # 2. Оцінка ціни (лінзи)
    lens_score = 0
    f_pe = raw["forward_pe"]
    if f_pe:
        if f_pe < market_pe * 0.85:
            lens_score += 2
        elif f_pe <= market_pe * 1.15:
            lens_score += 1
        elif f_pe > market_pe * 1.5:
            lens_score -= 1

    peg = raw["peg"]
    if peg:
        if peg < 1.0:
            lens_score += 2
        elif peg <= 1.5:
            lens_score += 1
        elif peg > 2.2:
            lens_score -= 1

    adj_fcf = raw["fcf"] - raw["sbc"]
    fcf_yield = (adj_fcf / raw["market_cap"]) * 100
    if fcf_yield >= 4.0:
        lens_score += 1
    elif fcf_yield < 1.0:
        lens_score -= 1

    if lens_score >= 3:
        price_label = "Дешево"
    elif lens_score >= 1:
        price_label = "Справедлива"
    else:
        price_label = "Дорого, але росте" if rev_g >= 0.15 else "Дорого без росту"

    # 3. Арифметика х2 (CAGR на 5 років)
    conservative_g = min(max(raw["eps_growth"], 0.05), 0.25)
    base_pe = f_pe or raw["trailing_pe"] or 25.0
    target_pe = min(base_pe, 28.0)
    cagr_5y = ((1 + conservative_g) * ((target_pe / base_pe) ** (1 / 5)) - 1) * 100

    # 4. Вердикт
    if grade in ("A", "B") and lens_score >= 1 and cagr_5y >= 12:
        verdict = "BUY"
    elif grade in ("A", "B"):
        verdict = "BUY WAIT"
    elif grade == "C" and lens_score >= 3:
        verdict = "BUY"
    else:
        verdict = "AVOID"

    return {
        "ticker": raw["ticker"],
        "name": raw["name"],
        "sector": raw["sector"],
        "price": raw["price"],
        "change_1w_pct": raw["change_1w_pct"],
        "change_1m_pct": raw["change_1m_pct"],
        "quality_score": quality,
        "quality_grade": grade,
        "price_label": price_label,
        "forward_pe": raw["forward_pe"],
        "peg": raw["peg"],
        "fcf_yield_pct": round(fcf_yield, 2),
        "cagr_5y_pct": round(cagr_5y, 1),
        "verdict": verdict,
    }
