"""
QuantFlux BIST-100 Kriz Domino & Sektörel Bulaşma (Contagion) Motoru
--------------------------------------------------------------------
BIST-100 evrenindeki tam 100 şirketi canlı piyasa verileri (`CompanyMetadata`,
`PriceBar`) ve varsa gerçek SQLite bilanço verileriyle (`FinancialStatement`)
birleştirerek 2 dalgalı makro şok ve sektörler arası domino bulaşma simülasyonu
yürütür:
  - 1. Dalga (Direct Macro Shock): Kur (USD/TRY %), Politika Faizi (bps),
    Enerji/Petrol (%) ve İç Talep/Büyüme (%) şoklarının sektör/şirket bazlı
    duyarlılık katsayılarıyla doğrudan etkisi.
  - Bilanço Kalibrasyonu: SQLite'ta gerçek bilançosu bulunan şirketlerde
    (`has_full_data=True`) borç/özkaynak, cari oran ve nakit oranı katsayıları
    dinamik olarak kalibre eder.
  - 2. Dalga (Cross-Sector Domino / Contagion): Bankacılık -> GYO/Holding/Sanayi
    kredi kanalı, Enerji/Petrol -> Havacılık/Çimento/Demir-Çelik/Kimya maliyet
    kanalı, Otomotiv/Demir-Çelik/GYO/Perakende tedarik zinciri kanalları
    üzerinden sektörler arası bulaşma etkisini hesaplar.
"""

from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

import backend.database as db_module
from backend.bist100_universe import BIST_100_UNIVERSE
from backend.company_data import COMPANY_META, EXTENDED_COMPANY_META
from backend.models import CompanyMetadata, FinancialStatement, PriceBar


# ---------------------------------------------------------------------------
# 1. Macro Shock Bounds & Presets
# ---------------------------------------------------------------------------

SHOCK_BOUNDS: Dict[str, Tuple[float, float]] = {
    "fx_shock_pct": (-30.0, 60.0),
    "interest_shock_bps": (-1000.0, 1500.0),
    "energy_shock_pct": (-40.0, 80.0),
    "demand_shock_pct": (-40.0, 30.0),
}

DOMINO_PRESETS: List[Dict[str, Any]] = [
    {
        "id": "fx_surge",
        "name": "Dolar +%30 Kur Şoku",
        "badge": "KUR ŞOKU",
        "description": (
            "USD/TRY kurunda %30 sert yükseliş, +250 bps faiz tepkisi, %10 enerji "
            "maliyeti artışı ve %5 iç talep yavaşlaması. İhracatçı ve döviz gelirli "
            "şirketler ayrışırken döviz borçlu/ithalatçı yapılar baskı altında kalır."
        ),
        "fx_shock_pct": 30.0,
        "interest_shock_bps": 250.0,
        "energy_shock_pct": 10.0,
        "demand_shock_pct": -5.0,
    },
    {
        "id": "rate_hike",
        "name": "Sert Faiz Artışı (+500 bps)",
        "badge": "PARASAL SIKILAŞMA",
        "description": (
            "Politika faizinde +500 bps sert artış, TL'de %8 değerlenme ve iç talepte "
            "%12 daralma. Yüksek kaldıraçlı GYO ve sanayi hisseleri kredi kanalıyla "
            "darbe alırken nakit zengini ve sigorta şirketleri pozitif ayrışır."
        ),
        "fx_shock_pct": -8.0,
        "interest_shock_bps": 500.0,
        "energy_shock_pct": 0.0,
        "demand_shock_pct": -12.0,
    },
    {
        "id": "energy_crisis",
        "name": "Küresel Enerji & Petrol Krizi",
        "badge": "ENERJİ ŞOKU",
        "description": (
            "Petrol ve enerji fiyatlarında %45 sıçrama, %15 kur baskısı, +100 bps faiz "
            "ve %10 talep daralması. Rafineri ve enerji üreticileri güçlü marj yakalarken "
            "havacılık, çimento ve petrokimya maliyet domino etkisiyle sert sarsılır."
        ),
        "fx_shock_pct": 15.0,
        "interest_shock_bps": 100.0,
        "energy_shock_pct": 45.0,
        "demand_shock_pct": -10.0,
    },
    {
        "id": "stagflation",
        "name": "Stagflasyon Fırtınası",
        "badge": "ÇOKLU KRİZ",
        "description": (
            "Kurda %25 sıçrama, +400 bps faiz artışı, %25 enerji maliyeti şoku ve %20 "
            "sert talep çöküşü. Hem kredi hem maliyet hem tedarik zinciri domino "
            "kanallarını eşzamanlı tetikleyen sistemik stres senaryosu."
        ),
        "fx_shock_pct": 25.0,
        "interest_shock_bps": 400.0,
        "energy_shock_pct": 25.0,
        "demand_shock_pct": -20.0,
    },
    {
        "id": "bull_rally",
        "name": "Küresel Risk İştahı & Ralli",
        "badge": "BOĞA PİYASASI",
        "description": (
            "-250 bps faiz indirimi, %18 güçlü büyüme/talep ivmesi, %10 enerji ucuzlaması "
            "ve %5 kur istikrarı. Bankacılık, GYO, havacılık ve döngüsel tüketim "
            "sektörlerinde pozitif domino genişlemesi."
        ),
        "fx_shock_pct": -5.0,
        "interest_shock_bps": -250.0,
        "energy_shock_pct": -10.0,
        "demand_shock_pct": 18.0,
    },
]

DOMINO_PRESETS_BY_ID: Dict[str, Dict[str, Any]] = {
    preset["id"]: preset for preset in DOMINO_PRESETS
}


# ---------------------------------------------------------------------------
# 2. Sector & Company Macro Sensitivities
# ---------------------------------------------------------------------------
# Units:
#   fx_sensitivity:     % valuation impact per +1% USD/TRY move
#   rate_sensitivity:   % valuation impact per +100 bps policy rate hike
#   energy_sensitivity: % valuation impact per +1% energy/oil price jump
#   demand_sensitivity: % valuation impact per +1% domestic demand/growth change

DEFAULT_SECTOR_SENSITIVITY: Dict[str, float] = {
    "fx_sensitivity": 0.05,
    "rate_sensitivity": -0.80,
    "energy_sensitivity": -0.10,
    "demand_sensitivity": 0.45,
}

