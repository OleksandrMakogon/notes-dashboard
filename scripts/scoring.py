import math
from constants import (
    AI_RISK_MAP,
    BASKET_RULES,
    CYCLE_SENSITIVE_BASKETS,
    MATRIX_TABLE,
    MOAT_MAP,
    PREDICTABILITY_MAP,
    VALID_SUBSECTORS,
)

def _grade_rank(g: str) -> int:
    return {"A": 5, "B": 4, "C": 3, "D": 2, "E": 1}[g]

def _verdict_rank(v: str) -> int:
    return {
        "STRONG BUY": 5, "BUY": 4, "BUY WAIT": 3,
        "СПЕКУЛЯЦІЯ": 2, "AVOID": 1, "БРАКУЄ ДАНИХ": 0, "НЕ МІЙ СЕКТОР": 0,
    }.get(v, 0)

def _calc_5y_cagr_decay(cur_mult: float, exit_mult: float, eps_g: float) -> tuple[dict, bool, float]:
    raw_y1 = max(eps_g, -0.20)
    capped_100 = raw_y1 > 1.0
    y1 = min(raw_y1, 1.0)

    rates = [y1]
    prev = min(y1, 0.25)
    for _ in range(4):
        nxt = min(0.25, max(0.05, prev * 0.85))
        rates.append(nxt)
        prev = nxt

    eps_mult = 1.0
    for r in rates:
        eps_mult *= (1.0 + r)

    price_ratio = eps_mult * (exit_mult / cur_mult)
    if price_ratio <= 0:
        return {"cagr_pct": -100.0, "years_to_2x": None, "exit_pe": round(exit_mult, 1)}, capped_100, raw_y1

    cagr = (price_ratio ** (1.0 / 5.0)) - 1.0
    years_2x = round(math.log(2) / math.log(1.0 + cagr), 1) if cagr > 0.01 else None
    return {"cagr_pct": round(cagr * 100, 1), "years_to_2x": years_2x, "exit_pe": round(exit_mult, 1)}, capped_100, raw_y1

