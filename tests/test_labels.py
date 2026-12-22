import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from labels import (municipality_key, normalize_ar, property_group,  # noqa: E402
                    usage_group, zone_number)


@pytest.mark.parametrize("label, group", [
    ("أرض فضاء", "land"),             # empty land (English bulletin says "Two separate villas")
    ("ارض فضاء", "land"),             # spelling without hamza
    ("قسيمة سكنية", "land"),           # residential plot
    ("فيلا", "villa"),
    ("فيلا من طابقين وملحق", "villa"),
    ("فيلتان متلاصقتان", "villas_multiple"),
    ("مجمع فلل", "villas_multiple"),
    ("أربعة فلل من دورين", "villas_multiple"),
    ("بيت للسكن", "house"),            # English bulletin says "Residential Building"
    ("مسكن شعبي", "house"),
    ("عمارة سكنية", "residential_building"),
    ("برج سكني", "residential_building"),
    ("عمارة سكنية ومحلات تجارية", "mixed_use"),
    ("محلات تجارية", "commercial"),
    ("فندق", "commercial"),
    ("مجلس", "other"),
    (None, "other"),
])
def test_property_group(label, group):
    assert property_group(label) == group


@pytest.mark.parametrize("label, group", [
    ("فلل او بيوت سكنية", "residential_villas"),
    ("عمارات او مجمعات سكنية", "residential_buildings"),
    ("اراض تجارية متعددة الآستخدام", "commercial"),
    ("أراضي تجارية متعددة الأستخدم", "commercial"),   # misspelt variant
    ("مزارع", "other"),
    (None, "unknown"),
])
def test_usage_group(label, group):
    assert usage_group(label) == group


def test_normalize_ar_merges_spelling_variants():
    assert normalize_ar("أرض") == normalize_ar("ارض")
    assert normalize_ar("عمارة سكنية") == normalize_ar("عماره سكنيه")


def test_zone_number():
    assert zone_number("Nuaija 44") == 44
    assert zone_number("Al Waab") is None
    assert zone_number(None, "معيذر ٥٣") == 53


def test_municipality_key_matches_both_spellings():
    assert municipality_key("الظعاين") == municipality_key("الضعاين")


def test_segment_merges_villa_and_house():
    from labels import SEGMENT_OF, segment
    assert segment("villa") == segment("house") == "single_home"
    assert set(SEGMENT_OF) == {"land", "villa", "house", "villas_multiple", "residential_building",
                               "mixed_use", "commercial", "other"}