SECTOR_SENSITIVITIES: Dict[str, Dict[str, float]] = {
    "Aracı Kurum / Finans": {
        "fx_sensitivity": 0.05,
        "rate_sensitivity": -0.85,
        "energy_sensitivity": -0.04,
        "demand_sensitivity": 0.70,
    },
    "Bankacılık": {
        "fx_sensitivity": -0.08,
        "rate_sensitivity": -1.15,
        "energy_sensitivity": -0.05,
        "demand_sensitivity": 0.65,
    },
    "Cam / Sanayi": {
        "fx_sensitivity": 0.20,
        "rate_sensitivity": -0.95,
        "energy_sensitivity": -0.28,
        "demand_sensitivity": 0.52,
    },
    "Dayanıklı Tüketim": {
        "fx_sensitivity": 0.14,
        "rate_sensitivity": -1.45,
        "energy_sensitivity": -0.16,
        "demand_sensitivity": 0.70,
    },
    "Demir Çelik": {
        "fx_sensitivity": 0.26,
        "rate_sensitivity": -0.70,
        "energy_sensitivity": -0.22,
        "demand_sensitivity": 0.62,
    },
    "Enerji": {
        "fx_sensitivity": 0.10,
        "rate_sensitivity": -0.95,
        "energy_sensitivity": 0.34,
        "demand_sensitivity": 0.24,
    },
    "Enerji / Teknoloji": {
        "fx_sensitivity": 0.16,
        "rate_sensitivity": -1.10,
        "energy_sensitivity": 0.28,
        "demand_sensitivity": 0.38,
    },
    "GYO": {
        "fx_sensitivity": -0.15,
        "rate_sensitivity": -2.20,
        "energy_sensitivity": -0.08,
        "demand_sensitivity": 0.72,
    },
    "Gıda": {
        "fx_sensitivity": -0.12,
        "rate_sensitivity": -0.80,
        "energy_sensitivity": -0.12,
        "demand_sensitivity": 0.20,
    },
    "Gıda / Perakende": {
        "fx_sensitivity": -0.10,
        "rate_sensitivity": -0.55,
        "energy_sensitivity": -0.12,
        "demand_sensitivity": 0.45,
    },
    "Havacılık": {
        "fx_sensitivity": 0.22,
        "rate_sensitivity": -0.75,
        "energy_sensitivity": -0.42,
        "demand_sensitivity": 0.55,
    },
    "Holding": {
        "fx_sensitivity": 0.08,
        "rate_sensitivity": -0.85,
        "energy_sensitivity": -0.05,
        "demand_sensitivity": 0.55,
    },
    "Kimya": {
        "fx_sensitivity": 0.22,
        "rate_sensitivity": -0.75,
        "energy_sensitivity": -0.24,
        "demand_sensitivity": 0.45,
    },
    "Kimya / Polyester": {
        "fx_sensitivity": -0.24,
        "rate_sensitivity": -1.90,
        "energy_sensitivity": -0.28,
        "demand_sensitivity": 0.55,
    },
    "Kimya / Tarım": {
        "fx_sensitivity": -0.18,
        "rate_sensitivity": -1.55,
        "energy_sensitivity": -0.26,
        "demand_sensitivity": 0.30,
    },
    "Madencilik": {
        "fx_sensitivity": 0.40,
        "rate_sensitivity": 0.50,
        "energy_sensitivity": -0.06,
        "demand_sensitivity": 0.10,
    },
    "Madencilik / Enerji": {
        "fx_sensitivity": 0.34,
        "rate_sensitivity": 0.40,
        "energy_sensitivity": 0.14,
        "demand_sensitivity": 0.12,
    },
    "Metal / Sanayi": {
        "fx_sensitivity": 0.28,
        "rate_sensitivity": -0.85,
        "energy_sensitivity": -0.15,
        "demand_sensitivity": 0.55,
    },
    "Otomotiv": {
        "fx_sensitivity": 0.14,
        "rate_sensitivity": -1.35,
        "energy_sensitivity": -0.14,
        "demand_sensitivity": 0.68,
    },
    "Otomotiv / Savunma": {
        "fx_sensitivity": 0.28,
        "rate_sensitivity": -0.85,
        "energy_sensitivity": -0.10,
        "demand_sensitivity": 0.36,
    },
    "Otomotiv Yan Sanayi": {
        "fx_sensitivity": 0.34,
        "rate_sensitivity": -0.60,
        "energy_sensitivity": -0.16,
        "demand_sensitivity": 0.55,
    },
    "Perakende": {
        "fx_sensitivity": -0.05,
        "rate_sensitivity": 0.25,
        "energy_sensitivity": -0.10,
        "demand_sensitivity": 0.22,
    },
    "Perakende / Teknoloji": {
        "fx_sensitivity": -0.28,
        "rate_sensitivity": -1.50,
        "energy_sensitivity": -0.08,
        "demand_sensitivity": 0.78,
    },
    "Perakende / Tekstil": {
        "fx_sensitivity": -0.08,
        "rate_sensitivity": -0.75,
        "energy_sensitivity": -0.08,
        "demand_sensitivity": 0.62,
    },
    "Petrol / Kimya": {
        "fx_sensitivity": 0.22,
        "rate_sensitivity": -0.15,
        "energy_sensitivity": 0.28,
        "demand_sensitivity": 0.35,
    },
    "Savunma / Teknoloji": {
        "fx_sensitivity": 0.32,
        "rate_sensitivity": -0.35,
        "energy_sensitivity": -0.04,
        "demand_sensitivity": 0.15,
    },
    "Sağlık": {
        "fx_sensitivity": -0.08,
        "rate_sensitivity": -0.45,
        "energy_sensitivity": -0.06,
        "demand_sensitivity": 0.14,
    },
    "Sağlık / İlaç": {
        "fx_sensitivity": -0.14,
        "rate_sensitivity": -0.35,
        "energy_sensitivity": -0.06,
        "demand_sensitivity": 0.12,
    },
    "Sigorta": {
        "fx_sensitivity": -0.04,
        "rate_sensitivity": 1.15,
        "energy_sensitivity": -0.03,
        "demand_sensitivity": 0.25,
    },
    "Teknoloji": {
        "fx_sensitivity": 0.10,
        "rate_sensitivity": -1.20,
        "energy_sensitivity": -0.04,
        "demand_sensitivity": 0.42,
    },
    "Teknoloji / Enerji": {
        "fx_sensitivity": 0.12,
        "rate_sensitivity": -1.35,
        "energy_sensitivity": 0.24,
        "demand_sensitivity": 0.45,
    },
    "Telekomünikasyon": {
        "fx_sensitivity": -0.10,
        "rate_sensitivity": -0.60,
        "energy_sensitivity": -0.08,
        "demand_sensitivity": 0.16,
    },
    "Çimento": {
        "fx_sensitivity": -0.06,
        "rate_sensitivity": -1.25,
        "energy_sensitivity": -0.30,
        "demand_sensitivity": 0.60,
    },
    "İnşaat / Enerji": {
        "fx_sensitivity": 0.34,
        "rate_sensitivity": 0.65,
        "energy_sensitivity": 0.12,
        "demand_sensitivity": 0.22,
    },
    "İçecek": {
        "fx_sensitivity": 0.10,
        "rate_sensitivity": -0.65,
        "energy_sensitivity": -0.12,
        "demand_sensitivity": 0.28,
    },
}

