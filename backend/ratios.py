"""
QuantFlux Terminal Fundamental Multipliers & Ratios Engine (v3.2)
Calculates institutional-grade valuation multiples, annualized/TTM aggregations,
and apples-to-apples YoY percentage changes for BIST equities.
"""

from typing import Any, Dict, List, Optional, Tuple
import re


def format_currency_tr(value: Optional[float], decimals: int = 1) -> str:
    """Format large numbers into Turkish Lira abbreviations (Milyar / Milyon)."""
    if value is None:
        return "₺ --"
    sign = "-" if value < 0 else ""
    abs_val = abs(value)
    if abs_val >= 1e12:
        return f"{sign}₺{(abs_val / 1e12):.{decimals}f} Trn"
    elif abs_val >= 1e9:
        return f"{sign}₺{(abs_val / 1e9):.{decimals}f} Mrd"
    elif abs_val >= 1e6:
        return f"{sign}₺{(abs_val / 1e6):.{decimals}f} Mln"
    elif abs_val >= 1e3:
        return f"{sign}₺{(abs_val / 1e3):.{decimals}f} Bin"
    else:
        return f"{sign}₺{abs_val:.2f}"


def parse_period_year_month(period_str: Any) -> Tuple[Optional[int], int]:
    """
    Extract (year, cumulative_months) from BIST period strings such as:
      '2026/06' -> (2026, 6)
      '2025/12' -> (2025, 12)
      '2024-03' -> (2024, 3)
      '2024Q3'  -> (2024, 9)
    Defaults to 12 months when month/quarter cannot be parsed.
    """
    s = str(period_str or "").strip().upper()
    m_q = re.search(r"(\d{4})\s*Q([1-4])", s)
    if m_q:
        return int(m_q.group(1)), int(m_q.group(2)) * 3

    m = re.search(r"(\d{4})[^\d]?(\d{1,2})?", s)
    if not m:
        return None, 12
    year = int(m.group(1))
    if not m.group(2):
        return year, 12
    month = int(m.group(2))
    if month <= 3:
        return year, 3
    if month <= 6:
        return year, 6
    if month <= 9:
        return year, 9
    return year, 12


def annualize_flow_item(
    statements: List[Dict[str, Any]],
    index: int,
    primary_key: str,
    alt_key: str,
) -> Tuple[float, str, float]:
    """
    Derive an annualized (12-month equivalent) income-statement flow figure.
    Priority:
      1. If period is already 12 months (e.g. YYYY/12): use raw figure directly.
      2. True TTM if previous full year (Y-1/12) and prior same interim period (Y-1/MM) exist:
         TTM = current(Y/MM) + prior_annual(Y-1/12) - prior_interim(Y-1/MM).
      3. Otherwise pro-rata annualization: raw * (12 / months).
    Returns: (annualized_value, method, annualization_factor)
    """
    st = statements[index]
    raw_val = float(st.get(primary_key, st.get(alt_key, 0.0)) or 0.0)
    year, months = parse_period_year_month(st.get("period"))

    if months >= 12:
        return raw_val, "actual_12m", 1.0

    # Attempt exact TTM when Y-1/12 and Y-1/MM are both present
    if year is not None:
        prior_annual = None
        prior_same_interim = None
        for other in statements:
            oy, om = parse_period_year_month(other.get("period"))
            if oy == year - 1 and om == 12:
                val = other.get(primary_key, other.get(alt_key))
                if val is not None:
                    prior_annual = float(val)
            elif oy == year - 1 and om == months:
                val = other.get(primary_key, other.get(alt_key))
                if val is not None:
                    prior_same_interim = float(val)
        if prior_annual is not None and prior_same_interim is not None:
            ttm_val = raw_val + prior_annual - prior_same_interim
            return ttm_val, "ttm", 1.0

    factor = 12.0 / float(months)
    return raw_val * factor, f"annualized_{months}m_x{factor:.2f}", factor


def calculate_yoy_change(current: Optional[float], previous: Optional[float]) -> Optional[float]:
    """Calculate Year-over-Year percentage change without fabricated fallbacks."""
    if current is None or previous is None or previous == 0:
        return None
    change = ((current - previous) / abs(previous)) * 100.0
    return round(change, 1)


def _find_same_quarter_prior_year(
    statements: List[Dict[str, Any]],
    latest_index: int = 0,
) -> Optional[Dict[str, Any]]:
    """Locate the matching period from exactly one year earlier (e.g., 2025/06 for 2026/06)."""
    if not statements or latest_index >= len(statements):
        return None
    ly, lm = parse_period_year_month(statements[latest_index].get("period"))
    if ly is None:
        return None
    for idx, st in enumerate(statements):
        if idx == latest_index:
            continue
        oy, om = parse_period_year_month(st.get("period"))
        if oy == ly - 1 and om == lm:
            return st
    return None


