import math
from constants import AI_RISK_MAP, MOAT_MAP, PREDICTABILITY_MAP

def grade_rank(g: str) -> int:
    return {"A": 5, "B": 4, "C": 3, "D": 2, "E": 1}[g]

def verdict_rank(v: str) -> int:
    return {
        "STRONG BUY": 5, "BUY": 4, "BUY WAIT": 3,
        "СПЕКУЛЯЦІЯ": 2, "AVOID": 1, "БРАКУЄ ДАНИХ": 0, "НЕ МІЙ СЕКТОР": 0,
    }.get(v, 0)

def build_decay_rates(
    step1: float,
    step2: float | None = None,
    decay: float = 0.90,
    floor: float = 0.04,
) -> list[float]:
    r1 = min(max(step1, -0.20), 1.0)
    rates = list((r1,))
    if step2 is not None:
        r2 = min(max(step2, -0.20), 1.0)
        rates.append(r2)
        prev = min(r2, 0.25)
    else:
        prev = min(r1, 0.25)

    while len(rates) < 5:
        nxt = min(0.25, max(floor, prev * decay)) if prev > floor else prev
        rates.append(nxt)
        prev = nxt
    return rates

def calc_5y_cagr_schedule(
    price_now: float,
    cur_mult: float,
    exit_mult: float,
    rates: list[float],
) -> dict:
    eps_mult = 1.0
    for r in rates[:5]:
        eps_mult *= (1.0 + r)

    price_ratio = eps_mult * (exit_mult / cur_mult)
    rates_pct = [round(r * 100, 1) for r in rates[:5]]
    if price_ratio <= 0 or price_now <= 0:
        return {
            "cagr_pct": -100.0,
            "years_to_2x": None,
            "exit_pe": round(exit_mult, 1),
            "target_price_5y": 0.0,
            "rates_pct": rates_pct,
        }

    cagr = (price_ratio ** (1.0 / 5.0)) - 1.0
    years_2x = round(math.log(2) / math.log(1.0 + cagr), 1) if cagr > 0.01 else None
    return {
        "cagr_pct": round(cagr * 100, 1),
        "years_to_2x": years_2x,
        "exit_pe": round(exit_mult, 1),
        "target_price_5y": round(price_now * price_ratio, 2),
        "rates_pct": rates_pct,
    }