# Company-level structural overrides reflecting real BIST business models
COMPANY_SENSITIVITY_OVERRIDES: Dict[str, Dict[str, float]] = {
    # Refinery vs Petrochemical split inside "Petrol / Kimya"
    "TUPRS": {
        "fx_sensitivity": 0.28,
        "rate_sensitivity": 0.35,
        "energy_sensitivity": 0.44,
        "demand_sensitivity": 0.28,
    },
    "PETKM": {
        "fx_sensitivity": 0.06,
        "rate_sensitivity": -1.35,
        "energy_sensitivity": -0.24,
        "demand_sensitivity": 0.52,
    },
    # Airlines vs Airports/Ground Handling inside "Havacılık"
    "THYAO": {
        "fx_sensitivity": 0.24,
        "rate_sensitivity": -0.70,
        "energy_sensitivity": -0.44,
        "demand_sensitivity": 0.52,
    },
    "PGSUS": {
        "fx_sensitivity": 0.20,
        "rate_sensitivity": -0.88,
        "energy_sensitivity": -0.46,
        "demand_sensitivity": 0.58,
    },
    "TAVHL": {
        "fx_sensitivity": 0.30,
        "rate_sensitivity": -0.65,
        "energy_sensitivity": -0.18,
        "demand_sensitivity": 0.50,
    },
    "CLEBI": {
        "fx_sensitivity": 0.32,
        "rate_sensitivity": -0.45,
        "energy_sensitivity": -0.16,
        "demand_sensitivity": 0.48,
    },
    # Export OEM vs Importer inside "Otomotiv"
    "FROTO": {
        "fx_sensitivity": 0.36,
        "rate_sensitivity": -0.75,
        "energy_sensitivity": -0.12,
        "demand_sensitivity": 0.45,
    },
    "DOAS": {
        "fx_sensitivity": -0.34,
        "rate_sensitivity": -1.65,
        "energy_sensitivity": -0.14,
        "demand_sensitivity": 0.82,
    },
    "TOASO": {
        "fx_sensitivity": 0.06,
        "rate_sensitivity": -1.25,
        "energy_sensitivity": -0.14,
        "demand_sensitivity": 0.70,
    },
    "TTRAK": {
        "fx_sensitivity": 0.22,
        "rate_sensitivity": -1.15,
        "energy_sensitivity": -0.12,
        "demand_sensitivity": 0.52,
    },
    # Holdings with distinct cash / FX / sector exposures
    "KCHOL": {
        "fx_sensitivity": 0.22,
        "rate_sensitivity": 0.15,
        "energy_sensitivity": 0.08,
        "demand_sensitivity": 0.45,
    },
    "AGHOL": {
        "fx_sensitivity": -0.16,
        "rate_sensitivity": -1.15,
        "energy_sensitivity": -0.10,
        "demand_sensitivity": 0.48,
    },
    "SAHOL": {
        "fx_sensitivity": 0.08,
        "rate_sensitivity": -0.75,
        "energy_sensitivity": 0.05,
        "demand_sensitivity": 0.52,
    },
    "DOHOL": {
        "fx_sensitivity": 0.20,
        "rate_sensitivity": 0.55,
        "energy_sensitivity": 0.04,
        "demand_sensitivity": 0.35,
    },
    "ALARK": {
        "fx_sensitivity": 0.14,
        "rate_sensitivity": -0.65,
        "energy_sensitivity": 0.20,
        "demand_sensitivity": 0.38,
    },
    "BERA": {
        "fx_sensitivity": -0.14,
        "rate_sensitivity": -1.20,
        "energy_sensitivity": -0.14,
        "demand_sensitivity": 0.58,
    },
    # Energy leverage & tariff differentiation
    "ZOREN": {
        "fx_sensitivity": -0.20,
        "rate_sensitivity": -1.90,
        "energy_sensitivity": 0.24,
        "demand_sensitivity": 0.28,
    },
    "ODAS": {
        "fx_sensitivity": -0.12,
        "rate_sensitivity": -1.45,
        "energy_sensitivity": 0.32,
        "demand_sensitivity": 0.26,
    },
    "GWIND": {
        "fx_sensitivity": 0.24,
        "rate_sensitivity": -0.35,
        "energy_sensitivity": 0.36,
        "demand_sensitivity": 0.18,
    },
    "ASTOR": {
        "fx_sensitivity": 0.24,
        "rate_sensitivity": -0.45,
        "energy_sensitivity": 0.32,
        "demand_sensitivity": 0.30,
    },
    "ENJSA": {
        "fx_sensitivity": 0.04,
        "rate_sensitivity": -0.80,
        "energy_sensitivity": 0.30,
        "demand_sensitivity": 0.20,
    },
    "AKSEN": {
        "fx_sensitivity": 0.22,
        "rate_sensitivity": -0.85,
        "energy_sensitivity": 0.38,
        "demand_sensitivity": 0.22,
    },
    # Retail cash-float leaders
    "BIMAS": {
        "fx_sensitivity": -0.04,
        "rate_sensitivity": 0.38,
        "energy_sensitivity": -0.08,
        "demand_sensitivity": 0.20,
    },
    "MGROS": {
        "fx_sensitivity": -0.05,
        "rate_sensitivity": 0.28,
        "energy_sensitivity": -0.10,
        "demand_sensitivity": 0.24,
    },
    # GYO with FX/cash buffer
    "ALGYO": {
        "fx_sensitivity": 0.18,
        "rate_sensitivity": -0.85,
        "energy_sensitivity": -0.05,
        "demand_sensitivity": 0.45,
    },
    # Tech hardware importer vs SaaS
    "REEDR": {
        "fx_sensitivity": -0.26,
        "rate_sensitivity": -1.45,
        "energy_sensitivity": -0.06,
        "demand_sensitivity": 0.72,
    },
    "LOGO": {
        "fx_sensitivity": 0.18,
        "rate_sensitivity": -0.60,
        "energy_sensitivity": -0.02,
        "demand_sensitivity": 0.32,
    },
    # Beverage FX export leaders
    "CCOLA": {
        "fx_sensitivity": 0.18,
        "rate_sensitivity": -0.55,
        "energy_sensitivity": -0.10,
        "demand_sensitivity": 0.26,
    },
    # Banks: private large-cap vs public / development
    "TSKB": {
        "fx_sensitivity": 0.08,
        "rate_sensitivity": -0.65,
        "energy_sensitivity": 0.04,
        "demand_sensitivity": 0.42,
    },
    "HALKB": {
        "fx_sensitivity": -0.12,
        "rate_sensitivity": -1.30,
        "energy_sensitivity": -0.06,
        "demand_sensitivity": 0.68,
    },
    "VAKBN": {
        "fx_sensitivity": -0.10,
        "rate_sensitivity": -1.25,
        "energy_sensitivity": -0.06,
        "demand_sensitivity": 0.66,
    },
}

# Realistic BIST-100 free-float index weight tiers (raw relative scores, normalized to 100.0)
BIST100_BASE_WEIGHT_SCORES: Dict[str, float] = {
    "THYAO": 9.2,
    "BIMAS": 6.8,
    "KCHOL": 6.4,
    "TUPRS": 6.1,
    "AKBNK": 5.8,
    "GARAN": 5.4,
    "ISCTR": 5.1,
    "ASELS": 4.9,
    "YKBNK": 4.4,
    "SAHOL": 4.1,
    "TCELL": 3.8,
    "FROTO": 3.5,
    "EREGL": 3.3,
    "SISE": 2.9,
    "ENKAI": 2.7,
    "PGSUS": 2.4,
    "MGROS": 2.1,
    "AEFES": 1.9,
    "ASTOR": 1.8,
    "TTKOM": 1.7,
    "SASA": 1.6,
    "TOASO": 1.6,
    "EKGYO": 1.5,
    "PETKM": 1.3,
    "KOZAL": 1.3,
    "KRDMD": 1.2,
    "ULKER": 1.2,
    "AGHOL": 1.1,
    "ALARK": 1.1,
    "HEKTS": 1.0,
}


# ---------------------------------------------------------------------------
# 3. Cross-Sector Domino Contagion Matrix (Wave 2)
# ---------------------------------------------------------------------------
# Each entry:
#   source_sector: Sector originating the spillover
#   target_sector: Sector receiving the Wave-2 domino effect
#   weight:        Transmission elasticity (0..0.5)
#   channel:       "credit" | "cost_push" | "supply_chain" | "holding_equity"
#   stress_label:  Turkish explanation when spillover is negative (crisis/stress)
#   rally_label:   Turkish explanation when spillover is positive (relief/rally)
#
# Mechanics:
#   - For "cost_push": driven inversely by source sector's energy shock windfall
#     (energy surge -> positive for Petrol/Enerji, negative cost-push for Havacılık/Çimento/etc.).
#   - For "credit", "supply_chain", "holding_equity": co-directional with source
#     sector's Wave-1 direct impact (asymmetric: 1.0x in stress, 0.60x in rally).

