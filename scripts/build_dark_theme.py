"""Generate app/static/css/theme-dark.css from the light stylesheets.

Every rule that sets a colour is re-emitted under ``:root[data-theme="dark"]``
with the colour remapped in OKLab according to its role:

* text (``color``, ``fill``, ``stroke``) becomes light, very light text stays;
* pale surfaces and borders become dark, keeping a hint of their hue;
* saturated accents (buttons, bars, dots) and already dark surfaces stay.

Run after editing the light CSS:  python -m scripts.build_dark_theme
"""

import math
import re
from pathlib import Path

CSS = Path(__file__).resolve().parent.parent / "app" / "static" / "css"
SOURCES = ["style.css", "planner.css", "features.css"]
TARGET = CSS / "theme-dark.css"
PREFIX = ':root[data-theme="dark"]'
TEXT_PROPS = {"color", "fill", "stroke", "caret-color", "text-decoration-color"}
SURFACE_PROPS = {"background", "background-color", "background-image"}
LINE_PROPS = {
    "border",
    "border-color",
    "border-top",
    "border-bottom",
    "border-left",
    "border-right",
    "border-top-color",
    "border-bottom-color",
    "outline",
    "outline-color",
    "border-left-color",
    "border-right-color",
}
# Already dark parts of the layout keep their light-theme colours.
KEEP_PREFIXES = (
    ".sidebar",
    ".brand",
    ".nav-",
    ".workspace-label",
    ".city-",
    ".note-orbit",
    ".text-link.light",
    ".budget-teaser",
    ".teaser",
    ".button.cream",
    ".chart-tooltip",
)
HEX = re.compile(r"#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")

ROOT_VARIABLES = """  --bg: #0f1814;
  --paper: #16211c;
  --ink: #e3ebe4;
  --muted: #95a49a;
  --line: #2a3832;
  --green: #6fbf93;
  --orange: #e79a5e;
  --red: #e57f6b;
  --sidebar: #0b1310;
  color-scheme: dark;"""

EXTRA = f"""
/* Подложка карты и элементы Leaflet */
{PREFIX} .leaflet-tile-pane {{
  filter: invert(0.92) hue-rotate(180deg) brightness(0.9) contrast(0.9) saturate(0.6);
}}
{PREFIX} .leaflet-container {{
  background: #1b2621;
}}
{PREFIX} .leaflet-popup-content-wrapper,
{PREFIX} .leaflet-popup-tip,
{PREFIX} .leaflet-bar a,
{PREFIX} .leaflet-tooltip {{
  background: #1d2a24;
  color: #e3ebe4;
  border-color: #33433b;
}}
{PREFIX} .leaflet-control-attribution {{
  background: #16211ccc !important;
  color: #95a49a;
}}
{PREFIX} .leaflet-control-attribution a {{
  color: #8fc6a6;
}}
{PREFIX} .button.primary {{
  background: #2f7a5b;
  color: #fff;
}}
{PREFIX} .button.primary:hover {{
  background: #388a68;
}}
{PREFIX} input[type="range"] {{
  appearance: none;
  background: transparent;
  height: 18px;
}}
{PREFIX} input[type="range"]::-webkit-slider-runnable-track {{
  height: 4px;
  border-radius: 2px;
  background: #33433b;
}}
{PREFIX} input[type="range"]::-webkit-slider-thumb {{
  appearance: none;
  width: 16px;
  height: 16px;
  margin-top: -6px;
  border-radius: 50%;
  background: #6fbf93;
  border: 2px solid #16211c;
}}
{PREFIX} input[type="range"]::-moz-range-track {{
  height: 4px;
  border-radius: 2px;
  background: #33433b;
}}
{PREFIX} input[type="range"]::-moz-range-thumb {{
  width: 14px;
  height: 14px;
  border-radius: 50%;
  background: #6fbf93;
  border: 2px solid #16211c;
}}
{PREFIX} dialog::backdrop {{
  background: #000a;
}}
{PREFIX} .scan-preview img {{
  background: #0b1310;
}}
"""


def to_linear(c: float) -> float:
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def from_linear(c: float) -> float:
    c = max(0.0, min(1.0, c))
    return 12.92 * c if c <= 0.0031308 else 1.055 * c ** (1 / 2.4) - 0.055


def hex_to_oklab(value: str) -> tuple[float, float, float, str]:
    h = value[1:]
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    alpha = h[6:]
    r, g, b = (to_linear(int(h[i : i + 2], 16) / 255) for i in (0, 2, 4))
    l_ = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1 / 3)
    m_ = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1 / 3)
    s_ = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1 / 3)
    return (
        0.2104542553 * l_ + 0.7936177850 * m_ - 0.0040720468 * s_,
        1.9779984951 * l_ - 2.4285922050 * m_ + 0.4505937099 * s_,
        0.0259040371 * l_ + 0.7827717662 * m_ - 0.8086757660 * s_,
        alpha,
    )


