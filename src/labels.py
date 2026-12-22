"""Turn the free-text Arabic labels of the sales bulletins into a few clean groups.

The English `property_type` in the bulletin is not reliable (most empty land is
labelled "Two separate villas"), so the type comes from the Arabic `nw_l_qr`.
Rules are keyword based and checked in order; the first match wins.
"""
from __future__ import annotations

import re

_ARABIC_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")


def normalize_ar(text: object) -> str:
    """Normalise Arabic spelling so that variants of one word compare equal."""
    if not isinstance(text, str):
        return ""
    t = text.translate(_ARABIC_DIGITS)
    t = re.sub("[إأآٱ]", "ا", t)
    t = t.replace("ة", "ه").replace("ى", "ي").replace("ـ", "")
    t = re.sub(r"[ً-ْ]", "", t)          # short-vowel marks
    t = re.sub(r"[+/،,.\-]", " ", t)
    return re.sub(r"\s+", " ", t).strip()


# Keyword stems, matched against normalised text.
_LAND = ("ارض", "اراضي", "قسيمه")
_COMMERCIAL = ("تجار", "محل", "مكاتب", "مكتب", "ادار", "فندق", "معرض", "معارض", "سوق",
               "محطه", "كراج", "دكان", "مطعم", "فرن", "مخازن", "مخزن")
_RESIDENTIAL = ("سكن", "شقق", "فيل", "فلل", "فلت", "بيت", "بيوت", "قصر")
_VILLA = ("فيلا", "فيلت", "فلل", "فله", "فلت", "قصر")
_MULTI_VILLA = ("فيلتان", "فيلتين", "فلتان", "فلتين", "فلل", "مجمع", "ثلاث", "اربع", "خمس",
                "ست ", "ستة", "سته", "ثماني", "عشر", "اثن")
_BUILDING = ("عماره", "عمارات", "عمارتين", "برج", "مبني سكني", "مبنى سكني", "مجمع سكني",
             "مباني", "مبانى", "شقق")
_HOUSE = ("مسكن", "بيت", "بيوت", "سكن")

PROPERTY_GROUPS = ("land", "villa", "villas_multiple", "house", "residential_building",
                   "mixed_use", "commercial", "other")


def _has(text: str, stems: tuple[str, ...]) -> bool:
    return any(s in text for s in stems)


def property_group(arabic_type: object) -> str:
    """Map an Arabic property type (nw_l_qr) to one of PROPERTY_GROUPS."""
    t = normalize_ar(arabic_type)
    if not t:
        return "other"
    if t.startswith(_LAND) or _has(t, ("قسيمه",)):
        return "land"
    if _has(t, _COMMERCIAL):
        return "mixed_use" if _has(t, _RESIDENTIAL) else "commercial"
    if _has(t, _VILLA):
        return "villas_multiple" if _has(t, _MULTI_VILLA) else "villa"
    if _has(t, _BUILDING):
        return "residential_building"
    if _has(t, _HOUSE):
        return "house"
    return "other"


# Segments are what the analysis uses. Villa and house are merged because the
# bulletin stopped telling them apart in September 2025: from then on almost every
# home is labelled "مسكن" (dwelling) instead of "فيلا" (villa) or "بيت للسكن".
SEGMENT_OF = {
    "land": "land",
    "villa": "single_home",
    "house": "single_home",
    "villas_multiple": "multi_home",
    "residential_building": "residential_building",
    "mixed_use": "commercial",
    "commercial": "commercial",
    "other": "other",
}
SEGMENTS = ("land", "single_home", "multi_home", "residential_building", "commercial", "other")


def segment(group: str) -> str:
    """Coarse segment that stays comparable over time (see SEGMENT_OF)."""
    return SEGMENT_OF[group]


USAGE_GROUPS =("residential_villas", "residential_buildings", "commercial", "other", "unknown")


def usage_group(arabic_usage: object) -> str:
    """Map the Arabic usage (lstkhdm), i.e. what the plot is zoned for."""
    t = normalize_ar(arabic_usage)
    if not t:
        return "unknown"
    if t.startswith("فلل") or t in ("مسكن", "فيلا"):
        return "residential_villas"
    if t.startswith("عمارات") or t.startswith("مساكن كبار"):
        return "residential_buildings"
    if _has(t, ("تجار", "مكاتب", "ادار", "اسواق", "متعدد")):
        return "commercial"
    return "other"


# ---------------------------------------------------------------- English labels
# The publisher's weekly files carry English labels only. These rules mirror the
# Arabic ones above; clean.py measures how often they agree on the sales that
# appear in both sources (asserted, see MIN_EN_AGREEMENT there).
_EN_COUNT = r"\b(two|tow|2|three|four|five|six|twenty|dual)\b"


def property_group_en(english_type: object) -> str:
    """Map an English property label from the publisher's files to a property group."""
    if not isinstance(english_type, str) or not english_type.strip():
        return "other"
    t = " " + re.sub(r"\s+", " ", english_type.lower().replace("-", " ")) + " "
    t = re.sub(r"\b(two|2) ?stor(e?y|ies)\b", "multilevel", t)    # "two-story villa" is one villa
    if re.search(r"\b(land|plot)\b", t):
        return "land"
    commercial = re.search(r"commerc|shop|admin|office|hotel|apart hotel|gas station|market|store|mix", t)
    residential = re.search(r"residen|apartment|villa|house|home", t)
    if commercial:
        return "mixed_use" if residential else "commercial"
    if re.search(r"villa", t):
        return "villas_multiple" if (re.search(_EN_COUNT, t) or "villas" in t or "complex" in t) else "villa"
    if re.search(r"building|complex|compound|tower", t):
        return "residential_building"
    if re.search(r"house|home|residence|palace", t):
        return "house"
    return "other"


def usage_group_en(english_usage: object) -> str:
    """Map the English 'Property Type Municipality' (the zoning) to a usage group."""
    if not isinstance(english_usage, str) or not english_usage.strip():
        return "unknown"
    t = english_usage.lower()
    if "private residential" in t or t.strip() == "villa":
        return "residential_villas"
    if "investment residential" in t or "employees accommodation" in t:
        return "residential_buildings"
    if re.search(r"commerc|admin|office|mix", t):
        return "commercial"
    return "other"


def zone_number(english_district: object, arabic_district: object = None) -> int | None:
    """Qatar zone number written at the end of many district names ("Nuaija 44")."""
    for name in (english_district, arabic_district):
        if isinstance(name, str):
            m = re.search(r"(\d{1,3})\s*$", name.translate(_ARABIC_DIGITS).strip())
            if m:
                return int(m.group(1))
    return None


def municipality_key(arabic_name: object) -> str:
    """Key municipalities on the Arabic name; it is spelled the same in both bulletins."""
    t = normalize_ar(arabic_name)
    return t.replace("الضعاين", "الظعاين")