CONTAGION_MATRIX: List[Dict[str, Any]] = [
    # Credit & Financing Channel (Bankacılık -> Real Estate, Holdings, Durables, Autos, Energy, Brokers)
    {
        "source_sector": "Bankacılık",
        "target_sector": "GYO",
        "weight": 0.34,
        "channel": "credit",
        "stress_label": "Bankacılık kredi daralması → GYO konut/proje finansmanı sıkışması",
        "rally_label": "Bankacılık kredi genişlemesi → GYO konut talebi desteği",
    },
    {
        "source_sector": "Bankacılık",
        "target_sector": "Holding",
        "weight": 0.24,
        "channel": "credit",
        "stress_label": "Bankacılık stresi → Holding iştirak finansmanı ve NAD baskısı",
        "rally_label": "Bankacılık rallisi → Holding finans iştirak değeri artışı",
    },
    {
        "source_sector": "Bankacılık",
        "target_sector": "Otomotiv",
        "weight": 0.22,
        "channel": "credit",
        "stress_label": "Bankacılık kredi sıkılaşması → Otomotiv taşıt kredisi daralması",
        "rally_label": "Bankacılık kredi gevşemesi → Otomotiv iç pazar canlanması",
    },
    {
        "source_sector": "Bankacılık",
        "target_sector": "Dayanıklı Tüketim",
        "weight": 0.22,
        "channel": "credit",
        "stress_label": "Bankacılık tüketici kredisi baskısı → Dayanıklı tüketim yavaşlaması",
        "rally_label": "Bankacılık kredi genişlemesi → Beyaz eşya talep artışı",
    },
    {
        "source_sector": "Bankacılık",
        "target_sector": "Enerji",
        "weight": 0.18,
        "channel": "credit",
        "stress_label": "Bankacılık finansman maliyeti → Enerji proje kredisi baskısı",
        "rally_label": "Bankacılık kredi erişimi → Enerji yatırım finansmanı rahatlaması",
    },
    {
        "source_sector": "Bankacılık",
        "target_sector": "Aracı Kurum / Finans",
        "weight": 0.28,
        "channel": "credit",
        "stress_label": "Bankacılık risk iştahı düşüşü → Aracı kurum hacim daralması",
        "rally_label": "Bankacılık likidite artışı → Aracı kurum işlem hacmi yükselişi",
    },
    {
        "source_sector": "Bankacılık",
        "target_sector": "Perakende / Teknoloji",
        "weight": 0.20,
        "channel": "credit",
        "stress_label": "Kredi kartı/taksit sıkılaşması → Teknoloji perakende daralması",
        "rally_label": "Tüketici kredisi gevşemesi → Teknoloji perakende ivmesi",
    },
    # Cost-Push Channel (Petrol / Kimya & Enerji -> Energy-Intensive Downstream)
    {
        "source_sector": "Petrol / Kimya",
        "target_sector": "Havacılık",
        "weight": 0.36,
        "channel": "cost_push",
        "stress_label": "Petrol/rafineri şoku → Havacılık jet yakıtı maliyet domino etkisi",
        "rally_label": "Petrol fiyat gevşemesi → Havacılık yakıt marjı rahatlaması",
    },
    {
        "source_sector": "Enerji",
        "target_sector": "Çimento",
        "weight": 0.30,
        "channel": "cost_push",
        "stress_label": "Enerji fiyat sıçraması → Çimento fırın yakıt/elektrik marj erimesi",
        "rally_label": "Enerji maliyet düşüşü → Çimento üretim marjı iyileşmesi",
    },
    {
        "source_sector": "Enerji",
        "target_sector": "Demir Çelik",
        "weight": 0.26,
        "channel": "cost_push",
        "stress_label": "Enerji şoku → Demir-çelik ark ocağı/elektrik girdi maliyeti artışı",
        "rally_label": "Enerji ucuzlaması → Demir-çelik üretim maliyeti rahatlaması",
    },
    {
        "source_sector": "Enerji",
        "target_sector": "Cam / Sanayi",
        "weight": 0.28,
        "channel": "cost_push",
        "stress_label": "Enerji/doğalgaz şoku → Cam sanayi fırın işletme maliyeti sıçraması",
        "rally_label": "Enerji ucuzlaması → Cam sanayi marj toparlanması",
    },
    {
        "source_sector": "Petrol / Kimya",
        "target_sector": "Kimya / Polyester",
        "weight": 0.30,
        "channel": "cost_push",
        "stress_label": "Petrol türevleri şoku → Polyester/petrokimya hammadde marj daralması",
        "rally_label": "Petrol gevşemesi → Polyester hammadde maliyeti iyileşmesi",
    },
    {
        "source_sector": "Enerji",
        "target_sector": "Kimya / Tarım",
        "weight": 0.24,
        "channel": "cost_push",
        "stress_label": "Enerji/doğalgaz şoku → Gübre ve tarım kimyasalları girdi baskısı",
        "rally_label": "Enerji gevşemesi → Kimya/tarım girdi maliyeti rahatlaması",
    },
    {
        "source_sector": "Enerji",
        "target_sector": "Kimya",
        "weight": 0.22,
        "channel": "cost_push",
        "stress_label": "Enerji maliyeti artışı → Kimya sanayi üretim marjı baskısı",
        "rally_label": "Enerji gevşemesi → Kimya sanayi marj desteği",
    },
    # Industrial Supply-Chain Channel (Otomotiv, Demir Çelik, GYO, Dayanıklı Tüketim)
    {
        "source_sector": "Otomotiv",
        "target_sector": "Otomotiv Yan Sanayi",
        "weight": 0.38,
        "channel": "supply_chain",
        "stress_label": "Otomotiv üretim daralması → Yan sanayi sipariş zinciri bulaşması",
        "rally_label": "Otomotiv talep artışı → Yan sanayi kapasite kullanımı artışı",
    },
    {
        "source_sector": "Otomotiv",
        "target_sector": "Demir Çelik",
        "weight": 0.20,
        "channel": "supply_chain",
        "stress_label": "Otomotiv yavaşlaması → Yassı çelik sipariş daralması",
        "rally_label": "Otomotiv canlanması → Yassı çelik talep desteği",
    },
    {
        "source_sector": "Otomotiv",
        "target_sector": "Cam / Sanayi",
        "weight": 0.18,
        "channel": "supply_chain",
        "stress_label": "Otomotiv daralması → Oto camı tedarik zinciri baskısı",
        "rally_label": "Otomotiv yükselişi → Oto camı sipariş ivmesi",
    },
    {
        "source_sector": "Demir Çelik",
        "target_sector": "Metal / Sanayi",
        "weight": 0.34,
        "channel": "supply_chain",
        "stress_label": "Demir-çelik daralması → Metal/boru yan sanayi bulaşması",
        "rally_label": "Demir-çelik güçlenmesi → Metal sanayi sipariş genişlemesi",
    },
    {
        "source_sector": "Demir Çelik",
        "target_sector": "Holding",
        "weight": 0.16,
        "channel": "holding_equity",
        "stress_label": "Ağır sanayi daralması → Holding sanayi portföyü değer kaybı",
        "rally_label": "Sanayi canlanması → Holding iştirak değerlemesi artışı",
    },
    {
        "source_sector": "GYO",
        "target_sector": "Çimento",
        "weight": 0.30,
        "channel": "supply_chain",
        "stress_label": "GYO proje yavaşlaması → Çimento iç pazar talep daralması",
        "rally_label": "GYO inşaat hızlanması → Çimento hacim artışı",
    },
    {
        "source_sector": "GYO",
        "target_sector": "Bankacılık",
        "weight": 0.16,
        "channel": "credit",
        "stress_label": "GYO değer kaybı → Bankacılık gayrimenkul teminat riski artışı",
        "rally_label": "GYO varlık değer artışı → Bankacılık teminat kalitesi iyileşmesi",
    },
    {
        "source_sector": "Dayanıklı Tüketim",
        "target_sector": "Perakende / Teknoloji",
        "weight": 0.24,
        "channel": "supply_chain",
        "stress_label": "Dayanıklı tüketim daralması → Elektronik perakende satış bulaşması",
        "rally_label": "Dayanıklı tüketim canlanması → Elektronik perakende büyümesi",
    },
    # Consumption & Holding Equity Channels
    {
        "source_sector": "Perakende",
        "target_sector": "Gıda",
        "weight": 0.22,
        "channel": "supply_chain",
        "stress_label": "Perakende sepet daralması → Gıda üretici raf hacmi baskısı",
        "rally_label": "Perakende büyümesi → Gıda satış hacmi desteği",
    },
    {
        "source_sector": "Perakende",
        "target_sector": "İçecek",
        "weight": 0.18,
        "channel": "supply_chain",
        "stress_label": "Perakende talep baskısı → İçecek kanal hacmi yavaşlaması",
        "rally_label": "Perakende tüketim artışı → İçecek kanal genişlemesi",
    },
    {
        "source_sector": "Perakende",
        "target_sector": "Gıda / Perakende",
        "weight": 0.20,
        "channel": "supply_chain",
        "stress_label": "Tüketici harcama kısılması → Restoran/gıda zinciri bulaşması",
        "rally_label": "Tüketici güveni artışı → Gıda perakende cirosunda artış",
    },
    {
        "source_sector": "Havacılık",
        "target_sector": "Holding",
        "weight": 0.12,
        "channel": "holding_equity",
        "stress_label": "Havacılık/turizm şoku → Ulaştırma bağlantılı holding baskısı",
        "rally_label": "Havacılık rallisi → Holding portföy desteği",
    },
    {
        "source_sector": "Holding",
        "target_sector": "Sigorta",
        "weight": 0.12,
        "channel": "holding_equity",
        "stress_label": "Holding/sanayi yavaşlaması → Kurumsal sigorta prim üretimi baskısı",
        "rally_label": "Holding büyümesi → Kurumsal sigorta prim hacmi artışı",
    },
    {
        "source_sector": "Enerji",
        "target_sector": "Enerji / Teknoloji",
        "weight": 0.24,
        "channel": "supply_chain",
        "stress_label": "Enerji sektörü stresi → Enerji teknolojileri EPC sipariş yavaşlaması",
        "rally_label": "Enerji yatırım iştahı → Enerji teknolojileri sipariş ivmesi",
    },
    {
        "source_sector": "Enerji",
        "target_sector": "Teknoloji / Enerji",
        "weight": 0.24,
        "channel": "supply_chain",
        "stress_label": "Enerji yatırım yavaşlaması → Şebeke/depolama teknoloji baskısı",
        "rally_label": "Enerji dönüşüm ivmesi → Şebeke/depolama teknoloji talebi",
    },
]