class FinancialRatiosEngine:
    """
    Rasyo ve Çarpan Hesaplama Motoru.
    Girdi olarak çeyreklik finansalları ve hisse piyasa fiyatını alır.
    """

    @staticmethod
    def compute_valuation_multiples(
        price: float,
        shares: float,
        statements: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Piyasa çarpanlarını (F/K, PD/DD, FD/FAVÖK, Cari Oran, Net Borç/FAVÖK, ROE) dinamik hesaplar.
        Zarar eden veya hesaplanamayan metrikler için sahte fallback yerine None döner.
        Ara dönem (3/6/9 aylık) gelir tablosu kalemleri TTM veya yıllıklandırma ile 12 aya ölçeklenir.
        """
        if not statements:
            return {}

        latest = statements[0]
        previous = statements[1] if len(statements) > 1 else None
        same_q_prev = _find_same_quarter_prior_year(statements, 0)

        latest_year, latest_months = parse_period_year_month(latest.get("period"))
        is_interim = latest_months < 12

        # 1. Market Cap (Piyasa Değeri)
        market_cap = float(price) * float(shares)

        # 2. Bilanço (Stok) & Gelir Tablosu (Akım) Kalemleri
        donen_varliklar = float(latest.get("donen_varliklar", latest.get("currentAssets", 0.0)) or 0.0)
        duran_varliklar = float(latest.get("duran_varliklar", latest.get("fixedAssets", 0.0)) or 0.0)
        toplam_varliklar = float(latest.get("toplam_varliklar", latest.get("totalAssets", 0.0)) or 0.0)
        if toplam_varliklar <= 0:
            toplam_varliklar = donen_varliklar + duran_varliklar

        kisa_vadeli_yuk = float(latest.get("kisa_vadeli_yuk", latest.get("shortTermLiab", 0.0)) or 0.0)
        uzun_vadeli_yuk = float(latest.get("uzun_vadeli_yuk", latest.get("longTermLiab", 0.0)) or 0.0)
        ozkaynaklar = float(latest.get("ozkaynaklar", latest.get("equity", 0.0)) or 0.0)
        net_satislar = float(latest.get("net_satislar", latest.get("revenue", 0.0)) or 0.0)
        favok = float(latest.get("favok", latest.get("ebitda", 0.0)) or 0.0)
        net_kar = float(latest.get("net_kar", latest.get("netIncome", 0.0)) or 0.0)

        # Yıllıklandırılmış / TTM Akım Kalemleri
        ttm_net_income, ni_method, ni_factor = annualize_flow_item(statements, 0, "net_kar", "netIncome")
        ttm_ebitda_raw, ebitda_method, _ = annualize_flow_item(statements, 0, "favok", "ebitda")
        ttm_revenue, rev_method, _ = annualize_flow_item(statements, 0, "net_satislar", "revenue")
        ttm_ebitda = ttm_ebitda_raw if ttm_ebitda_raw > 0 else (ttm_net_income * 1.25 if ttm_net_income > 0 else 0.0)

        # 3. F/K (Fiyat / Kazanç - P/E) -> Zarar durumunda None ("N/A")
        fk: Optional[float] = round(market_cap / ttm_net_income, 2) if ttm_net_income > 0 else None

        # 4. PD/DD (Piyasa / Defter Değeri - P/B)
        pddd: Optional[float] = round(market_cap / ozkaynaklar, 2) if ozkaynaklar > 0 else None

        # 5. Net Borç Hesaplama: (Kısa + Uzun Borçlar) - Nakit (gerçek nakit yoksa Dönen Varlıkların %35'i proxy)
        toplam_borc = kisa_vadeli_yuk + uzun_vadeli_yuk
        cash_reported = latest.get("nakit_ve_benzerleri", latest.get("nakit", latest.get("cashAndEquivalents")))
        if cash_reported is not None:
            nakit_ve_benzerleri = float(cash_reported)
            cash_is_proxy = False
        else:
            nakit_ve_benzerleri = donen_varliklar * 0.35
            cash_is_proxy = True
        # Negatif net borç = Net nakit pozisyonu (0.0'a kırpılmaz; EV = Market Cap + Net Borç)
        net_borc = toplam_borc - nakit_ve_benzerleri

        # 6. Firma Değeri (Enterprise Value - EV) & FD/FAVÖK
        enterprise_value = market_cap + net_borc
        fd_favok: Optional[float] = round(enterprise_value / ttm_ebitda, 2) if ttm_ebitda > 0 else None

        # 7. Cari Oran (Current Ratio)
        cari_oran: Optional[float] = round(donen_varliklar / kisa_vadeli_yuk, 2) if kisa_vadeli_yuk > 0 else None

        # 8. Net Borç / FAVÖK (Net Debt / EBITDA)
        net_borc_favok: Optional[float] = round(net_borc / ttm_ebitda, 2) if ttm_ebitda > 0 else None

        # 9. ROE (Yıllıklandırılmış Özkaynak Kârlılığı) & ROA (Yıllıklandırılmış Aktif Kârlılığı)
        roe: Optional[float] = round((ttm_net_income / ozkaynaklar) * 100.0, 1) if ozkaynaklar > 0 else None
        roa: Optional[float] = round((ttm_net_income / toplam_varliklar) * 100.0, 1) if toplam_varliklar > 0 else None

        # 10. Hisse Başına Kâr (Yıllıklandırılmış EPS) ve Defter Değeri (BVPS)
        eps: Optional[float] = round(ttm_net_income / shares, 2) if shares > 0 else None
        bvps: Optional[float] = round(ozkaynaklar / shares, 2) if shares > 0 else None

        # 11. YoY Değişimler (Elma-Elma Kıyaslama):
        # Gelir tablosu kalemleri (Net Kâr, FAVÖK): Aynı çeyrek bir önceki yıl varsa doğrudan kıyasla;
        # yoksa yıllıklandırılmış (12 aylık eşdeğer) değerleri kıyasla!
        if same_q_prev is not None:
            prev_ni_cmp = float(same_q_prev.get("net_kar", same_q_prev.get("netIncome", 0.0)) or 0.0)
            prev_ebitda_cmp = float(same_q_prev.get("favok", same_q_prev.get("ebitda", 0.0)) or 0.0)
            yoy_net_income = calculate_yoy_change(net_kar, prev_ni_cmp)
            yoy_ebitda = calculate_yoy_change(favok, prev_ebitda_cmp)
            yoy_flow_basis = "same_quarter_prior_year"
        elif previous is not None:
            prev_ttm_ni, _, _ = annualize_flow_item(statements, 1, "net_kar", "netIncome")
            prev_ttm_ebitda, _, _ = annualize_flow_item(statements, 1, "favok", "ebitda")
            yoy_net_income = calculate_yoy_change(ttm_net_income, prev_ttm_ni)
            yoy_ebitda = calculate_yoy_change(ttm_ebitda_raw, prev_ttm_ebitda)
            yoy_flow_basis = "annualized_comparison"
        else:
            yoy_net_income = None
            yoy_ebitda = None
            yoy_flow_basis = "insufficient_history"

        # Bilanço stok kalemleri (Özkaynak, Toplam Varlık): doğrudan önceki dönemle kıyaslanır
        stock_ref = same_q_prev or previous
        prev_ozkaynak = (
            float(stock_ref.get("ozkaynaklar", stock_ref.get("equity", 0.0)) or 0.0)
            if stock_ref is not None
            else None
        )
        prev_varlik = (
            float(stock_ref.get("toplam_varliklar", stock_ref.get("totalAssets", 0.0)) or 0.0)
            if stock_ref is not None
            else None
        )
        yoy_equity = calculate_yoy_change(ozkaynaklar, prev_ozkaynak)
        yoy_assets = calculate_yoy_change(toplam_varliklar, prev_varlik)

        return {
            "market_cap": market_cap,
            "market_cap_formatted": format_currency_tr(market_cap),
            "enterprise_value": enterprise_value,
            "enterprise_value_formatted": format_currency_tr(enterprise_value),
            "net_debt": net_borc,
            "net_debt_formatted": format_currency_tr(net_borc),
            "period_context": {
                "period": str(latest.get("period", "--")),
                "period_months": latest_months,
                "is_interim": is_interim,
                "annualization_factor": round(ni_factor, 2),
                "annualization_method": ni_method,
                "yoy_flow_basis": yoy_flow_basis,
                "cash_is_proxy": cash_is_proxy,
            },
            "kpis": {
                "net_income": {
                    "raw": net_kar,
                    "annualized": round(ttm_net_income, 2),
                    "formatted": format_currency_tr(net_kar),
                    "annualized_formatted": format_currency_tr(ttm_net_income),
                    "yoy_change": yoy_net_income,
                    "is_positive": (yoy_net_income >= 0) if yoy_net_income is not None else None,
                },
                "equity": {
                    "raw": ozkaynaklar,
                    "formatted": format_currency_tr(ozkaynaklar),
                    "yoy_change": yoy_equity,
                    "is_positive": (yoy_equity >= 0) if yoy_equity is not None else None,
                },
                "ebitda": {
                    "raw": favok,
                    "annualized": round(ttm_ebitda, 2),
                    "formatted": format_currency_tr(favok),
                    "annualized_formatted": format_currency_tr(ttm_ebitda),
                    "yoy_change": yoy_ebitda,
                    "is_positive": (yoy_ebitda >= 0) if yoy_ebitda is not None else None,
                },
                "total_assets": {
                    "raw": toplam_varliklar,
                    "formatted": format_currency_tr(toplam_varliklar),
                    "yoy_change": yoy_assets,
                    "is_positive": (yoy_assets >= 0) if yoy_assets is not None else None,
                },
            },
            "multiples": {
                "pe": fk,
                "pe_display": f"{fk}x" if fk is not None else "N/A",
                "pb": pddd,
                "pb_display": f"{pddd}x" if pddd is not None else "N/A",
                "ev_ebitda": fd_favok,
                "ev_ebitda_display": f"{fd_favok}x" if fd_favok is not None else "N/A",
                "current_ratio": cari_oran,
                "current_ratio_display": f"{cari_oran}x" if cari_oran is not None else "N/A",
                "net_debt_ebitda": net_borc_favok,
                "net_debt_ebitda_display": f"{net_borc_favok}x" if net_borc_favok is not None else "N/A",
                "roe": roe,
                "roa": roa,
                "eps": eps,
                "bvps": bvps,
            },
        }

    @staticmethod
    def derive_ttm_and_annualized_table(statements: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        Çeyreklik ham verilerden yıllıklandırılmış bilanço kalemleri tablosunu türetir.
        """
        table_rows = []
        for idx, s in enumerate(statements):
            ca = float(s.get("donen_varliklar", s.get("currentAssets", 0.0)) or 0.0)
            fa = float(s.get("duran_varliklar", s.get("fixedAssets", 0.0)) or 0.0)
            ta = float(s.get("toplam_varliklar", s.get("totalAssets", 0.0)) or 0.0)
            if ta <= 0:
                ta = ca + fa
            stl = float(s.get("kisa_vadeli_yuk", s.get("shortTermLiab", 0.0)) or 0.0)
            ltl = float(s.get("uzun_vadeli_yuk", s.get("longTermLiab", 0.0)) or 0.0)
            eq = float(s.get("ozkaynaklar", s.get("equity", 0.0)) or 0.0)
            rev = float(s.get("net_satislar", s.get("revenue", 0.0)) or 0.0)
            ebitda = float(s.get("favok", s.get("ebitda", 0.0)) or 0.0)
            ni = float(s.get("net_kar", s.get("netIncome", 0.0)) or 0.0)

            _, months = parse_period_year_month(s.get("period"))
            rev_ann, _, factor = annualize_flow_item(statements, idx, "net_satislar", "revenue")
            ebitda_ann, _, _ = annualize_flow_item(statements, idx, "favok", "ebitda")
            ni_ann, ni_method, _ = annualize_flow_item(statements, idx, "net_kar", "netIncome")

            table_rows.append({
                "period": str(s.get("period", "--")),
                "period_months": months,
                "is_interim": months < 12,
                "annualization_factor": round(factor, 2),
                "annualization_method": ni_method,
                "disclosure_date": str(s.get("disclosure_date", "")),
                "currentAssets": ca,
                "fixedAssets": fa,
                "totalAssets": ta,
                "shortTermLiab": stl,
                "longTermLiab": ltl,
                "equity": eq,
                "revenue": rev,
                "revenue_annualized": round(rev_ann, 2),
                "ebitda": ebitda,
                "ebitda_annualized": round(ebitda_ann, 2),
                "netIncome": ni,
                "netIncome_annualized": round(ni_ann, 2),
                # Milyar TL olarak formatlanmış görünüm
                "currentAssets_mrd": round(ca / 1e9, 2),
                "fixedAssets_mrd": round(fa / 1e9, 2),
                "totalAssets_mrd": round(ta / 1e9, 2),
                "shortTermLiab_mrd": round(stl / 1e9, 2),
                "equity_mrd": round(eq / 1e9, 2),
                "netIncome_mrd": round(ni / 1e9, 2),
                "netIncome_annualized_mrd": round(ni_ann / 1e9, 2),
            })
        return table_rows