def oklab_to_hex(lightness: float, a: float, b: float, alpha: str) -> str:
    l_ = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
    m_ = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
    s_ = (lightness - 0.0894841775 * a - 1.2914855480 * b) ** 3
    rgb = (
        4.0767416621 * l_ - 3.3077115913 * m_ + 0.2309699292 * s_,
        -1.2684380046 * l_ + 2.6097574011 * m_ - 0.3413193965 * s_,
        -0.0041960863 * l_ - 0.7034186147 * m_ + 1.7076147010 * s_,
    )
    return "#" + "".join(f"{round(from_linear(c) * 255):02x}" for c in rgb) + alpha


def remap(value: str, role: str) -> str:
    lightness, a, b, alpha = hex_to_oklab(value)
    chroma = math.hypot(a, b)
    if alpha:  # translucent shadows and tints: deepen, keep transparency
        return oklab_to_hex(min(lightness, 0.2), a * 0.6, b * 0.6, alpha)
    if role == "text":
        if lightness > 0.82:
            return value
        target = max(0.72, 1.1 - lightness * 0.85)
        boost = 1.0 if chroma > 0.04 else 0.5
        return oklab_to_hex(min(target, 0.93), a * boost, b * boost, alpha)
    accent = chroma > 0.055 and 0.35 < lightness < 0.86
    if accent or lightness < 0.38:
        return value
    keep = 0.3 if role == "surface" else 0.35
    if role == "line":
        target = 0.31 + (1 - lightness) * 0.25
    else:
        target = 0.19 + (1 - lightness) * 0.55
    return oklab_to_hex(min(target, 0.36), a * keep, b * keep, alpha)


def role_of(prop: str) -> str | None:
    if prop in TEXT_PROPS:
        return "text"
    if prop in SURFACE_PROPS:
        return "surface"
    if prop in LINE_PROPS:
        return "line"
    if prop == "box-shadow":
        return "shadow"
    return None


def scoped(selectors: str) -> str:
    parts = []
    for selector in (s.strip() for s in selectors.split(",")):
        if selector in (":root", "html"):
            parts.append(PREFIX)
        elif selector.startswith(":root"):
            parts.append(PREFIX + selector[len(":root") :])
        else:
            parts.append(f"{PREFIX} {selector}")
    return ",\n".join(parts)


def convert_block(body: str) -> str:
    out = []
    for match in re.finditer(r"([^{}]+)\{([^{}]*)\}", body):
        selectors, decls = match.group(1).strip(), match.group(2)
        if selectors.startswith(":root") and "--bg" in decls:
            out.append(f"{PREFIX} {{\n{ROOT_VARIABLES}\n}}")
            continue
        if all(sel.strip().startswith(KEEP_PREFIXES) for sel in selectors.split(",")):
            continue
        lines = []
        for decl in decls.split(";"):
            if ":" not in decl:
                continue
            prop, value = (part.strip() for part in decl.split(":", 1))
            role = role_of(prop)
            if role and HEX.search(value):
                mapped = HEX.sub(lambda m, r=role: remap(m.group(0), r), value)
                lines.append(f"  {prop}: {' '.join(mapped.split())};")
        if lines:
            out.append(f"{scoped(selectors)} {{\n" + "\n".join(lines) + "\n}")
    return "\n".join(out)


def split_top_level(css: str):
    """Yield (at_rule_header or None, body) chunks, one level of nesting."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    i, plain = 0, []
    while i < len(css):
        if css.startswith("@media", i) or css.startswith("@supports", i):
            start = css.index("{", i)
            depth, j = 1, start + 1
            while depth:
                depth += {"{": 1, "}": -1}.get(css[j], 0)
                j += 1
            yield None, "".join(plain)
            plain = []
            yield css[i:start].strip(), css[start + 1 : j - 1]
            i = j
        else:
            plain.append(css[i])
            i += 1
    yield None, "".join(plain)


def build() -> str:
    chunks = ["/* Сгенерировано scripts/build_dark_theme.py — не редактировать вручную. */"]
    for name in SOURCES:
        chunks.append(f"\n/* ---- {name} ---- */")
        for header, body in split_top_level((CSS / name).read_text(encoding="utf-8")):
            if header and header.startswith("@media (prefers-reduced-motion"):
                continue
            converted = convert_block(body)
            if not converted:
                continue
            if header:
                indented = "\n".join(
                    "  " + line if line else line for line in converted.splitlines()
                )
                chunks.append(f"{header} {{\n{indented}\n}}")
            else:
                chunks.append(converted)
    chunks.append(EXTRA)
    return "\n".join(chunks) + "\n"


if __name__ == "__main__":
    TARGET.write_text(build(), encoding="utf-8")
    print(f"Wrote {TARGET.relative_to(CSS.parent.parent.parent)}")
