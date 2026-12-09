"""Vocabulary for synthetic invoices: name parts, places, banks and line-item catalogues.

Everything combined from here is fictional. Town names and postal codes are real (SPEC §5.1);
company names, people, street numbers, tax numbers and accounts are random.
"""

from dataclasses import dataclass
from datetime import date

# ---------------------------------------------------------------- people and companies

SURNAMES = (
    "Nagy", "Kovács", "Tóth", "Szabó", "Horváth", "Varga", "Kiss", "Molnár", "Németh",
    "Farkas", "Balogh", "Papp", "Takács", "Juhász", "Mészáros", "Oláh", "Simon", "Rácz",
    "Fekete", "Szilágyi", "Török", "Fehér", "Balázs", "Gál", "Kis", "Szűcs", "Kocsis",
    "Orsós", "Pintér", "Fodor", "Szalai", "Sipos", "Magyar", "Lukács", "Gulyás", "Biró",
    "Király", "Katona", "László", "Jakab", "Bogdán", "Sándor", "Boros", "Fazekas", "Kelemen",
    "Antal", "Somogyi", "Orosz", "Fülöp", "Veres", "Budai", "Vass", "Vincze", "Hegedűs",
    "Deák", "Pál", "Balog", "Illés", "Bodnár", "Szőke", "Győri", "Vörös", "Pásztor",
)  # fmt: skip

GIVEN_NAMES = (
    "Péter", "László", "István", "József", "János", "Zoltán", "Gábor", "Tamás", "Attila",
    "Balázs", "Dávid", "Ferenc", "Sándor", "Tibor", "András", "Csaba", "Norbert", "Ádám",
    "Anna", "Katalin", "Éva", "Zsuzsanna", "Mária", "Erzsébet", "Judit", "Ágnes", "Eszter",
    "Réka", "Krisztina", "Andrea", "Ildikó", "Nóra", "Zsófia", "Orsolya", "Tímea", "Edit",
)  # fmt: skip

COMPANY_STEMS = (
    "Duna", "Tisza", "Mátra", "Bakony", "Pannon", "Alföld", "Kárpát", "Balaton", "Napfény",
    "Zöldmező", "Csillag", "Fehérló", "Arany", "Kristály", "Tölgy", "Hegyalja", "Rába",
    "Dráva", "Kőris", "Sárga Rigó", "Kék Madár", "Hársfa", "Pilis", "Zemplén", "Őrség",
    "Somló", "Galamb", "Vadrózsa", "Délibáb", "Szivárvány", "Tavasz", "Hajnal", "Platán",
)  # fmt: skip

# Larger companies are mostly Kft.; Nyrt. is rare (listed companies).
LEGAL_FORMS = (("Kft.", 70), ("Zrt.", 10), ("Bt.", 18), ("Nyrt.", 2))

Sector = str  # one of SECTORS

SECTOR_WORDS: dict[Sector, tuple[str, ...]] = {
    "it": ("Szoftver", "Informatikai", "Digitál", "Rendszerház", "Adatkezelő", "Web"),
    "construction": ("Építő", "Generálkivitelező", "Építőipari", "Tetőfedő", "Burkoló"),
    "catering": ("Vendéglátó", "Étterem", "Catering", "Konyha", "Bisztró"),
    "retail": ("Kereskedelmi", "Áruház", "Nagykereskedelmi", "Szaküzlet", "Kisker"),
    "consulting": ("Tanácsadó", "Consulting", "Menedzsment", "Pénzügyi", "Könyvelő"),
    "transport": ("Fuvarozó", "Logisztikai", "Szállítmányozó", "Trans", "Futár"),
}
SECTORS: tuple[Sector, ...] = tuple(SECTOR_WORDS)

# ---------------------------------------------------------------- places


@dataclass(frozen=True)
class Town:
    name: str
    postal_codes: tuple[str, ...]
    county_code: int  # NAV county code for companies (02-20); sole traders use +20