# ---------------------------------------------------------------------------
# 4. Internal Helpers
# ---------------------------------------------------------------------------

def _clamp(value: float, low: float, high: float) -> float:
    if not math.isfinite(value):
        return 0.0
    return max(low, min(high, value))


def _safe_float(value: Any, default: float = 0.0) -> float:
    if value is None:
        return default
    try:
        num = float(value)
        return num if math.isfinite(num) else default
    except (TypeError, ValueError):
        return default


def _normalize_weights() -> Dict[str, float]:
    """Computes normalized percentage weights summing to 100.0 across all 100 BIST-100 stocks."""
    raw: Dict[str, float] = {}
    for entry in BIST_100_UNIVERSE:
        ticker = entry["ticker"]
        if ticker in BIST100_BASE_WEIGHT_SCORES:
            raw[ticker] = BIST100_BASE_WEIGHT_SCORES[ticker]
        elif entry.get("bist30"):
            raw[ticker] = 1.2
        else:
            # Deterministic mild differentiation for non-BIST30 equities (~0.35 - 0.65 raw)
            px = max(1.0, _safe_float(entry.get("fallback_price"), 25.0))
            raw[ticker] = 0.36 + 0.05 * min(4.0, math.log10(px))

    total = sum(raw.values()) or 1.0
    weights = {t: round((v / total) * 100.0, 3) for t, v in raw.items()}
    # Correct rounding residual on the largest constituent so total == 100.000
    diff = round(100.0 - sum(weights.values()), 3)
    if abs(diff) > 0 and "THYAO" in weights:
        weights["THYAO"] = round(weights["THYAO"] + diff, 3)
    return weights


_NORMALIZED_WEIGHTS: Dict[str, float] = _normalize_weights()


def _extract_balance_sheet_metrics(stmt: FinancialStatement) -> Dict[str, Optional[float]]:
    """Safely extracts debt/equity, current ratio, and cash ratio from a FinancialStatement row."""
    ozkaynaklar = _safe_float(stmt.ozkaynaklar, 0.0)
    kisa_yuk = _safe_float(stmt.kisa_vadeli_yuk, 0.0)
    uzun_yuk = _safe_float(stmt.uzun_vadeli_yuk, 0.0)
    donen = _safe_float(stmt.donen_varliklar, 0.0)
    toplam_varlik = _safe_float(stmt.toplam_varliklar, 0.0)
    nakit = stmt.nakit

    # Debt / Equity
    d_to_e: Optional[float] = None
    if stmt.debt_to_equity is not None and math.isfinite(float(stmt.debt_to_equity)):
        d_to_e = float(stmt.debt_to_equity)
    elif ozkaynaklar > 0:
        d_to_e = (kisa_yuk + uzun_yuk) / ozkaynaklar

    # Current Ratio
    curr_ratio: Optional[float] = None
    if stmt.current_ratio is not None and math.isfinite(float(stmt.current_ratio)):
        curr_ratio = float(stmt.current_ratio)
    elif kisa_yuk > 0:
        curr_ratio = donen / kisa_yuk

    # Cash Ratio (nakit / toplam_varliklar; falls back to conservative liquidity proxy if nakit is NULL)
    cash_ratio: Optional[float] = None
    if nakit is not None and math.isfinite(float(nakit)) and toplam_varlik > 0:
        cash_ratio = _clamp(float(nakit) / toplam_varlik, 0.0, 0.65)
    elif curr_ratio is not None:
        cash_ratio = _clamp(0.10 + (curr_ratio - 1.0) * 0.10, 0.02, 0.35)

    return {
        "debt_to_equity": round(_clamp(d_to_e, 0.0, 12.0), 4) if d_to_e is not None else None,
        "current_ratio": round(_clamp(curr_ratio, 0.0, 10.0), 4) if curr_ratio is not None else None,
        "cash_ratio": round(cash_ratio, 4) if cash_ratio is not None else None,
    }