def score_company(raw: dict, market_pe: float, profile: dict | None = None) -> dict:
    profile = profile or {}
    missing_fields = []
    critical_flags = []
    serious_flags = []
    known_risks = list(profile.get("known_risks") or [])
    penalty = 0.0

    # =========================================================================
    # ВОРОТА 1: ЯКІСТЬ БІЗНЕСУ (0-100) + РЕД ФЛАГИ + СТЕЛІ РІВНЯ
    # =========================================================================
    nis = raw.get("net_incomes_hist") or []
    prof_streak = 0
    for val in nis:
        if val > 0:
            prof_streak += 1
        else:
            break

    if not nis:
        prof_pts = 7.5
        missing_fields.append("роки прибутковості")
    elif prof_streak == 0:
        prof_pts = 0.0
    elif prof_streak >= 5:
        prof_pts = 15.0
    elif prof_streak >= 2:
        prof_pts = 9.8
    else:
        prof_pts = 5.2

    rev_g = raw.get("rev_growth")
    eps_g = raw.get("eps_growth")

    if rev_g is None:
        g_rev_pts = 2.0
        missing_fields.append("прогноз росту виручки")
    else:
        g_rev_pts = 0.0 if rev_g < 0 else (2.0 if rev_g < 0.10 else (4.8 if rev_g < 0.20 else 8.0))

    if eps_g is None:
        g_eps_pts = 1.8
        missing_fields.append("прогноз росту EPS")
    else:
        g_eps_pts = 0.0 if eps_g < 0 else (1.8 if eps_g < 0.10 else (4.2 if eps_g < 0.15 else (6.0 if eps_g < 0.25 else 7.0)))

    if eps_g is None:
        g_fcf_pts = 1.25
    else:
        g_fcf_pts = 0.0 if eps_g < 0 else (1.2 if eps_g < 0.10 else (3.0 if eps_g < 0.15 else 5.0))

    growth_pts = round(g_rev_pts + g_eps_pts + g_fcf_pts, 1)

    b_type = profile.get("business_type")
    has_b_type = b_type in PREDICTABILITY_MAP
    pred_pts = PREDICTABILITY_MAP[b_type] if has_b_type else 8.0
    if not has_b_type:
        missing_fields.append("тип бізнесу")

    moat_name = profile.get("moat")
    has_moat = moat_name in MOAT_MAP
    base_moat = MOAT_MAP[moat_name] if has_moat else 6.0
    if not has_moat:
        missing_fields.append("моат")

    ai_risk_label = profile.get("ai_risk", "невідомо")
    ai_adj = AI_RISK_MAP.get(ai_risk_label, 0.0)
    moat_pts = max(0.0, min(15.0, base_moat + ai_adj))
    if ai_adj < 0:
        known_risks.append("Ризик від ШІ: може забрати частину бізнесу (враховано в балі моату)")

    # Маржа двома визначеннями (менша з чистої та операційної після податку)
    net_m = raw.get("net_margin")
    op_m = raw.get("op_margin")
    eff_tax = raw.get("eff_tax_rate")
    stat_tax = 0.21 if raw.get("country") == "United States" else (eff_tax or 0.0)
    tax_used = max(eff_tax or 0.0, stat_tax)

    m_cand = []
    if net_m is not None:
        m_cand.append(net_m)
    if op_m is not None:
        m_cand.append(op_m * (1.0 - tax_used))

    if not m_cand:
        margin_pts = 5.0
        eff_margin = None
        missing_fields.append("маржа")
    else:
        eff_margin = min(m_cand)
        margin_pts = (
            0.0 if eff_margin < 0.10 else (2.0 if eff_margin < 0.15 else (
                4.0 if eff_margin < 0.20 else (6.0 if eff_margin < 0.30 else (8.0 if eff_margin < 0.45 else 10.0))
            ))
        )

    # Баланс (враховано в балі -> у відомі ризики без подвійного штрафу)
    debt = raw.get("total_debt")
    cash = raw.get("total_cash")
    ebitda = raw.get("ebitda")
    nd_ebitda = None
    net_debt = None

    if debt is None or cash is None:
        balance_pts = 5.0
        missing_fields.append("баланс")
    else:
        net_debt = debt - cash
        if net_debt <= 0:
            balance_pts = 10.0
        elif ebitda and ebitda > 0:
            nd_ebitda = net_debt / ebitda
            balance_pts = 7.0 if nd_ebitda <= 1.5 else (4.0 if nd_ebitda <= 3.0 else 1.0)
            if nd_ebitda > 1.5:
                known_risks.append(f"Чистий борг {round(nd_ebitda, 1)}x EBITDA (поріг 1.5x, враховано в балансі)")
        else:
            balance_pts = 1.0

    # Капітал і SBC
    fcf = raw.get("fcf")
    sbc = raw.get("sbc")
    if fcf is not None and fcf > 0 and sbc is not None:
        sbc_ratio = sbc / fcf
        sbc_pts = 8.6 if sbc_ratio <= 0.05 else (7.1 if sbc_ratio <= 0.15 else (4.3 if sbc_ratio <= 0.30 else 1.4))
        if sbc_ratio > 0.15:
            known_risks.append(f"Виплати акціями (SBC): {round(sbc_ratio * 100)}% від FCF (враховано в капіталі)")
    else:
        sbc_pts = 5.0
        missing_fields.append("SBC до FCF")

    roic = raw.get("roic")
    if roic is None:
        roic_pts = 8.6
        missing_fields.append("ROIC")
    else:
        roic_pts = 10.0 if roic >= 0.30 else (9.6 if roic >= 0.20 else (8.6 if roic >= 0.10 else 6.6))

    shares = raw.get("shares_hist") or []
    if len(shares) >= 2 and shares[1] > 0:
        share_chg = (shares[0] - shares[1]) / shares[1]
        shares_pts = 10.0 if share_chg <= 0 else (8.6 if share_chg <= 0.01 else 7.1)
        if share_chg > 0.01:
            known_risks.append(f"Розмиття акцій за рік: +{round(share_chg * 100, 1)}% (враховано в капіталі)")
    else:
        shares_pts = 8.6
        missing_fields.append("кількість акцій за рік")

    cap_pts = round((sbc_pts + roic_pts + shares_pts) / 3.0, 1)

    # Дисципліна + Ред флаги якості
    g_src = profile.get("growth_source", "органічний")
    ocf = raw.get("ocf")
    capex = raw.get("capex")
    ext_fin = raw.get("external_financing") or 0.0
    capex_covered = bool(ocf is not None and capex is not None and ocf >= capex)
    capex_in_debt = False
    ext_capex_cap_b = False

    disp_pts = 2.0 if g_src == "поглинання" else (4.0 if g_src == "змішаний" else 5.0)

    # Прапорець 1: Capex > OCF і від'ємний FCF (одна нерівність = один критичний прапорець)
    if fcf is not None and fcf < 0 and not capex_covered:
        critical_flags.append("Вільний грошовий потік від'ємний і capex перевищує OCF (-8)")
        penalty += 8.0

    # Прапорець 2: Знижений прогноз
    if profile.get("lowered_guidance"):
        critical_flags.append("Компанія знизила свій прогноз (-8)")
        penalty += 8.0

    # Прапорець 3: Концентрація клієнтів (один прапорець: серйозний або критичний)
    cc = profile.get("client_concentration") or {}
    top1 = cc.get("top1_pct")
    top2 = cc.get("top2_pct")
    if top1 is not None and top1 >= 40:
        critical_flags.append(f"Критична концентрація: один клієнт дає {top1}% виручки (-8)")
        penalty += 8.0
    elif (top1 is not None and top1 >= 25) or (top2 is not None and top2 >= 33):
        serious_flags.append("Висока концентрація виручки у 1–2 клієнтах (-4)")
        penalty += 4.0

    # Прапорець 4: Зовнішнє фінансування capex > 25% (серйозний без штрафу, але дає стелю B на борг)
    if capex and ocf and capex > 0.5 * ocf and ext_fin > 0.25 * capex:
        known_risks.append("Зовнішнє фінансування capex > 25% у capex-важкої компанії")
        if net_debt is not None and (net_debt > 0 or (nd_ebitda is not None and nd_ebitda > 1.5)):
            ext_capex_cap_b = True
            capex_in_debt = True

    raw_score = prof_pts + growth_pts + pred_pts + moat_pts + margin_pts + balance_pts + cap_pts + disp_pts
    quality_score = round(max(0.0, raw_score - penalty), 1)
    scale_grade = "A" if quality_score >= 80.0 else ("B" if quality_score >= 70.0 else ("C" if quality_score >= 55.0 else "D"))

    # Рівень E та стелі рівня
    ceilings = []
    revs = raw.get("revenues_hist") or []
    latest_rev = revs[0] if revs else 0.0
    unclassified = (not has_b_type) and (not has_moat)
    reviewed = bool(profile.get("reviewed", False))
    moat_by_ai = bool(profile.get("moat_by_ai", False))

    is_sbc_eating_cf = (
        (fcf is not None and fcf > 0 and sbc is not None and sbc >= fcf)
        or ((fcf is None or fcf <= 0) and sbc is not None and latest_rev > 0 and (sbc / latest_rev) > 0.20)
    )

    if prof_streak == 0 and nis:
        grade = "E"
        ceilings.append("Рівень E: компанія збиткова")
    elif is_sbc_eating_cf:
        grade = "E"
        ceilings.append("Рівень E: SBC з'їдає грошовий потік")
    elif profile.get("unclear_business"):
        grade = "E"
        ceilings.append("Рівень E: бізнес незрозумілий")
    else:
        grade = scale_grade

        def apply_cap(max_g: str, reason: str):
            nonlocal grade
            if _grade_rank(grade) > _grade_rank(max_g):
                grade = max_g
                ceilings.append(f"Стеля {max_g}: {reason}")