# Budapest is handled separately (districts, county codes 41-44).
TOWNS = (
    Town("Pécs", ("7621", "7623", "7624", "7630", "7632"), 2),
    Town("Kecskemét", ("6000", "6001", "6008"), 3),
    Town("Baja", ("6500",), 3),
    Town("Békéscsaba", ("5600", "5623"), 4),
    Town("Miskolc", ("3525", "3527", "3530", "3534"), 5),
    Town("Szeged", ("6720", "6721", "6723", "6724", "6726"), 6),
    Town("Hódmezővásárhely", ("6800",), 6),
    Town("Székesfehérvár", ("8000", "8019"), 7),
    Town("Dunaújváros", ("2400",), 7),
    Town("Győr", ("9021", "9022", "9023", "9024", "9027"), 8),
    Town("Sopron", ("9400",), 8),
    Town("Debrecen", ("4024", "4025", "4026", "4027", "4032"), 9),
    Town("Eger", ("3300",), 10),
    Town("Tatabánya", ("2800",), 11),
    Town("Esztergom", ("2500",), 11),
    Town("Salgótarján", ("3100",), 12),
    Town("Szentendre", ("2000",), 13),
    Town("Gödöllő", ("2100",), 13),
    Town("Vác", ("2600",), 13),
    Town("Érd", ("2030",), 13),
    Town("Kaposvár", ("7400",), 14),
    Town("Siófok", ("8600",), 14),
    Town("Nyíregyháza", ("4400",), 15),
    Town("Szolnok", ("5000",), 16),
    Town("Szekszárd", ("7100",), 17),
    Town("Szombathely", ("9700",), 18),
    Town("Veszprém", ("8200",), 19),
    Town("Zalaegerszeg", ("8900",), 20),
    Town("Nagykanizsa", ("8800",), 20),
)

BUDAPEST_SHARE = 0.35  # share of Hungarian parties based in Budapest

STREETS = (
    "Fő utca", "Petőfi Sándor utca", "Kossuth Lajos utca", "Rákóczi út", "Ady Endre utca",
    "Dózsa György út", "Széchenyi tér", "Arany János utca", "Bajcsy-Zsilinszky út",
    "Jókai Mór utca", "Táncsics Mihály utca", "Béke utca", "Szabadság tér", "Hunyadi János utca",
    "Deák Ferenc tér", "Bem József utca", "Vasút utca", "Ipari park", "Kölcsey utca",
    "Mártírok útja", "Zrínyi Miklós utca", "Szent István körút", "Liget sor", "Vörösmarty tér",
    "Kazinczy utca", "Damjanich utca", "Batthyány utca", "Madách Imre utca", "Rózsa utca",
)  # fmt: skip

# 3-digit giro bank codes, used as the start of synthetic account numbers.
BANK_CODES = ("117", "104", "109", "107", "116", "120", "101", "103", "108", "114", "162")


@dataclass(frozen=True)
class ForeignBuyer:
    name: str
    address: str
    country: str  # ISO code; EU buyers also get an EU VAT number in this country's format
    eu: bool


FOREIGN_BUYERS = (
    ForeignBuyer(
        "Alpenblick Handels GmbH", "Mariahilfer Straße 112, 1070 Wien, Ausztria", "AT", True
    ),
    ForeignBuyer("Steirerwerk Technik GmbH", "Annenstraße 34, 8020 Graz, Ausztria", "AT", True),
    ForeignBuyer(
        "Rheinkiesel Logistik GmbH", "Hafenstraße 7, 68159 Mannheim, Németország", "DE", True
    ),
    ForeignBuyer(
        "Nordlicht Medien GmbH", "Speicherstraße 21, 20457 Hamburg, Németország", "DE", True
    ),
    ForeignBuyer("Tatranský Obchod s.r.o.", "Hlavná 18, 040 01 Košice, Szlovákia", "SK", True),
    ForeignBuyer(
        "Carpatica Comerț S.R.L.",
        "Strada Memorandumului 9, 400114 Cluj-Napoca, Románia",
        "RO",
        True,
    ),
    ForeignBuyer("Jadranska Trgovina d.o.o.", "Ilica 145, 10000 Zagreb, Horvátország", "HR", True),
    ForeignBuyer("Vltava Strojírny s.r.o.", "Vinohradská 60, 120 00 Praha, Csehország", "CZ", True),
    ForeignBuyer(
        "Wisła Dystrybucja Sp. z o.o.", "ul. Grodzka 22, 31-006 Kraków, Lengyelország", "PL", True
    ),
    ForeignBuyer(
        "Beogradska Razmena d.o.o.", "Knez Mihailova 30, 11000 Beograd, Szerbia", "RS", False
    ),
    ForeignBuyer(
        "Thamesford Components Ltd",
        "14 Riverside Way, Reading RG1 8AA, Egyesült Királyság",
        "GB",
        False,
    ),
    ForeignBuyer("Lakeshore Supply LLC", "2200 Lakeview Ave, Chicago, IL 60614, USA", "US", False),
    ForeignBuyer("Limmat Präzision AG", "Seestrasse 88, 8002 Zürich, Svájc", "CH", False),
)

