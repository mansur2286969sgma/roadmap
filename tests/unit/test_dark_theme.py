from scripts.build_dark_theme import TARGET, build, remap


def test_generated_dark_theme_is_up_to_date():
    assert TARGET.read_text(encoding="utf-8") == build(), (
        "Run `python -m scripts.build_dark_theme` after editing the light CSS"
    )


def test_remap_makes_text_light_and_surfaces_dark():
    assert remap("#1a2923", "text") != "#1a2923"
    assert int(remap("#1a2923", "text")[1:3], 16) > 180
    assert int(remap("#ffffff", "surface")[1:3], 16) < 60
    assert remap("#2c7055", "surface") == "#2c7055"  # accents keep their colour