if unclassified:
            apply_cap("C", "немає класифікації (ні типу бізнесу, ні моату)")
        if not reviewed or moat_by_ai:
            apply_cap("B", "не переглянута вручну або моат від ШІ")
        if nis:
            if prof_streak < 2:
                apply_cap("C", "прибуткова менше 2 років")
            elif prof_streak < 5:
                apply_cap("B", "прибуткова менше 5 років")
        if moat_name not in ("монополія", "олігополія", "мережевий ефект"):
            apply_cap("B", "рівень A вимагає монополію, олігополію або мережевий ефект")
        if critical_flags:
            apply_cap("C", "наявний критичний прапорець якості")
        if nd_ebitda is not None:
            if nd_ebitda > 5.0 and ((fcf is not None and fcf <= 0) or capex_in_debt):
                apply_cap("D", "борг > 5x EBITDA при від'ємному FCF або capex у борг")
            elif nd_ebitda > 3.0 and capex_in_debt:
                apply_cap("C", "борг > 3x EBITDA з capex не зі своїх грошей")
        if ext_capex_cap_b:
            apply_cap("B", "зовнішнє фінансування capex лягає на баланс")
        if profile.get("lowered_guidance"):
            apply_cap("B", "знижений guidance")
        if rev_g is not None and eps_g is not None and (rev_g < 0.10 or eps_g < 0.14):
            apply_cap("B", "ріст нижче планки для A (виручка >= 10%, EPS >= 14%)")

    completeness_pct = round(max(0.0, (10 - len(set(missing_fields))) / 10.0 * 100))

    # =========================================================================
    # ВОРОТА 2: ЦІНА (БАЗИС + 5 ЛІНЗ + РЕЖИМ 2026) + АРИФМЕТИКА Х2
    # =========================================================================
    mcap = raw.get("market_cap") or 1
    f_pe = raw.get("forward_pe")
    t_pe = raw.get("trailing_pe")
    peg = raw.get("peg")
    basket = profile.get("basket", "споживчий бренд")

    mult = f_pe or t_pe
    basis = "NTM P/E" if f_pe else ("P/E" if t_pe else None)
    basis_note = ""

    if not mult or mult <= 0:
        if fcf and fcf > 0:
            mult = round(mcap / fcf, 2)
            basis = "P/FCF"
            basis_note = "Обрано P/FCF"
        elif ocf and ocf > 0 and not ((fcf is not None and fcf < 0) and not capex_covered):
            mult = round(mcap / ocf, 2)
            basis = "P/OCF"
            basis_note = "Обрано P/OCF"
        else:
            mult = None
            basis = None

    pe_avg = raw.get("pe_avg") or mult or 25.0
    cur_mult_safe = mult or 25.0
    eps_safe = eps_g if eps_g is not None else 0.10

    base_scen, capped_100, raw_y1 = _calc_5y_cagr_decay(cur_mult_safe, min(cur_mult_safe, pe_avg), eps_safe)
    bear_scen, _, _ = _calc_5y_cagr_decay(cur_mult_safe, min(cur_mult_safe * 0.75, pe_avg * 0.80), eps_safe * 0.70)
    bull_scen, _, _ = _calc_5y_cagr_decay(cur_mult_safe, max(cur_mult_safe, pe_avg), eps_safe * 1.15)
    base_cagr = base_scen["cagr_pct"]

    ttm_g = raw.get("ttm_eps_growth")
    is_cycle_peak = False
    cycle_warning = None
    if basket in CYCLE_SENSITIVE_BASKETS and ttm_g is not None:
        if ttm_g >= 9.0:
            cycle_warning = "Вихід зі збитку в прибуток за 12 міс."
            known_risks.append(cycle_warning)
        elif ttm_g > 1.0:
            is_cycle_peak = True
            cycle_warning = f"Можливий пік циклу: ріст EPS за 12 міс. +{round(ttm_g * 100)}%"
            known_risks.append(cycle_warning)

    price_flags = []
    lenses = {}
    lenses_total = 0
    adj_fcf_yield = (((fcf or 0.0) - (sbc or 0.0)) / mcap) * 100

    if not mult or not basis:
        price_word = "Немає мультиплікатора"
    else:
        if mult >= 60:
            price_flags.append("Ціна акції далека від розумної (мультиплікатор >= 60)")
        elif mult >= 30 and not (peg is not None and peg < 1.0):
            price_flags.append("Акція надто дорога (стеля мультиплікатора 30, PEG >= 1)")

        r_sp = mult / market_pe
        l1 = (1 if grade in ("A", "B") else 0) if r_sp <= 1.0 else (0 if r_sp <= 1.3 else (-1 if r_sp <= 2.0 else -2))

        pe_min = raw.get("pe_5y_min")
        pe_max = raw.get("pe_3y_max")
        hist_yrs = raw.get("pe_history_years") or 0.0
        if pe_min and pe_max and raw.get("pe_avg"):
            l2 = 2 if mult <= pe_min * 1.05 else (-2 if mult >= pe_max * 0.95 else (1 if mult < raw["pe_avg"] * 0.90 else -1))
            if hist_yrs < 3.0:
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
        if capex_covered and (roic or 0.0) >= 0.15 and l4 < -1:
            l4 = -1

        l5 = 0 if eps_g is None else (1 if eps_g >= 0.13 * 1.5 else (-1 if eps_g < 0.13 * 0.9 else 0))

        lenses = {
            "Проти S&P 500": l1,
            "Проти історії": l2,
            "PEG": l3,
            "FCF Yield після SBC": l4,
            "Ріст проти ринку": l5,
        }
        lenses_total = l1 + l2 + l3 + l4 + l5
        if mcap >= 200_000_000_000 and mult <= 20.0 and grade in ("A", "B"):
            lenses_total += 1

        if eps_g is None:
            price_word = "Ріст невідомий, ціну не оцінюємо"
        elif mult <= 15.0 and quality_score < 60.0 and eps_g < 0.10:
            price_word = "Пастка дешевизни"
        else:
            force_exp = mult >= 30.0 and eps_g < 0.30
            if not force_exp and lenses_total >= 4:
                price_word = "Дешево"
            elif not force_exp and lenses_total >= 1:
                price_word = "Справедлива"
            else:
                g_bar = 0.14 if grade == "A" else 0.15
                c_bar = 14.0 if grade == "A" else 15.0
                price_word = "Дорого, але росте" if (eps_g >= g_bar or base_cagr >= c_bar) else "Дорого без росту"
                if price_word == "Дорого без росту":
                    price_flags.append("Дорого без росту")

    # =========================================================================
    # МАТРИЦЯ ТА ПІСЛЯ МАТРИЦІ (ВЕРДИКТ + ЧАСТКА ПОРТФЕЛЯ)
    # =========================================================================
    broken_thesis = bool(profile.get("lowered_guidance") or profile.get("broken_thesis"))
    buy_cagr_bar = 14.0 if grade == "A" else 15.0

    if not mult or not basis or eps_g is None:
        num_verdict = "БРАКУЄ ДАНИХ"
    elif grade == "E":
        num_verdict = "AVOID"
    elif broken_thesis:
        num_verdict = "BUY WAIT" if grade in ("A", "B", "C") else "AVOID"
    elif grade == "A" and peg is not None and 0 < peg < 0.5:
        num_verdict = "BUY"
    else:
        num_verdict = MATRIX_TABLE.get((grade, price_word), "AVOID")

    if num_verdict == "BUY" and grade in ("A", "B") and price_word == "Дешево":
        if (
            rev_g is not None and rev_g >= 0.10
            and eps_g is not None and eps_g >= 0.14
            and reviewed and not moat_by_ai
            and completeness_pct >= 60
            and not critical_flags
            and base_cagr >= buy_cagr_bar
            and bear_scen["cagr_pct"] >= 0.0
        ):
            num_verdict = "STRONG BUY"

    if num_verdict in ("STRONG BUY", "BUY"):
        if critical_flags:
            num_verdict = "BUY WAIT" if grade in ("A", "B", "C") else "AVOID"
        elif base_cagr < 10.0:
            num_verdict = "BUY WAIT"
        elif num_verdict == "STRONG BUY" and base_cagr < buy_cagr_bar:
            num_verdict = "BUY"

    if (not reviewed or moat_by_ai) and _verdict_rank(num_verdict) > _verdict_rank("BUY"):
        num_verdict = "BUY"
    if unclassified and _verdict_rank(num_verdict) > _verdict_rank("BUY WAIT"):
        num_verdict = "BUY WAIT"

    # Ворота 0 фінальний вердикт
    rule = BASKET_RULES.get(basket, "pass")
    final_verdict = num_verdict
    gate0_note = None

    if profile.get("unclear_business"):
        final_verdict = "AVOID"
    elif rule == "stop" and not profile.get("manual_exception"):
        auto_exc = (eff_margin is not None and eff_margin >= 0.25 and moat_pts >= 12.0)
        if not auto_exc:
            final_verdict = "НЕ МІЙ СЕКТОР"
            gate0_note = f"За цифрами: {num_verdict}"
    elif rule == "speculation":
        if num_verdict == "AVOID":
            final_verdict = "AVOID"
        elif num_verdict != "БРАКУЄ ДАНИХ":
            final_verdict = "СПЕКУЛЯЦІЯ"

    # Позиція за рівнем
    if final_verdict in ("AVOID", "НЕ МІЙ СЕКТОР") or grade == "E":
        pos_advice = "0%"
    elif unclassified or final_verdict == "СПЕКУЛЯЦІЯ" or grade == "D":
        pos_advice = "0% – 1% (трекінгова)"
    elif grade == "C":
        pos_advice = "1% – 5%"
    elif grade == "A" and final_verdict == "STRONG BUY":
        pos_advice = "5% – 15% (до 15% при STRONG BUY)"
    else:
        pos_advice = "5% – 10%"

    target_buy_price = None
    if final_verdict == "BUY WAIT" or (final_verdict == "НЕ МІЙ СЕКТОР" and num_verdict == "BUY WAIT"):
        proj_5y = raw["price"] * ((1.0 + base_cagr / 100.0) ** 5)
        target_buy_price = round(proj_5y / ((1.0 + buy_cagr_bar / 100.0) ** 5), 2)

    valid_subsectors = [s for s in (profile.get("subsectors") or []) if s in VALID_SUBSECTORS]

    return {
        "ticker": raw["ticker"],
        "name": raw["name"],
        "sector": raw["sector"],
        "basket": basket,
        "indexes": profile.get("indexes") or [],
        "subsectors": valid_subsectors,
        "price": raw["price"],
        "target_buy_price": target_buy_price,
        "change_1w_pct": raw["change_1w_pct"],
        "change_1m_pct": raw["change_1m_pct"],
        "verdict": final_verdict,
        "numbers_verdict": num_verdict,
        "gate0_note": gate0_note,
        "position_advice": pos_advice,
        "completeness_pct": completeness_pct,
        "quality": {
            "score": quality_score,
            "scale_grade": scale_grade,
            "grade": grade,
            "ceilings": ceilings,
            "missing_fields": sorted(set(missing_fields)),
            "breakdown": {
                "Прибутковість (15)": prof_pts,
                "Ріст (20)": growth_pts,
                "Прогнозованість (15)": pred_pts,
                "Моат (15)": moat_pts,
                "Маржа (10)": margin_pts,
                "Баланс (10)": balance_pts,
                "Капітал/SBC (10)": cap_pts,
                "Дисципліна (5)": disp_pts,
            },
            "red_flags": critical_flags + serious_flags,
            "known_risks": known_risks,
        },
        "valuation": {
            "basis": basis,
            "basis_note": basis_note,
            "multiplier": mult,
            "price_word": price_word,
            "lenses_total": lenses_total,
            "peg": peg,
            "adj_fcf_yield_pct": round(adj_fcf_yield, 2),
            "lenses": lenses,
            "price_flags": price_flags,
            "cycle_warning": cycle_warning,
        },
        "scenarios": {
            "bear": bear_scen,
            "base": base_scen,
            "bull": bull_scen,
            "y1_capped_100": capped_100,
            "raw_y1_pct": round(raw_y1 * 100, 1),
        },
        "headlines": raw.get("headlines") or [],
    }