def calc_quality_breakdown(raw: dict, profile: dict, eps_g: float | None) -> dict:
    missing = list()
    risks = list(profile.get("known_risks") or ())

    nis = raw.get("net_incomes_hist") or list()
    prof_streak = 0
    for val in nis:
        if val > 0:
            prof_streak += 1
        else:
            break

    if not nis:
        prof_pts = 7.5
        missing.append("роки прибутковості")
    elif prof_streak == 0:
        prof_pts = 0.0
    elif prof_streak >= 5:
        prof_pts = 15.0
    elif prof_streak >= 2:
        prof_pts = 9.8
    else:
        prof_pts = 5.2

    rev_g = raw.get("rev_growth")
    if rev_g is None:
        g_rev_pts = 2.0
        missing.append("прогноз росту виручки")
    else:
        g_rev_pts = 0.0 if rev_g < 0 else (2.0 if rev_g < 0.10 else (4.8 if rev_g < 0.20 else 8.0))

    if eps_g is None:
        g_eps_pts = 1.8
        missing.append("прогноз росту EPS")
    else:
        g_eps_pts = 0.0 if eps_g < 0 else (1.8 if eps_g < 0.10 else (4.2 if eps_g < 0.15 else (6.0 if eps_g < 0.25 else 7.0)))

    fcf_g = raw.get("fcf_growth") if raw.get("fcf_growth") is not None else eps_g
    g_fcf_pts = 1.25 if fcf_g is None else (0.0 if fcf_g < 0 else (1.2 if fcf_g < 0.10 else (3.0 if fcf_g < 0.15 else 5.0)))
    growth_pts = round(g_rev_pts + g_eps_pts + g_fcf_pts, 1)

    b_type = profile.get("business_type")
    has_b_type = b_type in PREDICTABILITY_MAP
    pred_pts = PREDICTABILITY_MAP[b_type] if has_b_type else 8.0
    if not has_b_type:
        missing.append("тип бізнесу")

    moat_name = profile.get("moat")
    has_moat = moat_name in MOAT_MAP
    base_moat = MOAT_MAP[moat_name] if has_moat else 6.0
    if not has_moat:
        missing.append("моат")

    ai_adj = AI_RISK_MAP.get(profile.get("ai_risk", "невідомо"), 0.0)
    moat_pts = max(0.0, min(15.0, base_moat + ai_adj))
    if ai_adj < 0:
        risks.append("Ризик від ШІ: може забрати частину бізнесу (враховано в балі моату)")

    net_m = raw.get("net_margin")
    op_m = raw.get("op_margin")
    eff_tax = raw.get("eff_tax_rate")
    stat_tax = 0.21 if raw.get("country") == "United States" else (eff_tax or 0.0)
    tax_used = max(eff_tax or 0.0, stat_tax)

    m_cand = list()
    if net_m is not None:
        m_cand.append(net_m)
    if op_m is not None:
        m_cand.append(op_m * (1.0 - tax_used))

    if not m_cand:
        margin_pts = 5.0
        eff_margin = None
        missing.append("маржа")
    else:
        eff_margin = min(m_cand)
        margin_pts = (
            0.0 if eff_margin < 0.10 else (2.0 if eff_margin < 0.15 else (
                4.0 if eff_margin < 0.20 else (6.0 if eff_margin < 0.30 else (8.0 if eff_margin < 0.45 else 10.0))
            ))
        )

    debt = raw.get("total_debt")
    cash = raw.get("total_cash")
    ebitda = raw.get("ebitda")
    nd_ebitda = None
    net_debt = None

    if debt is None or cash is None:
        balance_pts = 5.0
        missing.append("баланс")
    else:
        net_debt = debt - cash
        if net_debt <= 0:
            balance_pts = 10.0
        elif ebitda and ebitda > 0:
            nd_ebitda = net_debt / ebitda
            balance_pts = 7.0 if nd_ebitda <= 1.5 else (4.0 if nd_ebitda <= 3.0 else 1.0)
            if nd_ebitda > 1.5:
                risks.append(f"Чистий борг {round(nd_ebitda, 1)}x EBITDA (поріг 1.5x, враховано в балансі)")
        else:
            balance_pts = 1.0

    fcf = raw.get("fcf")
    sbc = raw.get("sbc")
    if fcf is not None and fcf > 0 and sbc is not None:
        sbc_ratio = sbc / fcf
        sbc_pts = 8.6 if sbc_ratio <= 0.05 else (7.1 if sbc_ratio <= 0.15 else (4.3 if sbc_ratio <= 0.30 else 1.4))
        if sbc_ratio > 0.15:
            risks.append(f"Виплати акціями (SBC): {round(sbc_ratio * 100)}% від FCF (враховано в капіталі)")
    else:
        sbc_pts = 5.0
        missing.append("SBC до FCF")

    roic = raw.get("roic")
    if roic is None:
        roic_pts = 8.6
        missing.append("ROIC")
    else:
        roic_pts = 10.0 if roic >= 0.30 else (9.6 if roic >= 0.20 else (8.6 if roic >= 0.10 else 6.6))

    shares = raw.get("shares_hist") or list()
    if len(shares) >= 2 and shares[1] > 0:
        share_chg = (shares[0] - shares[1]) / shares[1]
        shares_pts = 10.0 if share_chg <= 0 else (8.6 if share_chg <= 0.01 else 7.1)
        if share_chg > 0.01:
            risks.append(f"Розмиття акцій за рік: +{round(share_chg * 100, 1)}% (враховано в капіталі)")
    else:
        shares_pts = 8.6
        missing.append("кількість акцій за рік")

    cap_pts = round((sbc_pts + roic_pts + shares_pts) / 3.0, 1)
    g_src = profile.get("growth_source", "органічний")
    disp_pts = 2.0 if g_src == "поглинання" else (4.0 if g_src == "змішаний" else 5.0)

    breakdown = {
        "Прибутковість (15)": prof_pts,
        "Ріст (20)": growth_pts,
        "Прогнозованість (15)": pred_pts,
        "Моат (15)": moat_pts,
        "Маржа (10)": margin_pts,
        "Баланс (10)": balance_pts,
        "Капітал/SBC (10)": cap_pts,
        "Дисципліна (5)": disp_pts,
    }

    return {
        "raw_score": sum(breakdown.values()),
        "breakdown": breakdown,
        "missing": missing,
        "risks": risks,
        "prof_streak": prof_streak,
        "has_nis": bool(nis),
        "unclassified": (not has_b_type) and (not has_moat),
        "moat_name": moat_name,
        "moat_pts": moat_pts,
        "eff_margin": eff_margin,
        "net_debt": net_debt,
        "nd_ebitda": nd_ebitda,
    }