# Digit count after the country prefix for synthetic EU VAT numbers ("ATU" adds a "U").
EU_VAT_DIGITS = {"AT": 8, "DE": 9, "SK": 10, "RO": 8, "HR": 11, "CZ": 8, "PL": 10}

# ---------------------------------------------------------------- line items


@dataclass(frozen=True)
class CatalogItem:
    description: str
    unit: str
    price_min: int  # net unit price range in HUF
    price_max: int
    vat: str  # domestic VAT rate code: "27", "18", "5"
    divisible: bool = False  # quantity may be fractional (hours, kg, m2)
    construction_service: bool = False  # eligible for domestic reverse charge (FAD)
    zero_rated_from: date | None = None  # delivery date from which the rate is 0 %


def _i(
    description: str,
    unit: str,
    lo: int,
    hi: int,
    vat: str = "27",
    divisible: bool = False,
    construction_service: bool = False,
    zero_rated_from: date | None = None,
) -> CatalogItem:
    return CatalogItem(
        description, unit, lo, hi, vat, divisible, construction_service, zero_rated_from
    )


CATALOG: dict[Sector, tuple[CatalogItem, ...]] = {
    "it": (
        _i("Szoftverfejlesztés", "óra", 12000, 28000, divisible=True),
        _i("Rendszerüzemeltetés", "hó", 80000, 450000),
        _i("Irodai szoftverlicenc", "db", 25000, 140000),
        _i("Laptop", "db", 220000, 650000),
        _i('Monitor 27"', "db", 65000, 180000),
        _i("Internet-hozzáférés", "hó", 6000, 40000, vat="5"),
        _i("Webtárhely-szolgáltatás", "hó", 2500, 30000),
        _i("Informatikai tanácsadás", "óra", 15000, 35000, divisible=True),
        _i("Hálózati switch", "db", 35000, 260000),
        _i("Adatmentés felhőben", "hó", 9000, 90000),
    ),
    "construction": (
        _i("Kőműves munka", "óra", 6000, 12000, divisible=True, construction_service=True),
        _i("Burkolás", "m2", 6500, 15000, divisible=True, construction_service=True),
        _i("Festés, mázolás", "m2", 1800, 4500, divisible=True, construction_service=True),
        _i("Villanyszerelési munka", "óra", 7000, 14000, divisible=True, construction_service=True),
        _i("Cement 25 kg", "zsák", 2200, 3800),
        _i("Kerámia burkolólap", "m2", 4500, 22000, divisible=True),
        _i("Gipszkarton lap", "db", 2400, 5200),
        _i("Konténeres sittszállítás", "alkalom", 35000, 90000),
        _i("Állványbérlés", "nap", 8000, 25000),
    ),
    "catering": (
        _i("Helyben fogyasztott menü", "adag", 2200, 5500, vat="5"),
        _i("Rendezvény catering", "fő", 6500, 18000, vat="5"),
        _i("Kávé", "db", 450, 1200, vat="5"),
        _i("Üdítőital", "db", 450, 1100, vat="5"),
        _i("Bor 0,75 l", "üveg", 3500, 15000),
        _i("Sör 0,5 l", "db", 700, 1600),
        _i("Szállás", "éj", 18000, 65000, vat="18"),
        _i("Teremhasználat", "óra", 15000, 60000, divisible=True),
    ),
    "retail": (
        _i("Sertéskaraj", "kg", 2400, 4200, vat="5", divisible=True),
        _i("Friss tojás", "db", 60, 120, vat="5"),
        _i("Kenyér", "kg", 700, 1600, vat="18", divisible=True),
        _i("Szakkönyv", "db", 4500, 18000, vat="5"),
        # 0 % rate: daily newspapers from 2024-01-01, prescription drugs from 2026-09-01 (NAV).
        _i("Napilap", "db", 250, 600, vat="5", zero_rated_from=date(2024, 1, 1)),
        _i("Vényköteles gyógyszer", "db", 2500, 25000, vat="5", zero_rated_from=date(2026, 9, 1)),
        _i("Irodaszer csomag", "csomag", 3500, 25000),
        _i("Fénymásolópapír A4", "doboz", 9000, 16000),
        _i("Tisztítószer", "l", 900, 3500, divisible=True),
        _i("Kávéfőző", "db", 25000, 180000),
        _i("Munkavédelmi kesztyű", "pár", 600, 2500),
    ),
    "consulting": (
        _i("Pénzügyi tanácsadás", "óra", 18000, 45000, divisible=True),
        _i("Könyvelési díj", "hó", 30000, 250000),
        _i("Bérszámfejtés", "fő", 3000, 8000),
        _i("Jogi tanácsadás", "óra", 25000, 60000, divisible=True),
        _i("Üzleti terv készítése", "db", 150000, 900000),
        _i("Adóbevallás elkészítése", "db", 20000, 120000),
    ),
    "transport": (
        _i("Belföldi fuvardíj", "km", 280, 520, divisible=True),
        _i("Kiszállítás", "alkalom", 6000, 35000),
        _i("Raktározás", "raklaphely", 2500, 6000),
        _i("Rakodási díj", "óra", 6000, 12000, divisible=True),
        _i("Futárszolgálat", "csomag", 1500, 4500),
        _i("Raklap", "db", 2500, 5500),
    ),
}

