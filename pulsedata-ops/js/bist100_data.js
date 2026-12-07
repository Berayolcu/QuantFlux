/**
 * QuantFlux BIST-100 Master Universe (Frontend Offline / Standalone Directory)
 * Mirrors backend/bist100_universe.py (exact 100 BIST-100 equities, 30 BIST-30).
 */
(function (global) {
    'use strict';

    const QUANTFLUX_BIST100 = [
    {
        "ticker": "THYAO",
        "name": "Türk Hava Yolları A.O.",
        "sector": "Havacılık",
        "bist30": true,
        "fallback_price": 309.75
    },
    {
        "ticker": "PGSUS",
        "name": "Pegasus Hava Taşımacılığı A.Ş.",
        "sector": "Havacılık",
        "bist30": true,
        "fallback_price": 248.5
    },
    {
        "ticker": "KCHOL",
        "name": "Koç Holding A.Ş.",
        "sector": "Holding",
        "bist30": true,
        "fallback_price": 228.0
    },
    {
        "ticker": "AGHOL",
        "name": "AG Anadolu Grubu Holding A.Ş.",
        "sector": "Holding",
        "bist30": true,
        "fallback_price": 342.25
    },
    {
        "ticker": "ASELS",
        "name": "Aselsan Elektronik Sanayi ve Ticaret A.Ş.",
        "sector": "Savunma / Teknoloji",
        "bist30": true,
        "fallback_price": 74.5
    },
    {
        "ticker": "TUPRS",
        "name": "Tüpraş - Türkiye Petrol Rafinerileri A.Ş.",
        "sector": "Petrol / Kimya",
        "bist30": true,
        "fallback_price": 172.5
    },
    {
        "ticker": "BIMAS",
        "name": "BİM Birleşik Mağazalar A.Ş.",
        "sector": "Perakende",
        "bist30": true,
        "fallback_price": 485.0
    },
    {
        "ticker": "EREGL",
        "name": "Ereğli Demir ve Çelik Fabrikaları T.A.Ş.",
        "sector": "Demir Çelik",
        "bist30": true,
        "fallback_price": 52.8
    },
    {
        "ticker": "SISE",
        "name": "Türkiye Şişe ve Cam Fabrikaları A.Ş.",
        "sector": "Cam / Sanayi",
        "bist30": true,
        "fallback_price": 44.6
    },
    {
        "ticker": "FROTO",
        "name": "Ford Otomotiv Sanayi A.Ş.",
        "sector": "Otomotiv",
        "bist30": true,
        "fallback_price": 1065.0
    },
    {
        "ticker": "GARAN",
        "name": "Türkiye Garanti Bankası A.Ş.",
        "sector": "Bankacılık",
        "bist30": true,
        "fallback_price": 124.8
    },
    {
        "ticker": "AKBNK",
        "name": "Akbank T.A.Ş.",
        "sector": "Bankacılık",
        "bist30": true,
        "fallback_price": 62.4
    },
    {
        "ticker": "ISCTR",
        "name": "Türkiye İş Bankası A.Ş.",
        "sector": "Bankacılık",
        "bist30": true,
        "fallback_price": 14.25
    },
    {
        "ticker": "YKBNK",
        "name": "Yapı ve Kredi Bankası A.Ş.",
        "sector": "Bankacılık",
        "bist30": true,
        "fallback_price": 31.8
    },
    {
        "ticker": "SAHOL",
        "name": "Hacı Ömer Sabancı Holding A.Ş.",
        "sector": "Holding",
        "bist30": true,
        "fallback_price": 98.5
    },
    {
        "ticker": "TCELL",
        "name": "Turkcell İletişim Hizmetleri A.Ş.",
        "sector": "Telekomünikasyon",
        "bist30": true,
        "fallback_price": 102.3
    },
    {
        "ticker": "TTKOM",
        "name": "Türk Telekomünikasyon A.Ş.",
        "sector": "Telekomünikasyon",
        "bist30": true,
        "fallback_price": 48.9
    },
    {
        "ticker": "SASA",
        "name": "SASA Polyester Sanayi A.Ş.",
        "sector": "Kimya / Polyester",
        "bist30": true,
        "fallback_price": 4.45
    },
    {
        "ticker": "HEKTS",
        "name": "Hektaş Ticaret T.A.Ş.",
        "sector": "Kimya / Tarım",
        "bist30": true,
        "fallback_price": 4.15
    },
    {
        "ticker": "ENKAI",
        "name": "Enka İnşaat ve Sanayi A.Ş.",
        "sector": "İnşaat / Enerji",
        "bist30": true,
        "fallback_price": 53.2
    },
    {
        "ticker": "MGROS",
        "name": "Migros Ticaret A.Ş.",
        "sector": "Perakende",
        "bist30": true,
        "fallback_price": 518.0
    },
    {
        "ticker": "TOASO",
        "name": "Tofaş Türk Otomobil Fabrikası A.Ş.",
        "sector": "Otomotiv",
        "bist30": true,
        "fallback_price": 236.5
    },
    {
        "ticker": "PETKM",
        "name": "Petkim Petrokimya Holding A.Ş.",
        "sector": "Petrol / Kimya",
        "bist30": true,
        "fallback_price": 21.6
    },
    {
        "ticker": "KOZAL",
        "name": "Koza Altın İşletmeleri A.Ş.",
        "sector": "Madencilik",
        "bist30": true,
        "fallback_price": 24.3
    },
    {
        "ticker": "KRDMD",
        "name": "Kardemir Karabük Demir Çelik Sanayi ve Ticaret A.Ş.",
        "sector": "Demir Çelik",
        "bist30": true,
        "fallback_price": 27.9
    },
    {
        "ticker": "ULKER",
        "name": "Ülker Bisküvi Sanayi A.Ş.",
        "sector": "Gıda",
        "bist30": true,
        "fallback_price": 134.2
    },
    {
        "ticker": "AEFES",
        "name": "Anadolu Efes Biracılık ve Malt Sanayii A.Ş.",
        "sector": "İçecek",
        "bist30": true,
        "fallback_price": 221.4
    },
    {
        "ticker": "ASTOR",
        "name": "Astor Enerji A.Ş.",
        "sector": "Enerji",
        "bist30": true,
        "fallback_price": 106.8
    },
    {
        "ticker": "EKGYO",
        "name": "Emlak Konut Gayrimenkul Yatırım Ortaklığı A.Ş.",
        "sector": "GYO",
        "bist30": true,
        "fallback_price": 12.85
    },
    {
        "ticker": "ALARK",
        "name": "Alarko Holding A.Ş.",
        "sector": "Holding",
        "bist30": true,
        "fallback_price": 97.4
    },
    {
        "ticker": "BERA",
        "name": "Bera Holding A.Ş.",
        "sector": "Holding",
        "bist30": false,
        "fallback_price": 21.8
    },
    {
        "ticker": "ARCLK",
        "name": "Arçelik A.Ş.",
        "sector": "Dayanıklı Tüketim",
        "bist30": false,
        "fallback_price": 149.5
    },
    {
        "ticker": "DOAS",
        "name": "Doğuş Otomotiv Servis ve Ticaret A.Ş.",
        "sector": "Otomotiv",
        "bist30": false,
        "fallback_price": 224.0
    },
    {
        "ticker": "CCOLA",
        "name": "Coca-Cola İçecek A.Ş.",
        "sector": "İçecek",
        "bist30": false,
        "fallback_price": 59.8
    },
    {
        "ticker": "KONTR",
        "name": "Kontrolmatik Teknoloji Enerji ve Mühendislik A.Ş.",
        "sector": "Teknoloji / Enerji",
        "bist30": false,
        "fallback_price": 46.7
    },
    {
        "ticker": "MIATK",
        "name": "Mia Teknoloji A.Ş.",
        "sector": "Teknoloji",
        "bist30": false,
        "fallback_price": 41.2
    },
    {
        "ticker": "GUBRF",
        "name": "Gübre Fabrikaları T.A.Ş.",
        "sector": "Kimya / Tarım",
        "bist30": false,
        "fallback_price": 212.5
    },
    {
        "ticker": "OYAKC",
        "name": "Oyak Çimento Fabrikaları A.Ş.",
        "sector": "Çimento",
        "bist30": false,
        "fallback_price": 68.4
    },
    {
        "ticker": "VESTL",
        "name": "Vestel Elektronik Sanayi ve Ticaret A.Ş.",
        "sector": "Dayanıklı Tüketim",
        "bist30": false,
        "fallback_price": 71.9
    },
    {
        "ticker": "BRSAN",
        "name": "Borusan Birleşik Boru Fabrikaları Sanayi ve Ticaret A.Ş.",
        "sector": "Metal / Sanayi",
        "bist30": false,
        "fallback_price": 418.0
    },
    {
        "ticker": "TAVHL",
        "name": "TAV Havalimanları Holding A.Ş.",
        "sector": "Havacılık",
        "bist30": false,
        "fallback_price": 274.5
    },
    {
        "ticker": "TTRAK",
        "name": "Türk Traktör ve Ziraat Makineleri A.Ş.",
        "sector": "Otomotiv",
        "bist30": false,
        "fallback_price": 765.0
    },
    {
        "ticker": "CIMSA",
        "name": "Çimsa Çimento Sanayi ve Ticaret A.Ş.",
        "sector": "Çimento",
        "bist30": false,
        "fallback_price": 39.4
    },
    {
        "ticker": "SOKM",
        "name": "Şok Marketler Ticaret A.Ş.",
        "sector": "Perakende",
        "bist30": false,
        "fallback_price": 46.8
    },
    {
        "ticker": "MAVI",
        "name": "Mavi Giyim Sanayi ve Ticaret A.Ş.",
        "sector": "Perakende / Tekstil",
        "bist30": false,
        "fallback_price": 86.2
    },
    {
        "ticker": "OTKAR",
        "name": "Otokar Otomotiv ve Savunma Sanayi A.Ş.",
        "sector": "Otomotiv / Savunma",
        "bist30": false,
        "fallback_price": 482.0
    },
    {
        "ticker": "HALKB",
        "name": "Türkiye Halk Bankası A.Ş.",
        "sector": "Bankacılık",
        "bist30": false,
        "fallback_price": 17.45
    },
    {
        "ticker": "VAKBN",
        "name": "Türkiye Vakıflar Bankası T.A.O.",
        "sector": "Bankacılık",
        "bist30": false,
        "fallback_price": 23.6
    },
    {
        "ticker": "TSKB",
        "name": "Türkiye Sınai Kalkınma Bankası A.Ş.",
        "sector": "Bankacılık",
        "bist30": false,
        "fallback_price": 12.9
    },
    {
        "ticker": "ISMEN",
        "name": "İş Yatırım Menkul Değerler A.Ş.",
        "sector": "Aracı Kurum / Finans",
        "bist30": false,
        "fallback_price": 43.7
    },
    {
        "ticker": "AKSEN",
        "name": "Aksa Enerji Üretim A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 38.6
    },
    {
        "ticker": "ENJSA",
        "name": "Enerjisa Enerji A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 61.5
    },
    {
        "ticker": "ODAS",
        "name": "Odaş Elektrik Üretim Sanayi Ticaret A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 6.85
    },
    {
        "ticker": "ZOREN",
        "name": "Zorlu Enerji Elektrik Üretim A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 4.92
    },
    {
        "ticker": "SMRTG",
        "name": "Smart Güneş Enerjisi Teknolojileri Ar-Ge Üretim Sanayi ve Ticaret A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 43.4
    },
    {
        "ticker": "GESAN",
        "name": "Girişim Elektrik Sanayi Taahhüt ve Ticaret A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 49.8
    },
    {
        "ticker": "CWENE",
        "name": "CW Enerji Mühendislik Ticaret ve Sanayi A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 216.0
    },
    {
        "ticker": "EUPWR",
        "name": "Europower Enerji ve Otomasyon Teknolojileri Sanayi Ticaret A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 94.5
    },
    {
        "ticker": "ALFAS",
        "name": "Alfa Solar Enerji Sanayi ve Ticaret A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 66.2
    },
    {
        "ticker": "CANTE",
        "name": "Çan2 Termik A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 1.85
    },
    {
        "ticker": "YEOTK",
        "name": "Yeo Teknoloji Enerji ve Endüstri A.Ş.",
        "sector": "Enerji / Teknoloji",
        "bist30": false,
        "fallback_price": 182.4
    },
    {
        "ticker": "GWIND",
        "name": "Galata Wind Enerji A.Ş.",
        "sector": "Enerji",
        "bist30": false,
        "fallback_price": 30.9
    },
    {
        "ticker": "AKSA",
        "name": "Aksa Akrilik Kimya Sanayii A.Ş.",
        "sector": "Kimya",
        "bist30": false,
        "fallback_price": 10.65
    },
    {
        "ticker": "AKCNS",
        "name": "Akçansa Çimento Sanayi ve Ticaret A.Ş.",
        "sector": "Çimento",
        "bist30": false,
        "fallback_price": 154.0
    },
    {
        "ticker": "BTCIM",
        "name": "Batıçim Batı Anadolu Çimento Sanayii A.Ş.",
        "sector": "Çimento",
        "bist30": false,
        "fallback_price": 168.5
    },
    {
        "ticker": "BSOKE",
        "name": "Batısöke Söke Çimento Sanayii T.A.Ş.",
        "sector": "Çimento",
        "bist30": false,
        "fallback_price": 54.3
    },
    {
        "ticker": "GOLTS",
        "name": "Göltaş Göller Bölgesi Çimento Sanayi ve Ticaret A.Ş.",
        "sector": "Çimento",
        "bist30": false,
        "fallback_price": 412.0
    },
    {
        "ticker": "KOZAA",
        "name": "Koza Anadolu Metal Madencilik İşletmeleri A.Ş.",
        "sector": "Madencilik",
        "bist30": false,
        "fallback_price": 69.8
    },
    {
        "ticker": "IPEKE",
        "name": "İpek Doğal Enerji Kaynakları Araştırma ve Üretim A.Ş.",
        "sector": "Madencilik / Enerji",
        "bist30": false,
        "fallback_price": 45.6
    },
    {
        "ticker": "ISGYO",
        "name": "İş Gayrimenkul Yatırım Ortaklığı A.Ş.",
        "sector": "GYO",
        "bist30": false,
        "fallback_price": 17.85
    },
    {
        "ticker": "TRGYO",
        "name": "Torunlar Gayrimenkul Yatırım Ortaklığı A.Ş.",
        "sector": "GYO",
        "bist30": false,
        "fallback_price": 54.9
    },
    {
        "ticker": "SNGYO",
        "name": "Sinpaş Gayrimenkul Yatırım Ortaklığı A.Ş.",
        "sector": "GYO",
        "bist30": false,
        "fallback_price": 5.4
    },
    {
        "ticker": "ALGYO",
        "name": "Alarko Gayrimenkul Yatırım Ortaklığı A.Ş.",
        "sector": "GYO",
        "bist30": false,
        "fallback_price": 32.1
    },
    {
        "ticker": "DOHOL",
        "name": "Doğan Şirketler Grubu Holding A.Ş.",
        "sector": "Holding",
        "bist30": false,
        "fallback_price": 15.6
    },
    {
        "ticker": "TKFEN",
        "name": "Tekfen Holding A.Ş.",
        "sector": "Holding",
        "bist30": false,
        "fallback_price": 66.8
    },
    {
        "ticker": "NTHOL",
        "name": "Net Holding A.Ş.",
        "sector": "Holding",
        "bist30": false,
        "fallback_price": 43.2
    },
    {
        "ticker": "ECZYT",
        "name": "Eczacıbaşı Yatırım Holding Ortaklığı A.Ş.",
        "sector": "Holding",
        "bist30": false,
        "fallback_price": 218.5
    },
    {
        "ticker": "ECILC",
        "name": "EİS Eczacıbaşı İlaç, Sınai ve Finansal Yatırımlar Sanayi ve Ticaret A.Ş.",
        "sector": "Sağlık / İlaç",
        "bist30": false,
        "fallback_price": 47.4
    },
    {
        "ticker": "MPARK",
        "name": "MLP Sağlık Hizmetleri A.Ş.",
        "sector": "Sağlık",
        "bist30": false,
        "fallback_price": 368.0
    },
    {
        "ticker": "SELEC",
        "name": "Selçuk Ecza Deposu Ticaret ve Sanayi A.Ş.",
        "sector": "Sağlık",
        "bist30": false,
        "fallback_price": 64.5
    },
    {
        "ticker": "GENIL",
        "name": "Gen İlaç ve Sağlık Ürünleri Sanayi ve Ticaret A.Ş.",
        "sector": "Sağlık / İlaç",
        "bist30": false,
        "fallback_price": 98.2
    },
    {
        "ticker": "LOGO",
        "name": "Logo Yazılım Sanayi ve Ticaret A.Ş.",
        "sector": "Teknoloji",
        "bist30": false,
        "fallback_price": 112.4
    },
    {
        "ticker": "REEDR",
        "name": "Reeder Teknoloji Sanayi ve Ticaret A.Ş.",
        "sector": "Teknoloji",
        "bist30": false,
        "fallback_price": 22.9
    },
    {
        "ticker": "SDTTR",
        "name": "SDT Uzay ve Savunma Teknolojileri A.Ş.",
        "sector": "Savunma / Teknoloji",
        "bist30": false,
        "fallback_price": 244.0
    },
    {
        "ticker": "VESBE",
        "name": "Vestel Beyaz Eşya Sanayi ve Ticaret A.Ş.",
        "sector": "Dayanıklı Tüketim",
        "bist30": false,
        "fallback_price": 18.95
    },
    {
        "ticker": "BRYAT",
        "name": "Borusan Yatırım ve Pazarlama A.Ş.",
        "sector": "Holding",
        "bist30": false,
        "fallback_price": 2050.0
    },
    {
        "ticker": "TURSG",
        "name": "Türkiye Sigorta A.Ş.",
        "sector": "Sigorta",
        "bist30": false,
        "fallback_price": 14.8
    },
    {
        "ticker": "ANSGR",
        "name": "Anadolu Anonim Türk Sigorta Şirketi",
        "sector": "Sigorta",
        "bist30": false,
        "fallback_price": 98.7
    },
    {
        "ticker": "AKGRT",
        "name": "Aksigorta A.Ş.",
        "sector": "Sigorta",
        "bist30": false,
        "fallback_price": 7.65
    },
    {
        "ticker": "AGESA",
        "name": "AgeSA Hayat ve Emeklilik A.Ş.",
        "sector": "Sigorta",
        "bist30": false,
        "fallback_price": 134.5
    },
    {
        "ticker": "SKBNK",
        "name": "Şekerbank T.A.Ş.",
        "sector": "Bankacılık",
        "bist30": false,
        "fallback_price": 4.88
    },
    {
        "ticker": "ALBRK",
        "name": "Albaraka Türk Katılım Bankası A.Ş.",
        "sector": "Bankacılık",
        "bist30": false,
        "fallback_price": 6.42
    },
    {
        "ticker": "KCAER",
        "name": "Kocaer Çelik Sanayi ve Ticaret A.Ş.",
        "sector": "Demir Çelik",
        "bist30": false,
        "fallback_price": 42.1
    },
    {
        "ticker": "ISDMR",
        "name": "İskenderun Demir ve Çelik A.Ş.",
        "sector": "Demir Çelik",
        "bist30": false,
        "fallback_price": 38.75
    },
    {
        "ticker": "KARSN",
        "name": "Karsan Otomotiv Sanayii ve Ticaret A.Ş.",
        "sector": "Otomotiv",
        "bist30": false,
        "fallback_price": 14.35
    },
    {
        "ticker": "TMSN",
        "name": "Tümosan Motor ve Traktör Sanayi A.Ş.",
        "sector": "Otomotiv",
        "bist30": false,
        "fallback_price": 116.8
    },
    {
        "ticker": "CLEBI",
        "name": "Çelebi Hava Servisi A.Ş.",
        "sector": "Havacılık",
        "bist30": false,
        "fallback_price": 2180.0
    },
    {
        "ticker": "TABGD",
        "name": "TAB Gıda Sanayi ve Ticaret A.Ş.",
        "sector": "Gıda / Perakende",
        "bist30": false,
        "fallback_price": 156.4
    },
    {
        "ticker": "EGEEN",
        "name": "Ege Endüstri ve Ticaret A.Ş.",
        "sector": "Otomotiv Yan Sanayi",
        "bist30": false,
        "fallback_price": 11450.0
    },
    {
        "ticker": "TKNSA",
        "name": "Teknosa İç ve Dış Ticaret A.Ş.",
        "sector": "Perakende / Teknoloji",
        "bist30": false,
        "fallback_price": 31.4
    }
];

    const BIST100_BY_TICKER = Object.create(null);
    for (let i = 0; i < QUANTFLUX_BIST100.length; i += 1) {
        const entry = QUANTFLUX_BIST100[i];
        BIST100_BY_TICKER[entry.ticker] = entry;
    }

    function normalizeBistTicker(raw) {
        if (!raw) return '';
        let clean = String(raw).trim().toUpperCase();
        if (clean.endsWith('.IS')) {
            clean = clean.slice(0, -3);
        }
        if (clean.startsWith('^')) {
            clean = clean.slice(1);
        }
        return clean;
    }

    function getBist100Universe() {
        return QUANTFLUX_BIST100;
    }

    function findBist100Meta(ticker) {
        const clean = normalizeBistTicker(ticker);
        if (!clean) return null;
        return BIST100_BY_TICKER[clean] || null;
    }

    global.QUANTFLUX_BIST100 = QUANTFLUX_BIST100;
    global.getBist100Universe = getBist100Universe;
    global.findBist100Meta = findBist100Meta;

    if (typeof module !== 'undefined' && module.exports) {
        module.exports = {
            QUANTFLUX_BIST100,
            getBist100Universe,
            findBist100Meta,
        };
    }
})(typeof window !== 'undefined' ? window : globalThis);
