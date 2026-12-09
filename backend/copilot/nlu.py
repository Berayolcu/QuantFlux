"""
QuantFlux AI Copilot — Layer 1: Modular Turkish NLU & Parameter Extractor.

Provides deterministic, fast, zero-hallucination intent classification and
structured parameter extraction for Turkish financial queries, macro shock
simulations, BIST-100/BIST-30 screening, multi-company comparisons, UI
navigation commands, and multi-turn follow-ups.
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from backend.bist100_universe import BIST_100_UNIVERSE, get_bist100_map
from backend.pipeline import normalize_ticker

CANONICAL_INTENTS: Tuple[str, ...] = (
    "greeting",
    "custom_stress",
    "screener",
    "compare",
    "risk_var",
    "scoring",
    "event_study",
    "forecast",
    "ui_command",
    "follow_up",
    "company_overview",
)

# Turkish diacritic & circumflex folding table
_TR_TRANS = str.maketrans("çğıöşüâîû", "cgiosuaiu")


def _fold_tr(text: str) -> str:
    """Turkish-aware lowercase and diacritic folding for robust pattern matching."""
    s = (text or "").replace("İ", "i").replace("I", "ı").lower().replace("\u0307", "")
    return s.translate(_TR_TRANS)


# ---------------------------------------------------------------------------
# Canonical Sector Keyword Map (verified against BIST_100_UNIVERSE)
# ---------------------------------------------------------------------------

_UNIVERSE_SECTORS: Set[str] = {str(item["sector"]) for item in BIST_100_UNIVERSE if item.get("sector")}

# Ordered tuples: (folded_keyword_pattern, canonical_BIST_100_UNIVERSE_sector_name)
# Multi-word / more specific entries precede shorter single-word ones.
SECTOR_KEYWORD_MAP: Tuple[Tuple[str, str], ...] = (
    ("otomotiv yan sanayi", "Otomotiv Yan Sanayi"),
    ("yan sanayi", "Otomotiv Yan Sanayi"),
    ("dayanikli tuketim", "Dayanıklı Tüketim"),
    ("beyaz esya", "Dayanıklı Tüketim"),
    ("araci kurum", "Aracı Kurum / Finans"),
    ("demir celik", "Demir Çelik"),
    ("demir-celik", "Demir Çelik"),
    ("savunma sanayi", "Savunma / Teknoloji"),
    ("savunma sanayii", "Savunma / Teknoloji"),
    ("savunma", "Savunma / Teknoloji"),
    ("bankacilik", "Bankacılık"),
    ("bankalar", "Bankacılık"),
    ("banka", "Bankacılık"),
    ("havacilik", "Havacılık"),
    ("havayollari", "Havacılık"),
    ("havayolu", "Havacılık"),
    ("havalimani", "Havacılık"),
    ("telekomunikasyon", "Telekomünikasyon"),
    ("telekom", "Telekomünikasyon"),
    ("iletisim", "Telekomünikasyon"),
    ("otomotiv", "Otomotiv"),
    ("perakende", "Perakende"),
    ("market", "Perakende"),
    ("holdingler", "Holding"),
    ("holding", "Holding"),
    ("teknoloji", "Teknoloji"),
    ("yazilim", "Teknoloji"),
    ("bilisim", "Teknoloji"),
    ("enerji", "Enerji"),
    ("elektrik", "Enerji"),
    ("yenilenebilir", "Enerji"),
    ("cimento", "Çimento"),
    ("gayrimenkul", "GYO"),
    ("gyo", "GYO"),
    ("sigortacilik", "Sigorta"),
    ("sigorta", "Sigorta"),
    ("emeklilik", "Sigorta"),
    ("madencilik", "Madencilik"),
    ("maden", "Madencilik"),
    ("petrokimya", "Petrol / Kimya"),
    ("rafineri", "Petrol / Kimya"),
    ("petrol", "Petrol / Kimya"),
    ("kimya", "Kimya"),
    ("gubre", "Kimya / Tarım"),
    ("polyester", "Kimya / Polyester"),
    ("ilac", "Sağlık / İlaç"),
    ("saglik", "Sağlık"),
    ("hastane", "Sağlık"),
    ("ecza", "Sağlık"),
    ("icecek", "İçecek"),
    ("gida", "Gıda"),
    ("insaat", "İnşaat / Enerji"),
    ("taahhut", "İnşaat / Enerji"),
    ("tekstil", "Perakende / Tekstil"),
    ("giyim", "Perakende / Tekstil"),
    ("cam", "Cam / Sanayi"),
    ("celik", "Demir Çelik"),
    ("metal", "Metal / Sanayi"),
)

# Energy / commodity words that may represent macro cost shocks rather than sectors
_SHOCK_OVERLAPPING_SECTOR_KEYS: Set[str] = {"petrol", "enerji", "elektrik"}

# ---------------------------------------------------------------------------
# UI View & Signal Report Patterns
# ---------------------------------------------------------------------------

VIEW_KEYWORD_MAP: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    ("view-eventstudy", ("event study", "event-study", "eventstudy", "olay calisma", "olay analiz", "olay")),
    ("view-stress", ("stres", "what-if", "what if", "senaryo")),
    ("view-multifactor", ("regresyon", "faktor", "multifactor", "multi-factor")),
    ("view-timeseries", ("zaman serisi", "tahmin", "forecast", "projeksiyon", "arima", "holt")),
    ("view-risk", ("risk", "cvar", "volatilite", "korelasyon", "drawdown")),
    ("view-fundamental", ("temel", "bilanco", "fundamental", "carpan", "rasyo", "piotroski", "altman")),
    ("view-overview", ("genel bakis", "overview", "ana ekran", "ana sayfa", "ozet")),
)

_SIGNAL_REPORT_RE = re.compile(
    r"(?<![a-z0-9])(?:sinyal\s+rapor\w*|pdf\s+rapor\w*|raporu\s+pdf|sinyal\s+pdf)(?![a-z0-9])"
)

_UI_SURFACE_RE = re.compile(
    r"(?<![a-z0-9])(?:ekran\w*|sekme\w*|sayfa\w*|grafik\w*|grafig\w*|panel\w*|tab\w*|gorunum\w*|modul\w*)(?![a-z0-9])"
)

_UI_NAV_VERB_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"ac|acar\s+misin|acabilir\s+misin|acalim|acin|"
    r"gec|gecer\s+misin|gecebilir\s+misin|gecelim|gecin|"
    r"git|gider\s+misin|gidelim|"
    r"don|donelim|doner\s+misin|"
    r"degistir|yonlendir"
    r")(?![a-z0-9])"
)

_UI_SHOW_OR_BUILD_VERB_RE = re.compile(
    r"(?<![a-z0-9])(?:goster\w*|cikar\w*|olustur\w*|indir\w*|hazirla\w*|uret\w*|getir\w*|ver\w*)(?![a-z0-9])"
)

# ---------------------------------------------------------------------------
# Greeting, Screener, Compare, Analytical & Follow-Up Patterns
# ---------------------------------------------------------------------------

_GREETING_PHRASES: Tuple[str, ...] = (
    "selam", "selamlar", "slm", "selamun aleykum", "selaminaleykum",
    "merhaba", "merhabalar", "mrb",
    "gunaydin", "iyi gunler", "iyi aksamlar", "iyi geceler", "tunaydin",
    "hey", "hi", "hello", "nasilsin", "nasilsiniz", "naber", "ne haber",
    "kimsin", "sen kimsin", "ne yapabilirsin", "neler yapabilirsin",
    "nasil yardimci olabilirsin", "yardim", "tesekkurler", "tesekkur ederim",
    "sag ol", "sagol", "eyvallah",
)

_NON_GREETING_KEYWORDS: Tuple[str, ...] = (
    "stres", "risk", "piotroski", "altman", "carpan", "f/k", "fk", "pd/dd",
    "roe", "roa", "favok", "kar", "bilanco", "event", "car", "sue", "tahmin",
    "lstm", "arima", "holt", "cvar", "kur", "sok", "karsilastir", "kiyasla",
    "ozet", "analiz", "fiyat", "borc", "likidite", "marj", "degerleme",
    "hedef", "volatilite", "dupont", "iflas", "temerrut", "skor", "surpriz",
    "hakkinda", "bilgi", "nasil gidiyor", "bist", "hisse", "sirket", "sektor",
    "ekran", "sekme", "rapor", "faiz", "dolar", "enflasyon", "talep", "enerji",
    "petrol", "listele", "tara", "yukselen", "dusen", "ucuz", "pahali",
)

_BIST30_RE = re.compile(r"(?<![a-z0-9])(?:bist[\s\-]*30|xu\s*0?30)(?![a-z0-9])")
_BIST100_RE = re.compile(r"(?<![a-z0-9])(?:bist[\s\-]*100|xu\s*100)(?![a-z0-9])")

_SORT_PATTERNS: Tuple[Tuple[str, Tuple[str, ...]], ...] = (
    (
        "daily_change_desc",
        (
            "en cok yukselen", "en fazla yukselen", "en cok artan", "en fazla artan",
            "en cok kazandiran", "en cok primlenen", "en iyi performans",
            "gunun yukselenleri", "en yuksek getiri", "yukselenler",
        ),
    ),
    (
        "daily_change_asc",
        (
            "en cok dusen", "en fazla dusen", "en cok kaybettiren", "en cok gerileyen",
            "en cok azalan", "en kotu performans", "gunun dusenleri", "dusenler",
        ),
    ),
    (
        "price_desc",
        (
            "en pahali", "en yuksek fiyat", "fiyati en yuksek", "en yuksek hisse",
        ),
    ),
    (
        "price_asc",
        (
            "en ucuz", "en dusuk fiyat", "fiyati en dusuk", "en uygun fiyat",
        ),
    ),
)

_SCREENER_CUE_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"listele\w*|tara\b|tarama\w*|taray\w*|tarat\w*|filtrele\w*|sirala\w*|"
    r"hisseleri\w*|sirketleri\w*|sektor\w*|"
    r"hangi\s+hisse\w*|hangi\s+sirket\w*|"
    r"en\s+(?:cok|fazla|iyi|kotu|ucuz|pahali|yuksek|dusuk)"
    r")(?![a-z0-9])"
)

_COMPARE_CUE_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"karsilastir\w*|kiyasla\w*|kiyas\b|vs\.?|versus|hangisi\s+daha|fark\w*"
    r")(?![a-z0-9])"
)

_SCORING_CUE_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"piotroski|f[\s\-]*scor\w*|f[\s\-]*skor\w*|"
    r"altman|z[\s\-'\"]*scor\w*|z[\s\-'\"]*skor\w*|z''|"
    r"bilanco\s+saglig\w*|bilanco\s+kalite\w*|finansal\s+saglik\w*|"
    r"iflas\w*|temerrut\w*|batma\s+risk\w*|guvenli\s+bolge|gri\s+bolge"
    r")(?![a-z0-9])"
)

_EVENT_STUDY_CUE_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"event[\s\-]*study|olay\s+calisma\w*|olay\s+analiz\w*|"
    r"bilanco\s+tepki\w*|bilanco\s+reaksiyon\w*|"
    r"kazanc\s+surpriz\w*|kar\s+surpriz\w*|surpriz\w*|"
    r"abnormal\s+return\w*|anormal\s+getiri\w*|kumulatif\s+anormal|"
    r"car|sue|capm|beta|betasi|t[\s\-]*stat|p[\s\-]*value|p[\s\-]*deger\w*"
    r")(?![a-z0-9])"
)

_FORECAST_CUE_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"tahmin\w*|arima|holt[\s\-]*winters|lstm|prophet|"
    r"zaman\s+serisi|hedef\s+fiyat\w*|fiyat\s+hedef\w*|fiyat\s+tahmin\w*|"
    r"projeksiyon\w*|trend\w*|forecast\w*|30\s*gunluk|30g|guven\s+(?:band|koni)\w*"
    r")(?![a-z0-9])"
)

_RISK_VAR_CUE_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"cvar|value\s+at\s+risk|riske\s+maruz|expected\s+shortfall|"
    r"(?:%\s*(?:95|99)|95|99|parametrik|tarihsel|stresli)\s*var|"
    r"var\s*(?:95|99|%|hesab\w*|oran\w*|deger\w*|analiz\w*|metri\w*)|"
    r"volatilite\w*|max[\s\-]*drawdown|drawdown|maksimum\s+dusus|"
    r"korelasyon\w*|piyasa\s+risk\w*|kuyruk\s+risk\w*|sistematik\s+risk\w*|"
    r"idiyosenkratik|ewma|student'?s?\s*t|"
    r"risk\s+(?:profil\w*|analiz\w*|metri\w*|taraf\w*|durum\w*|seviye\w*)|"
    r"en\s+buyuk\s+risk\w*|temel\s+risk\w*|finansal\s+risk\w*|ne\s+kadar\s+riskli"
    r")(?![a-z0-9])"
)

# Case-sensitive VaR/CVaR detector so Turkish existential verb "var" is never falsely matched
_EXPLICIT_VAR_UPPER_RE = re.compile(r"(?<![A-Za-z0-9])(?:CVaR|CVAR|VaR|VAR)(?![A-Za-z0-9])")

_STRONG_FOLLOWUP_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"bunu\b|bunun\b|onu\b|onun\b|bunlari\b|"
    r"biraz\s+daha|daha\s+ac\b|daha\s+fazla\s+ac|daha\s+detay\w*|"
    r"detaylandir\w*|ayrintil\w*|devam\s+et\w*|acabilir\s+misin"
    r")(?![a-z0-9])"
)

_DISCOURSE_FOLLOWUP_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"peki\b|ya\s+|neden\b|niye\b|tarafi\s+nasil|kismi\s+nasil|acisindan\s+nasil|"
    r"o\s+zaman|bu\s+durumda|buna\s+gore"
    r")(?![a-z0-9])"
)

# ---------------------------------------------------------------------------
# Macro Shock Parameter Extraction
# ---------------------------------------------------------------------------

# Category -> regex matching anchor keywords (folded text).
# Note: `kur` uses strict Turkish inflections so "kurum/kurul/kurumsal" never matches.
_SHOCK_ANCHOR_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (
        "fx",
        r"(?:dolar\w*|doviz(?:\s+kur\w*)?|usd(?:/?try)?|euro?|kur(?:u|un|da|daki|dan|la|lar\w*|a|uyla)?)",
    ),
    (
        "interest",
        r"(?:politika\s+faiz\w*|tcmb\s+faiz\w*|faiz\w*)",
    ),
    (
        "demand",
        r"(?:satis\s+hacm\w*|satis\s+ciro\w*|talep\w*|taleb\w*|satis\w*|ciro\w*|hasilat\w*)",
    ),
    (
        "energy",
        r"(?:enerji\s+maliyet\w*|petrol\s+fiyat\w*|petrol\w*|enerji\w*|maliyet\w*|akaryakit\w*|yakit\w*|brent|dogalgaz\w*|elektrik\w*|cogs)",
    ),
    (
        "inflation",
        r"(?:enflasyon\w*|tufe|ufe)",
    ),
)

_COMBINED_SHOCK_ANCHOR_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    + "|".join(f"(?P<{cat}>{pat})" for cat, pat in _SHOCK_ANCHOR_PATTERNS)
    + r")(?![a-z0-9])"
)

_GENERIC_SHOCK_WORD_RE = re.compile(
    r"(?<![a-z0-9])(?:sok\w*|stres\w*|senaryo\w*|simule\w*|simulasyon\w*|what[\s\-]*if)(?![a-z0-9])"
)

# Matches numbers with explicit shock unit: `%30`, `30%`, `-%15`, `+%20`, `yuzde 25`,
# `400 baz puan`, `500 bps`, `5 puan`.
_SHOCK_NUM_RE = re.compile(
    r"(?P<sign_pre>[+-])?\s*"
    r"(?:"
    r"(?:%|yuzde\s+)(?P<sign_after_pct>[+-])?(?P<pct_prefix_val>\d+(?:[.,]\d+)?)"
    r"|(?P<pct_suffix_val>\d+(?:[.,]\d+)?)\s*%"
    r"|(?P<bps_val>\d+(?:[.,]\d+)?)\s*(?:baz\s+puan\w*|bps|bp)(?![a-z0-9])"
    r"|(?P<puan_val>\d+(?:[.,]\d+)?)\s*puan\w*(?![a-z0-9])"
    r")"
)

_NEG_DIR_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"dus\w*|daral\w*|azal\w*|gerile\w*|iner\w*|inme\w*|inis\w*|indir\w*|"
    r"kayb\w*|kayip\w*|eksil\w*|ucuzla\w*|zayifla\w*|kucul\w*|"
    r"coker\w*|cokus\w*|cokme\w*|coktu\w*|"
    r"negatif|asagi|eksi\b"
    r")"
)

_POS_DIR_RE = re.compile(
    r"(?<![a-z0-9])(?:"
    r"artar\w*|artip|artis\w*|artma\w*|artir\w*|artti\w*|artacak\w*|artsa\w*|artiyo\w*|"
    r"yuksel\w*|cikar\w*|cikis\w*|cikma\w*|cikti\w*|cikacak\w*|ciksa\w*|cikiyo\w*|"
    r"tirman\w*|buyu\w*|genisle\w*|"
    r"zaml\w*|pahali\w*|firla\w*|sicra\w*|pozitif|yukari|katlan\w*"
    r")"
)

_LIMIT_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<![a-z0-9%])(?:ilk|top|en\s+iyi|son)\s+(\d{1,3})(?![a-z0-9%])"),
    re.compile(
        r"(?<![a-z0-9%])(?<!yuzde\s)(\d{1,3})\s+"
        r"(?:[a-z]+\s+){0,2}"
        r"(?:hisse\w*|sirket\w*|tane|adet|banka\w*|holding\w*)"
        r"(?![a-z0-9])"
    ),
)


def _parse_number_match(m: re.Match[str]) -> Tuple[float, str, Optional[int]]:
    """Extracts `(magnitude, unit_kind, explicit_sign)` from `_SHOCK_NUM_RE` match."""
    sign_tok = m.group("sign_pre") or m.group("sign_after_pct")
    explicit_sign: Optional[int] = -1 if sign_tok == "-" else (1 if sign_tok == "+" else None)

    if m.group("pct_prefix_val") is not None:
        return float(m.group("pct_prefix_val").replace(",", ".")), "pct", explicit_sign
    if m.group("pct_suffix_val") is not None:
        return float(m.group("pct_suffix_val").replace(",", ".")), "pct", explicit_sign
    if m.group("bps_val") is not None:
        return float(m.group("bps_val").replace(",", ".")), "bps", explicit_sign
    return float(m.group("puan_val").replace(",", ".")), "puan", explicit_sign


def _detect_direction(segment: str) -> Optional[int]:
    """Returns -1 for downward/contraction wording, +1 for upward wording, else None."""
    neg = _NEG_DIR_RE.search(segment)
    pos = _POS_DIR_RE.search(segment)
    if neg and pos:
        return -1 if neg.start() < pos.start() else 1
    if neg:
        return -1
    if pos:
        return 1
    return None


def _extract_shock_params(folded: str) -> Tuple[Dict[str, Optional[Any]], Set[str], bool]:
    """
    Extracts structured macro shock parameters from a Turkish query.
    Returns `(shock_dict, matched_categories, has_macro_keyword)`.
    """
    raw_anchors: List[Tuple[int, int, str]] = []
    for m in _COMBINED_SHOCK_ANCHOR_RE.finditer(folded):
        cat = m.lastgroup or ""
        if cat:
            raw_anchors.append((m.start(), m.end(), cat))

    # Merge adjacent anchors belonging to the same category (e.g. "enerji maliyetleri", "doviz kuru")
    anchors: List[Tuple[int, int, str]] = []
    for start, end, cat in raw_anchors:
        if anchors and anchors[-1][2] == cat and (start - anchors[-1][1]) <= 12:
            anchors[-1] = (anchors[-1][0], end, cat)
        else:
            anchors.append((start, end, cat))

    has_macro_keyword = bool(anchors) or bool(_GENERIC_SHOCK_WORD_RE.search(folded))
    sentence_dir = _detect_direction(folded)
    has_shock_word = bool(_GENERIC_SHOCK_WORD_RE.search(folded))

    shock_values: Dict[str, Optional[Any]] = {
        "fx_shock_pct": None,
        "interest_shock_bps": None,
        "demand_shock_pct": None,
        "energy_shock_pct": None,
        "inflation_shock_pct": None,
    }
    matched_categories: Set[str] = set()
    used_num_spans: List[Tuple[int, int]] = []

    def _span_used(s: int, e: int) -> bool:
        return any(not (e <= us or s >= ue) for us, ue in used_num_spans)

    for idx, (a_start, a_end, cat) in enumerate(anchors):
        prev_end = anchors[idx - 1][1] if idx > 0 else 0
        next_start = anchors[idx + 1][0] if (idx + 1) < len(anchors) else len(folded)

        after_seg = folded[a_end:next_start]
        before_seg = folded[prev_end:a_start]

        chosen_match: Optional[re.Match[str]] = None
        chosen_offset = 0
        dir_window = ""

        # 1. Prefer number following the keyword in the same clause (e.g. "dolar %35 artip")
        for nm in _SHOCK_NUM_RE.finditer(after_seg):
            abs_s, abs_e = a_end + nm.start(), a_end + nm.end()
            if nm.start() <= 35 and not _span_used(abs_s, abs_e):
                chosen_match = nm
                chosen_offset = a_end
                dir_window = after_seg[nm.end():min(len(after_seg), nm.end() + 40)]
                break

        # 2. Fallback: number immediately preceding the keyword (e.g. "%30 kur soku", "500 bps faiz artisi")
        if chosen_match is None:
            before_matches = list(_SHOCK_NUM_RE.finditer(before_seg))
            if before_matches:
                nm = before_matches[-1]
                gap = len(before_seg) - nm.end()
                abs_s, abs_e = prev_end + nm.start(), prev_end + nm.end()
                if gap <= 12 and not _span_used(abs_s, abs_e):
                    chosen_match = nm
                    chosen_offset = prev_end
                    dir_window = after_seg[:40]

        if chosen_match is None:
            continue

        mag, unit_kind, explicit_sign = _parse_number_match(chosen_match)

        # Ignore bare "puan" for non-interest categories unless explicitly percentage
        if cat != "interest" and unit_kind in ("bps", "puan"):
            continue

        abs_s = chosen_offset + chosen_match.start()
        abs_e = chosen_offset + chosen_match.end()
        used_num_spans.append((abs_s, abs_e))

        # Resolve sign: explicit +/- > local direction > shared trailing direction > category default
        if explicit_sign is not None:
            sign = explicit_sign
        else:
            local_dir = _detect_direction(dir_window)
            if local_dir is not None:
                sign = local_dir
            elif sentence_dir is not None:
                sign = sentence_dir
            else:
                # Default shock direction: demand shocks imply contraction; cost/fx/rate shocks imply increase
                sign = -1 if (cat == "demand" and has_shock_word) else 1

        if cat == "interest":
            if unit_kind == "bps":
                bps_val = sign * mag
            elif unit_kind == "pct":
                bps_val = sign * mag * 100.0
            else:  # unit_kind == "puan"
                bps_val = sign * (mag if mag >= 25.0 else mag * 100.0)
            rounded_bps = round(bps_val, 2)
            shock_values["interest_shock_bps"] = (
                int(round(rounded_bps)) if float(rounded_bps).is_integer() else rounded_bps
            )
            matched_categories.add("interest")
        else:
            pct_val = round(sign * mag, 2)
            key = f"{cat}_shock_pct"
            if key in shock_values and shock_values[key] is None:
                shock_values[key] = pct_val
                matched_categories.add(cat)

    return shock_values, matched_categories, has_macro_keyword


def _extract_sector_filter(
    folded: str,
    resolved_tickers: Sequence[str],
    matched_shock_categories: Set[str],
    has_screener_cue: bool,
    bist30_only: bool,
) -> Optional[str]:
    """Maps Turkish sector keywords to canonical `BIST_100_UNIVERSE` sector names."""
    bist_map = get_bist100_map()
    company_name_folded = " ".join(
        _fold_tr(bist_map[t]["name"]) for t in resolved_tickers if t in bist_map
    )

    for kw, canonical_sector in SECTOR_KEYWORD_MAP:
        if canonical_sector not in _UNIVERSE_SECTORS:
            continue
        pat = re.compile(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])")
        if not pat.search(folded):
            continue

        # Guard 1: Don't mistake macro shock keywords ("petrol %25 artarsa") for a sector filter
        if (
            kw in _SHOCK_OVERLAPPING_SECTOR_KEYS
            and "energy" in matched_shock_categories
            and not has_screener_cue
            and not bist30_only
        ):
            continue

        # Guard 2: Don't mistake part of a resolved company's own name ("Koç Holding", "Astor Enerji")
        # for a sector filter when no screener/sector listing cue is present
        if (
            resolved_tickers
            and not has_screener_cue
            and not bist30_only
            and kw in company_name_folded
        ):
            continue

        return canonical_sector

    return None


def _extract_sort_by(folded: str) -> Optional[str]:
    for sort_key, phrases in _SORT_PATTERNS:
        for phrase in phrases:
            if re.search(rf"(?<![a-z0-9]){re.escape(phrase)}(?![a-z0-9])", folded):
                return sort_key
    return None


def _extract_limit(folded: str) -> Optional[int]:
    # Strip index numbers ("bist 30", "bist 100", "xu030", "xu100") so they are never treated as limits
    scrubbed = _BIST30_RE.sub(" ", folded)
    scrubbed = _BIST100_RE.sub(" ", scrubbed)
    for pat in _LIMIT_PATTERNS:
        m = pat.search(scrubbed)
        if m:
            try:
                val = int(m.group(1))
                if 1 <= val <= 100:
                    return val
            except ValueError:
                continue
    return None


def _extract_view_keyword(folded: str) -> Optional[str]:
    for view_id, keywords in VIEW_KEYWORD_MAP:
        for kw in keywords:
            if re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", folded):
                return view_id
    return None


def _is_pure_greeting(folded: str, resolved_tickers: Sequence[str]) -> bool:
    if resolved_tickers:
        return False
    cleaned = re.sub(r"[^\w\s/]", " ", folded)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if not cleaned:
        return False
    words = cleaned.split()
    if len(words) > 8:
        return False
    if any(re.search(rf"(?<![a-z0-9]){re.escape(kw)}(?![a-z0-9])", cleaned) for kw in _NON_GREETING_KEYWORDS):
        return False
    return any(re.search(rf"(?<![a-z0-9]){re.escape(gp)}(?![a-z0-9])", cleaned) for gp in _GREETING_PHRASES)


def _infer_previous_intent(history: Optional[List[Dict[str, Any]]]) -> Optional[str]:
    """Infers the most recent analytical intent from conversation history."""
    if not history or not isinstance(history, list):
        return None
    for item in reversed(history):
        if not isinstance(item, dict):
            continue
        content = str(item.get("content") or item.get("text") or "").strip()
        if not content:
            continue
        folded = _fold_tr(content)
        if _SCORING_CUE_RE.search(folded):
            return "scoring"
        if _EVENT_STUDY_CUE_RE.search(folded):
            return "event_study"
        if _FORECAST_CUE_RE.search(folded):
            return "forecast"
        shocks, cats, _ = _extract_shock_params(folded)
        if cats:
            return "custom_stress"
        if _RISK_VAR_CUE_RE.search(folded) or _EXPLICIT_VAR_UPPER_RE.search(content):
            return "risk_var"
        if any(k in folded for k in ("stres", "kur soku", "faiz", "senaryo")):
            return "custom_stress"
        if _SCREENER_CUE_RE.search(folded) or _BIST30_RE.search(folded):
            return "screener"
        if _COMPARE_CUE_RE.search(folded) or " vs " in folded:
            return "compare"
        if not _is_pure_greeting(folded, []):
            return "company_overview"
    return None


def analyze_user_intent(
    message: str,
    active_ticker: str,
    resolved_tickers: list[str],
    history: list[dict] | None = None,
) -> dict[str, Any]:
    """
    Classifies a Turkish user message into a primary intent + secondary intent tags
    and extracts structured quantitative, screener, and UI navigation parameters.

    Args:
        message: Raw user chat message.
        active_ticker: Currently active BIST ticker in the terminal UI.
        resolved_tickers: Ordered list of BIST tickers resolved from `message`.
        history: Optional prior conversation turns (`[{"role": ..., "content": ...}]`).

    Returns:
        Structured NLU dictionary containing `intent`, `secondary_intents`,
        `confidence`, `active_ticker`, `resolved_tickers`, `target_tickers`,
        `is_follow_up`, `previous_intent`, and `extracted_params`.
    """
    raw = (message or "").strip()
    folded = _fold_tr(raw)
    clean_active = normalize_ticker(active_ticker) if active_ticker else ""

    clean_resolved: List[str] = []
    seen_tickers: Set[str] = set()
    for t in (resolved_tickers or []):
        nt = normalize_ticker(t)
        if nt and nt not in seen_tickers:
            seen_tickers.add(nt)
            clean_resolved.append(nt)

    has_history = bool(
        history
        and isinstance(history, list)
        and any(isinstance(h, dict) and str(h.get("content") or h.get("text") or "").strip() for h in history)
    )
    previous_intent = _infer_previous_intent(history) if has_history else None

    # 1. Extract macro shock parameters
    shock_params, matched_shock_categories, has_macro_keyword = _extract_shock_params(folded)
    has_numeric_shock = len(matched_shock_categories) > 0

    # 2. Extract screener parameters
    bist30_only = bool(_BIST30_RE.search(folded))
    has_bist100 = bool(_BIST100_RE.search(folded))
    sort_by = _extract_sort_by(folded)
    limit = _extract_limit(folded)
    has_screener_cue = bool(_SCREENER_CUE_RE.search(folded))
    sector_filter = _extract_sector_filter(
        folded=folded,
        resolved_tickers=clean_resolved,
        matched_shock_categories=matched_shock_categories,
        has_screener_cue=has_screener_cue,
        bist30_only=bist30_only,
    )

    # 3. Extract UI command parameters
    open_signal_report = bool(_SIGNAL_REPORT_RE.search(folded))
    has_ui_surface = bool(_UI_SURFACE_RE.search(folded))
    has_ui_nav_verb = bool(_UI_NAV_VERB_RE.search(folded))
    has_ui_show_verb = bool(_UI_SHOW_OR_BUILD_VERB_RE.search(folded))
    candidate_view = _extract_view_keyword(folded)

    # UI command triggers ONLY on explicit screen/tab navigation or signal report requests
    # (prevents false triggers on "Bunu biraz daha aç" or "THYAO stres testi nedir?")
    is_ticker_switch_cmd = bool(
        clean_resolved
        and has_ui_nav_verb
        and (has_ui_surface or re.search(r"(?<![a-z0-9])(?:gec|gecelim|git|gidelim|ac)(?![a-z0-9])", folded))
        and not has_numeric_shock
        and len(folded.split()) <= 6
    )
    is_view_nav_cmd = bool(
        candidate_view is not None
        and (
            (has_ui_surface and (has_ui_nav_verb or has_ui_show_verb))
            or (has_ui_nav_verb and not _STRONG_FOLLOWUP_RE.search(folded))
        )
    )
    is_report_cmd = bool(open_signal_report and (has_ui_nav_verb or has_ui_show_verb or len(folded.split()) <= 4))
    is_ui_command = is_report_cmd or is_view_nav_cmd or is_ticker_switch_cmd

    requested_view: Optional[str] = candidate_view if (is_view_nav_cmd or (is_ui_command and candidate_view)) else None

    # 4. Detect candidate intents
    words = [w for w in re.sub(r"[^\w\s]", " ", folded).split() if w]
    word_count = len(words)

    is_greeting = _is_pure_greeting(folded, clean_resolved)
    is_custom_stress = has_macro_keyword and has_numeric_shock

    has_compare_cue = bool(_COMPARE_CUE_RE.search(folded))
    is_compare = len(clean_resolved) >= 2 or (
        len(clean_resolved) == 1
        and has_compare_cue
        and bool(clean_active)
        and clean_resolved[0] != clean_active
    )

    is_screener = (
        not is_compare
        and not is_custom_stress
        and (
            sort_by is not None
            or (bist30_only and (not clean_resolved or has_screener_cue))
            or (sector_filter is not None and (not clean_resolved or has_screener_cue))
            or (has_bist100 and not clean_resolved and (has_screener_cue or sector_filter is not None or word_count <= 5))
            or (has_screener_cue and not clean_resolved and not is_ui_command)
        )
    )

    is_scoring = bool(_SCORING_CUE_RE.search(folded))
    is_event_study = bool(_EVENT_STUDY_CUE_RE.search(folded))
    is_forecast = bool(_FORECAST_CUE_RE.search(folded))
    is_risk_var = bool(_RISK_VAR_CUE_RE.search(folded) or _EXPLICIT_VAR_UPPER_RE.search(raw))

    has_strong_followup = bool(_STRONG_FOLLOWUP_RE.search(folded))
    has_discourse_followup = bool(_DISCOURSE_FOLLOWUP_RE.search(folded))
    has_deep_metric_term = bool(
        re.search(
            r"(?<![a-z0-9])(?:piotroski|altman|arima|holt|lstm|capm|cvar|drawdown|volatilite|korelasyon|car|sue|f/k|pd/dd|roe|roa)(?![a-z0-9])",
            folded,
        )
        or _EXPLICIT_VAR_UPPER_RE.search(raw)
    )

    is_follow_up = False
    if not is_greeting and not is_custom_stress and not is_compare and not is_screener and not is_ui_command:
        if has_strong_followup and word_count <= 10 and not has_deep_metric_term:
            is_follow_up = True
        elif has_history and word_count <= 7 and not clean_resolved and not has_deep_metric_term:
            if has_discourse_followup or re.search(r"(?<![a-z0-9])(?:taraf\w*|peki|ya\s+)(?![a-z0-9])", folded):
                is_follow_up = True

    # 5. Collect matched candidates in priority order
    candidates: List[Tuple[str, float]] = []

    if is_greeting:
        candidates.append(("greeting", 0.98))
    if is_custom_stress:
        candidates.append(("custom_stress", 0.96))
    if is_ui_command:
        candidates.append(("ui_command", 0.95))
    if is_compare:
        candidates.append(("compare", 0.94))
    if is_screener:
        candidates.append(("screener", 0.92))
    if is_follow_up:
        candidates.append(("follow_up", 0.88))
    if is_scoring:
        candidates.append(("scoring", 0.90))
    if is_event_study:
        candidates.append(("event_study", 0.90))
    if is_forecast:
        candidates.append(("forecast", 0.90))
    if is_risk_var:
        candidates.append(("risk_var", 0.89))

    if not candidates:
        primary_intent = "company_overview"
        confidence = 0.78 if (clean_resolved or clean_active) else 0.65
        secondary_intents: List[str] = []
    else:
        primary_intent, confidence = candidates[0]
        secondary_intents = []
        for label, _ in candidates[1:]:
            if label != primary_intent and label not in secondary_intents:
                secondary_intents.append(label)

    # 6. Resolve target tickers for downstream execution
    if primary_intent in ("greeting", "screener"):
        target_tickers: List[str] = []
    elif primary_intent == "compare":
        if len(clean_resolved) >= 2:
            target_tickers = clean_resolved[:3]
        elif len(clean_resolved) == 1 and clean_active and clean_resolved[0] != clean_active:
            target_tickers = [clean_active, clean_resolved[0]]
        else:
            target_tickers = clean_resolved[:3]
    else:
        if clean_resolved:
            target_tickers = clean_resolved[:3]
        elif clean_active:
            target_tickers = [clean_active]
        else:
            target_tickers = []

    extracted_params: Dict[str, Any] = {
        "fx_shock_pct": shock_params["fx_shock_pct"],
        "interest_shock_bps": shock_params["interest_shock_bps"],
        "demand_shock_pct": shock_params["demand_shock_pct"],
        "energy_shock_pct": shock_params["energy_shock_pct"],
        "inflation_shock_pct": shock_params["inflation_shock_pct"],
        "sector_filter": sector_filter,
        "bist30_only": bist30_only,
        "sort_by": sort_by,
        "limit": limit,
        "requested_view": requested_view,
        "open_signal_report": open_signal_report,
    }

    return {
        "intent": primary_intent,
        "secondary_intents": secondary_intents,
        "confidence": confidence,
        "active_ticker": clean_active,
        "resolved_tickers": clean_resolved,
        "target_tickers": target_tickers,
        "is_follow_up": is_follow_up or (primary_intent == "follow_up"),
        "previous_intent": previous_intent,
        "extracted_params": extracted_params,
    }