def _calibrate_sensitivities(
    ticker: str,
    sector: str,
    bs_metrics: Optional[Dict[str, Optional[float]]],
) -> Dict[str, float]:
    """
    Returns calibrated 4-axis sensitivities for a stock:
      1. Start from `SECTOR_SENSITIVITIES[sector]`
      2. Apply `COMPANY_SENSITIVITY_OVERRIDES[ticker]` if present
      3. If real SQLite balance sheet metrics exist (`has_full_data`), dynamically
         calibrate rate/fx/demand sensitivities using actual debt/equity, current ratio,
         and cash ratio (bounded to keep economic realism).
    """
    base = dict(SECTOR_SENSITIVITIES.get(sector, DEFAULT_SECTOR_SENSITIVITY))
    if ticker in COMPANY_SENSITIVITY_OVERRIDES:
        base.update(COMPANY_SENSITIVITY_OVERRIDES[ticker])

    fx_s = base["fx_sensitivity"]
    rate_s = base["rate_sensitivity"]
    energy_s = base["energy_sensitivity"]
    demand_s = base["demand_sensitivity"]

    if bs_metrics:
        d_to_e = bs_metrics.get("debt_to_equity")
        curr_ratio = bs_metrics.get("current_ratio")
        cash_ratio = bs_metrics.get("cash_ratio")

        # Financial institutions structurally operate with high leverage; use milder adjustment
        is_financial = sector in {"Bankacılık", "Sigorta", "Aracı Kurum / Finans"}

        if d_to_e is not None and not is_financial:
            # Neutral corporate D/E ~ 1.5; excess leverage increases interest & negative FX sensitivity
            lev_excess = _clamp((d_to_e - 1.5) / 2.5, -0.5, 1.0)
            rate_s = _clamp(rate_s - lev_excess * 0.50, -2.8, 1.8)
            if fx_s < 0:
                fx_s = _clamp(fx_s * (1.0 + max(0.0, lev_excess) * 0.18), -0.60, 0.60)

        if cash_ratio is not None:
            # Higher cash-to-assets cushions rate hikes (higher interest income / lower refinancing stress)
            cash_excess = _clamp((cash_ratio - 0.12) / 0.25, -0.4, 1.0)
            rate_s = _clamp(rate_s + cash_excess * 0.42, -2.8, 1.8)

        if curr_ratio is not None and not is_financial:
            # Low current ratio (<1.0) increases vulnerability to demand shocks; strong liquidity buffers it
            if curr_ratio < 1.0:
                demand_mult = 1.0 + _clamp((1.0 - curr_ratio) * 0.22, 0.0, 0.22)
            else:
                demand_mult = 1.0 - _clamp((curr_ratio - 1.2) * 0.06, 0.0, 0.14)
            demand_s = _clamp(demand_s * demand_mult, 0.05, 1.20)

    return {
        "fx_sensitivity": round(fx_s, 4),
        "rate_sensitivity": round(rate_s, 4),
        "energy_sensitivity": round(energy_s, 4),
        "demand_sensitivity": round(demand_s, 4),
    }


def _classify_stress_tier(total_impact_pct: float) -> str:
    if total_impact_pct <= -10.0:
        return "SEVERE_LOSS"
    if total_impact_pct <= -2.0:
        return "LOSS"
    if total_impact_pct >= 10.0:
        return "STRONG_GAIN"
    if total_impact_pct >= 2.0:
        return "GAIN"
    return "NEUTRAL"


def _classify_wave_order(
    direct_impact_pct: float,
    contagion_impact_pct: float,
    total_impact_pct: float,
) -> int:
    """
    Classifies stock crisis propagation role:
      0 = Defensive / Neutral / Opportunity (total_impact_pct > -1.5%)
      2 = Wave-2 Domino Contagion victim (contagion meaningfully drives/amplifies the drop)
      1 = Wave-1 Primary Impact victim (direct macro shock drives the drop)
    """
    if total_impact_pct > -1.5:
        return 0
    if contagion_impact_pct < -0.5 and (
        direct_impact_pct > -1.0
        or abs(contagion_impact_pct) >= 0.40 * max(abs(direct_impact_pct), 0.1)
    ):
        return 2
    return 1


def _load_universe_snapshot(db: Session) -> List[Dict[str, Any]]:
    """
    Merges all 100 BIST_100_UNIVERSE constituents with live `CompanyMetadata`,
    latest `PriceBar` fallback (if needed), and latest `FinancialStatement` per ticker.
    """
    meta_map: Dict[str, CompanyMetadata] = {
        row.ticker.upper(): row
        for row in db.query(CompanyMetadata).all()
        if row.ticker
    }

    # Fetch latest financial statement per ticker (ordered by period_end_date DESC)
    latest_stmt_map: Dict[str, FinancialStatement] = {}
    stmt_rows = (
        db.query(FinancialStatement)
        .order_by(FinancialStatement.period_end_date.desc(), FinancialStatement.id.desc())
        .all()
    )
    for row in stmt_rows:
        t = (row.ticker or "").upper()
        if t and t not in latest_stmt_map:
            latest_stmt_map[t] = row

    # Batch-fetch latest 2 price bars only for tickers present in PriceBar
    bar_rows = (
        db.query(PriceBar.ticker, PriceBar.close, PriceBar.volume, PriceBar.timestamp)
        .order_by(PriceBar.ticker.asc(), PriceBar.timestamp.desc())
        .all()
    )
    latest_bars_map: Dict[str, List[Tuple[float, float]]] = {}
    for b_ticker, b_close, b_vol, _ in bar_rows:
        t = (b_ticker or "").upper()
        if not t:
            continue
        bucket = latest_bars_map.setdefault(t, [])
        if len(bucket) < 2 and b_close is not None and float(b_close) > 0:
            bucket.append((float(b_close), _safe_float(b_vol, 0.0)))

    snapshot: List[Dict[str, Any]] = []
    for entry in BIST_100_UNIVERSE:
        ticker = entry["ticker"]
        meta = meta_map.get(ticker)
        stmt = latest_stmt_map.get(ticker)
        bars = latest_bars_map.get(ticker, [])

        price = _safe_float(entry.get("fallback_price"), 10.0)
        if price <= 0:
            price = 10.0
        daily_change_pct: Optional[float] = None
        daily_volume: Optional[float] = None
        quote_source = "REFERANS"

        has_live_meta = (
            meta is not None
            and meta.last_price is not None
            and _safe_float(meta.last_price, 0.0) > 0
            and (
                meta.quote_updated_at is not None
                or (meta.data_source or "").startswith("yfinance")
            )
        )
        if has_live_meta and meta is not None:
            price = round(_safe_float(meta.last_price, price), 2)
            if meta.daily_change_pct is not None and math.isfinite(float(meta.daily_change_pct)):
                daily_change_pct = round(float(meta.daily_change_pct), 2)
            if meta.daily_volume is not None and math.isfinite(float(meta.daily_volume)):
                daily_volume = round(float(meta.daily_volume), 2)
            quote_source = "CANLI BIST"
        elif meta is not None and meta.last_price is not None and _safe_float(meta.last_price, 0.0) > 0:
            price = round(_safe_float(meta.last_price, price), 2)

        if bars and (not has_live_meta or daily_change_pct is None):
            cur_close, cur_vol = bars[0]
            if not has_live_meta and cur_close > 0:
                price = round(cur_close, 2)
                quote_source = "CANLI BIST"
            if daily_change_pct is None and len(bars) >= 2:
                prev_close = bars[1][0]
                if prev_close > 0 and cur_close > 0:
                    daily_change_pct = round(((cur_close - prev_close) / prev_close) * 100.0, 2)
            if daily_volume is None and cur_vol > 0:
                daily_volume = round(cur_vol, 2)

        has_full_data = stmt is not None
        bs_metrics = _extract_balance_sheet_metrics(stmt) if stmt is not None else None

        snapshot.append(
            {
                "ticker": ticker,
                "name": entry["name"],
                "sector": entry["sector"],
                "bist30": bool(entry["bist30"]),
                "weight": _NORMALIZED_WEIGHTS.get(ticker, 0.5),
                "price": price,
                "daily_change_pct": daily_change_pct,
                "daily_volume": daily_volume,
                "quote_source": quote_source,
                "has_full_data": has_full_data,
                "bs_metrics": bs_metrics,
            }
        )

    return snapshot


# ---------------------------------------------------------------------------
# 5. Public Engine API
# ---------------------------------------------------------------------------

def get_domino_presets() -> List[Dict[str, Any]]:
    """Returns a copy of the 5 pre-configured macro crisis / rally presets."""
    return [dict(p) for p in DOMINO_PRESETS]