def evaluate_lenses(
    raw: dict,
    market_pe: float,
    grade: str,
    quality_score: float,
    mult: float | None,
    basis: str | None,
    peg: float | None,
    eps_g: float | None,
    base_cagr: float,
    adj_fcf_yield: float,
    capex_covered: bool,
    is_cycle_peak: bool,
) -> tuple[str, dict, int, list[str]]:
    price_flags = list()
    if not mult or not basis:
        return "Немає мультиплікатора", {}, 0, price_flags

    if mult >= 60:
        price_flags.append("Ціна акції далека від розумної (мультиплікатор >= 60)")
    elif mult >= 30 and not (peg is not None and peg < 1.0):
        price_flags.append("Акція надто дорога (стеля мультиплікатора 30, PEG >= 1)")

    r_sp = mult / market_pe
    l1 = (1 if grade in ("A", "B") else 0) if r_sp <= 1.0 else (0 if r_sp <= 1.3 else (-1 if r_sp <= 2.0 else -2))

    pe_min = raw.get("pe_5y_min")
    pe_max = raw.get("pe_3y_max")
    pe_avg = raw.get("pe_avg")
    hist_yrs = raw.get("pe_history_years") or 0.0
    t_pe = raw.get("trailing_pe")
    hist_cmp_mult = t_pe if (basis == "NTM P/E" and t_pe) else mult

    if pe_min and pe_max and pe_avg:
        l2 = 2 if hist_cmp_mult <= pe_min * 1.05 else (-2 if hist_cmp_mult >= pe_max * 0.95 else (1 if hist_cmp_mult < pe_avg * 0.90 else -1))
        if hist_yrs < 3.0 or basis == "NTM P/E":
            l2 = max(-1, min(1, l2))
    else:
        l2 = 0

    if peg is None or eps_g is None or eps_g <= 0:
        l3 = 0
    else:
        l3 = 2 if peg < 0.5 else (1 if peg < 1.0 else (0 if peg <= 1.3 else (-1 if peg <= 2.0 else -2)))
        if is_cycle_peak and l3 > 1:
            l3 = 1

    l4 = 2 if adj_fcf_yield >= 4.0 else (1 if adj_fcf_yield >= 3.0 else (0 if adj_fcf_yield >= 2.0 else (-1 if adj_fcf_yield >= 1.0 else -2)))
    if capex_covered and (raw.get("roic") or 0.0) >= 0.15 and l4 < -1:
        l4 = -1

    l5 = 0 if eps_g is None else (1 if eps_g >= 0.13 * 1.5 else (-1 if eps_g < 0.13 * 0.9 else 0))

    lenses = {
        "Проти S&P 500": l1,
        "Проти історії": l2,
        "PEG": l3,
        "FCF Yield після SBC": l4,
        "Ріст проти ринку": l5,
    }
    total = l1 + l2 + l3 + l4 + l5
    mcap = raw.get("market_cap") or 1
    if mcap >= 200_000_000_000 and mult <= 20.0 and grade in ("A", "B"):
        total += 1

    if eps_g is None:
        price_word = "Ріст невідомий, ціну не оцінюємо"
    elif mult <= 15.0 and quality_score < 60.0 and eps_g < 0.10:
        price_word = "Пастка дешевизни"
    else:
        force_exp = mult >= 30.0 and eps_g < 0.30
        if not force_exp and total >= 4:
            price_word = "Дешево"
        elif not force_exp and total >= 1:
            price_word = "Справедлива"
        else:
            g_bar = 0.14 if grade == "A" else 0.15
            c_bar = 14.0 if grade == "A" else 15.0
            price_word = "Дорого, але росте" if (eps_g >= g_bar or base_cagr >= c_bar) else "Дорого без росту"
            if price_word == "Дорого без росту":
                price_flags.append("Дорого без росту")

    return price_word, lenses, total, price_flags