# Lines for the non-domestic scenarios. The VAT code comes from the scenario, not the item.
TAM_ITEMS = (
    _i("Felnőttképzési tanfolyam", "fő", 45000, 250000),
    _i("Nyelvóra", "óra", 5000, 12000, divisible=True),
    _i("Fogorvosi kezelés", "alkalom", 15000, 120000),
    _i("Gyógytorna", "alkalom", 7000, 15000),
    _i("Lakásbérleti díj", "hó", 150000, 450000),
)
EU_GOODS_ITEMS = (
    _i("Ipari alkatrész", "db", 4000, 90000),
    _i("Acélprofil", "kg", 450, 1200, divisible=True),
    _i("Fa raklap", "db", 2500, 5500),
    _i("Elektronikai modul", "db", 12000, 160000),
    _i("Csomagolóanyag", "tekercs", 3000, 15000),
)
EU_SERVICES_ITEMS = (
    _i("Szoftverfejlesztési szolgáltatás", "óra", 15000, 32000, divisible=True),
    _i("Marketing tanácsadás", "óra", 14000, 30000, divisible=True),
    _i("Fordítás", "oldal", 4000, 9000),
    _i("Mérnöki tervezés", "óra", 18000, 40000, divisible=True),
)
NEW_VEHICLE_ITEM = _i("Új személygépkocsi", "db", 6500000, 14000000)
EUE_ITEMS = (
    _i("Kiállítási standépítés (Bécs)", "db", 400000, 2500000),
    _i("Rendezvényszervezés helyszínen (Pozsony)", "alkalom", 300000, 1800000),
)
HO_ITEMS = (
    _i("Szerelési munka a helyszínen", "óra", 12000, 25000, divisible=True),
    _i("Gépbeüzemelés külföldön", "alkalom", 250000, 1200000),
)
NAM_ITEMS = (_i("Exporthoz kapcsolódó fuvarozás", "alkalom", 80000, 450000),)
ATK_ITEMS = (
    _i("Késedelmi kötbér", "alkalom", 5000, 80000),
    _i("Kártérítés", "alkalom", 10000, 150000),
)
ADVANCE_ITEM = _i("Előleg a megrendelés alapján", "alkalom", 50000, 2000000)

# Approximate exchange rates for turning HUF catalogue prices into EUR/USD prices.
HUF_PER = {"HUF": 1, "EUR": 400, "USD": 370}

INVOICE_NUMBER_PATTERNS = (
    "SZ-{year}/{n:05d}",
    "{year}-{n:06d}",
    "E-{prefix}-{year}-{n}",
    "{prefix}/{year}/{n:04d}",
    "INV-{year}-{n:04d}",
    "{prefix}{year}{n:05d}",
)
INVOICE_NUMBER_PREFIXES = ("KSZ", "ABC", "VSZ", "DTK", "PRM", "HSZ", "BKS", "MTX")