def simulate_domino_shock(
    fx_shock_pct: float = 0.0,
    interest_shock_bps: float = 0.0,
    energy_shock_pct: float = 0.0,
    demand_shock_pct: float = 0.0,
    scenario_name: Optional[str] = None,
    db: Optional[Session] = None,
) -> Dict[str, Any]:
    """
    Executes the 2-wave BIST-100 macro shock and cross-sector domino contagion
    simulation across all 100 BIST-100 companies.
    """
    fx = _clamp(_safe_float(fx_shock_pct, 0.0), *SHOCK_BOUNDS["fx_shock_pct"])
    rate_bps = _clamp(_safe_float(interest_shock_bps, 0.0), *SHOCK_BOUNDS["interest_shock_bps"])
    energy = _clamp(_safe_float(energy_shock_pct, 0.0), *SHOCK_BOUNDS["energy_shock_pct"])
    demand = _clamp(_safe_float(demand_shock_pct, 0.0), *SHOCK_BOUNDS["demand_shock_pct"])

    is_zero_shock = (fx == 0.0 and rate_bps == 0.0 and energy == 0.0 and demand == 0.0)
    rate_units = rate_bps / 100.0  # per +100 bps

    resolved_scenario_name = scenario_name
    if not resolved_scenario_name:
        resolved_scenario_name = "Baz Senaryo (Şok Yok)" if is_zero_shock else "Özel Makro Şok"
    elif resolved_scenario_name in DOMINO_PRESETS_BY_ID:
        resolved_scenario_name = DOMINO_PRESETS_BY_ID[resolved_scenario_name]["name"]

    own_session = db is None
    session = db if db is not None else db_module.SessionLocal()
    try:
        universe = _load_universe_snapshot(session)
    finally:
        if own_session:
            session.close()

    # -----------------------------------------------------------------------
    # Wave 1: Direct Macro Shock per Stock
    # -----------------------------------------------------------------------
    wave1_records: List[Dict[str, Any]] = []
    sector_w1_weighted_sum: Dict[str, float] = {}
    sector_w1_energy_weighted_sum: Dict[str, float] = {}
    sector_weight_sum: Dict[str, float] = {}

    for item in universe:
        sens = _calibrate_sensitivities(item["ticker"], item["sector"], item["bs_metrics"])

        if is_zero_shock:
            fx_eff = 0.0
            rate_eff = 0.0
            energy_eff = 0.0
            demand_eff = 0.0
            direct_impact = 0.0
        else:
            fx_eff = _clamp(fx * sens["fx_sensitivity"], -55.0, 55.0)
            rate_eff = _clamp(rate_units * sens["rate_sensitivity"], -55.0, 55.0)
            energy_eff = _clamp(energy * sens["energy_sensitivity"], -55.0, 55.0)
            demand_eff = _clamp(demand * sens["demand_sensitivity"], -55.0, 55.0)
            direct_impact = _clamp(fx_eff + rate_eff + energy_eff + demand_eff, -65.0, 65.0)

        sec = item["sector"]
        w = item["weight"]
        sector_w1_weighted_sum[sec] = sector_w1_weighted_sum.get(sec, 0.0) + direct_impact * w
        sector_w1_energy_weighted_sum[sec] = sector_w1_energy_weighted_sum.get(sec, 0.0) + energy_eff * w
        sector_weight_sum[sec] = sector_weight_sum.get(sec, 0.0) + w

        wave1_records.append(
            {
                **item,
                "sensitivities": sens,
                "fx_effect": fx_eff,
                "rate_effect": rate_eff,
                "energy_effect": energy_eff,
                "demand_effect": demand_eff,
                "direct_impact_pct": direct_impact,
            }
        )

    sector_w1_avg: Dict[str, float] = {
        sec: (sector_w1_weighted_sum[sec] / sector_weight_sum[sec]) if sector_weight_sum[sec] > 0 else 0.0
        for sec in sector_weight_sum
    }
    sector_w1_energy_avg: Dict[str, float] = {
        sec: (sector_w1_energy_weighted_sum[sec] / sector_weight_sum[sec]) if sector_weight_sum[sec] > 0 else 0.0
        for sec in sector_weight_sum
    }

    # -----------------------------------------------------------------------
    # Wave 2: Cross-Sector Domino Contagion
    # -----------------------------------------------------------------------
    sector_contagion_inflow: Dict[str, float] = {sec: 0.0 for sec in sector_weight_sum}
    active_links: List[Dict[str, Any]] = []

    if not is_zero_shock:
        for edge in CONTAGION_MATRIX:
            src = edge["source_sector"]
            tgt = edge["target_sector"]
            coeff = float(edge["weight"])
            channel = edge["channel"]

            if src not in sector_w1_avg or tgt not in sector_contagion_inflow:
                continue

            if channel == "cost_push":
                # Energy price surge -> source energy windfall transmits negative cost-push to downstream
                src_energy = sector_w1_energy_avg.get(src, 0.0)
                if abs(src_energy) < 0.05:
                    continue
                asymmetry = 1.0 if src_energy > 0 else 0.65
                transmitted = -src_energy * coeff * asymmetry
            else:
                src_impact = sector_w1_avg.get(src, 0.0)
                if abs(src_impact) < 0.05:
                    continue
                # Downside contagion is stronger than upside spillover
                asymmetry = 1.0 if src_impact < 0 else 0.60
                transmitted = src_impact * coeff * asymmetry

            transmitted = _clamp(transmitted, -20.0, 20.0)
            sector_contagion_inflow[tgt] += transmitted

            intensity = abs(transmitted)
            if intensity >= 0.35:
                active_links.append(
                    {
                        "source_sector": src,
                        "target_sector": tgt,
                        "intensity": round(intensity, 2),
                        "impact_pct": round(transmitted, 2),
                        "channel": channel,
                        "label": edge["stress_label"] if transmitted < 0 else edge["rally_label"],
                    }
                )

    # Cap total per-sector contagion to realistic bounds
    for sec in sector_contagion_inflow:
        sector_contagion_inflow[sec] = _clamp(sector_contagion_inflow[sec], -25.0, 25.0)

    active_links.sort(key=lambda x: (-x["intensity"], x["source_sector"], x["target_sector"]))
    contagion_links = active_links[:18]

    # -----------------------------------------------------------------------
    # Combine Wave 1 + Wave 2 per Stock
    # -----------------------------------------------------------------------
    stocks: List[Dict[str, Any]] = []
    sector_buckets: Dict[str, List[Dict[str, Any]]] = {}

    total_weight = 0.0
    weighted_total_impact = 0.0
    weighted_direct_impact = 0.0
    weighted_contagion_impact = 0.0

    for rec in wave1_records:
        sec = rec["sector"]
        direct = 0.0 if is_zero_shock else round(rec["direct_impact_pct"], 2)

        if is_zero_shock:
            contagion = 0.0
            total_impact = 0.0
        else:
            # Mild stock-level contagion scaling: higher leverage / smaller resilience absorbs slightly more contagion
            sec_contagion = sector_contagion_inflow.get(sec, 0.0)
            stock_contagion_mult = 1.0
            bs = rec.get("bs_metrics")
            if bs and bs.get("debt_to_equity") is not None and sec not in {"Bankacılık", "Sigorta"}:
                lev_adj = _clamp((float(bs["debt_to_equity"]) - 1.5) * 0.06, -0.15, 0.25)
                stock_contagion_mult = 1.0 + (lev_adj if sec_contagion < 0 else -lev_adj * 0.5)
            contagion = round(_clamp(sec_contagion * stock_contagion_mult, -28.0, 28.0), 2)
            total_impact = round(_clamp(direct + contagion, -80.0, 80.0), 2)

        # Normalize signed -0.0 to 0.0 cleanly
        direct = 0.0 if direct == 0.0 else direct
        contagion = 0.0 if contagion == 0.0 else contagion
        total_impact = 0.0 if total_impact == 0.0 else total_impact

        fx_b = 0.0 if is_zero_shock else round(rec["fx_effect"], 2)
        rate_b = 0.0 if is_zero_shock else round(rec["rate_effect"], 2)
        energy_b = 0.0 if is_zero_shock else round(rec["energy_effect"], 2)
        demand_b = 0.0 if is_zero_shock else round(rec["demand_effect"], 2)

        wave_order = 0 if is_zero_shock else _classify_wave_order(direct, contagion, total_impact)
        stress_tier = _classify_stress_tier(total_impact)

        stock_out: Dict[str, Any] = {
            "ticker": rec["ticker"],
            "name": rec["name"],
            "sector": sec,
            "bist30": rec["bist30"],
            "weight": rec["weight"],
            "price": rec["price"],
            "daily_change_pct": rec["daily_change_pct"],
            "daily_volume": rec["daily_volume"],
            "quote_source": rec["quote_source"],
            "has_full_data": rec["has_full_data"],
            "direct_impact_pct": direct,
            "contagion_impact_pct": contagion,
            "total_impact_pct": total_impact,
            "breakdown": {
                "fx": 0.0 if fx_b == 0.0 else fx_b,
                "rate": 0.0 if rate_b == 0.0 else rate_b,
                "energy": 0.0 if energy_b == 0.0 else energy_b,
                "demand": 0.0 if demand_b == 0.0 else demand_b,
            },
            "wave_order": wave_order,
            "stress_tier": stress_tier,
        }
        stocks.append(stock_out)
        sector_buckets.setdefault(sec, []).append(stock_out)

        w = rec["weight"]
        total_weight += w
        weighted_total_impact += total_impact * w
        weighted_direct_impact += direct * w
        weighted_contagion_impact += contagion * w

    # -----------------------------------------------------------------------
    # Sector Summaries
    # -----------------------------------------------------------------------
    sectors: List[Dict[str, Any]] = []
    for sec, members in sector_buckets.items():
        sec_w = sum(m["weight"] for m in members)
        if sec_w > 0:
            avg_imp = sum(m["total_impact_pct"] * m["weight"] for m in members) / sec_w
            avg_dir = sum(m["direct_impact_pct"] * m["weight"] for m in members) / sec_w
            avg_ctg = sum(m["contagion_impact_pct"] * m["weight"] for m in members) / sec_w
        else:
            avg_imp = sum(m["total_impact_pct"] for m in members) / len(members)
            avg_dir = sum(m["direct_impact_pct"] for m in members) / len(members)
            avg_ctg = sum(m["contagion_impact_pct"] for m in members) / len(members)

        worst_stock = min(members, key=lambda m: (m["total_impact_pct"], m["ticker"]))
        best_stock = max(members, key=lambda m: (m["total_impact_pct"], -ord(m["ticker"][0])))

        avg_imp_r = round(avg_imp, 2)
        avg_dir_r = round(avg_dir, 2)
        avg_ctg_r = round(avg_ctg, 2)
        sectors.append(
            {
                "sector": sec,
                "company_count": len(members),
                "avg_impact_pct": 0.0 if avg_imp_r == 0.0 else avg_imp_r,
                "avg_direct_impact_pct": 0.0 if avg_dir_r == 0.0 else avg_dir_r,
                "avg_contagion_impact_pct": 0.0 if avg_ctg_r == 0.0 else avg_ctg_r,
                "total_weight": round(sec_w, 3),
                "worst_ticker": worst_stock["ticker"],
                "best_ticker": best_stock["ticker"],
            }
        )

    sectors.sort(key=lambda s: (s["avg_impact_pct"], -s["total_weight"], s["sector"]))

    # -----------------------------------------------------------------------
    # Index & Crisis Summary
    # -----------------------------------------------------------------------
    index_impact = round(weighted_total_impact / total_weight, 2) if total_weight > 0 else 0.0
    direct_index_impact = round(weighted_direct_impact / total_weight, 2) if total_weight > 0 else 0.0
    contagion_index_impact = round(weighted_contagion_impact / total_weight, 2) if total_weight > 0 else 0.0

    winners_count = sum(1 for s in stocks if s["stress_tier"] in {"GAIN", "STRONG_GAIN"})
    losers_count = sum(1 for s in stocks if s["stress_tier"] in {"LOSS", "SEVERE_LOSS"})
    neutral_count = sum(1 for s in stocks if s["stress_tier"] == "NEUTRAL")
    affected_count = winners_count + losers_count

    sorted_by_loss = sorted(stocks, key=lambda s: (s["total_impact_pct"], s["ticker"]))
    sorted_by_gain = sorted(stocks, key=lambda s: (-s["total_impact_pct"], s["ticker"]))

    def _compact_stock(s: Dict[str, Any]) -> Dict[str, Any]:
        return {
            "ticker": s["ticker"],
            "name": s["name"],
            "sector": s["sector"],
            "total_impact_pct": s["total_impact_pct"],
            "direct_impact_pct": s["direct_impact_pct"],
            "contagion_impact_pct": s["contagion_impact_pct"],
            "stress_tier": s["stress_tier"],
        }

    most_impacted = sectors[0] if sectors else None
    if sectors and most_impacted and most_impacted["avg_impact_pct"] >= 0 and not is_zero_shock:
        # In an all-positive rally, highlight the largest-magnitude sector
        most_impacted = max(sectors, key=lambda s: abs(s["avg_impact_pct"]))
    strongest_sector = max(sectors, key=lambda s: (s["avg_impact_pct"], s["total_weight"])) if sectors else None

    summary: Dict[str, Any] = {
        "index_impact_pct": 0.0 if index_impact == 0.0 else index_impact,
        "direct_index_impact_pct": 0.0 if direct_index_impact == 0.0 else direct_index_impact,
        "contagion_index_impact_pct": 0.0 if contagion_index_impact == 0.0 else contagion_index_impact,
        "total_companies": len(stocks),
        "affected_count": affected_count,
        "winners_count": winners_count,
        "losers_count": losers_count,
        "neutral_count": neutral_count,
        "severe_loss_count": sum(1 for s in stocks if s["stress_tier"] == "SEVERE_LOSS"),
        "strong_gain_count": sum(1 for s in stocks if s["stress_tier"] == "STRONG_GAIN"),
        "wave1_count": sum(1 for s in stocks if s["wave_order"] == 1),
        "wave2_count": sum(1 for s in stocks if s["wave_order"] == 2),
        "defensive_count": sum(1 for s in stocks if s["wave_order"] == 0),
        "top_losers": [_compact_stock(s) for s in sorted_by_loss[:3]],
        "top_winners": [_compact_stock(s) for s in sorted_by_gain[:3]],
        "most_impacted_sector": (
            {
                "sector": most_impacted["sector"],
                "avg_impact_pct": most_impacted["avg_impact_pct"],
                "company_count": most_impacted["company_count"],
                "total_weight": most_impacted["total_weight"],
            }
            if most_impacted
            else None
        ),
        "strongest_sector": (
            {
                "sector": strongest_sector["sector"],
                "avg_impact_pct": strongest_sector["avg_impact_pct"],
                "company_count": strongest_sector["company_count"],
                "total_weight": strongest_sector["total_weight"],
            }
            if strongest_sector
            else None
        ),
    }

    return {
        "scenario_name": resolved_scenario_name,
        "shocks": {
            "fx_shock_pct": round(fx, 2),
            "interest_shock_bps": round(rate_bps, 2),
            "energy_shock_pct": round(energy, 2),
            "demand_shock_pct": round(demand, 2),
        },
        "universe_count": len(stocks),
        "full_data_count": sum(1 for s in stocks if s["has_full_data"]),
        "live_quotes_count": sum(1 for s in stocks if s["quote_source"] == "CANLI BIST"),
        "summary": summary,
        "sectors": sectors,
        "contagion_links": contagion_links,
        "stocks": stocks,
    }
