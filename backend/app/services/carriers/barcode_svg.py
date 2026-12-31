"""Pure-Python Code-128B SVG barcode generator (zero third-party dependencies)."""

from __future__ import annotations

import html

# Standard ISO/IEC 15417 Code-128 bar/space module width patterns (indices 0..106).
# Indices 0..105 have 6 alternating bar/space widths summing to 11 modules.
# Index 106 (Stop) has 7 alternating bar/space widths summing to 13 modules.
_CODE128_PATTERNS: tuple[str, ...] = (
    "212222", "222122", "222221", "121223", "121322", "131222", "122213", "122312", "132212", "221213",  # 0..9
    "221312", "231212", "112232", "122132", "122231", "113222", "123122", "123221", "223211", "221132",  # 10..19
    "221231", "213212", "223112", "312131", "311222", "321122", "321221", "312212", "322112", "322211",  # 20..29
    "212123", "212321", "232121", "111323", "131123", "131321", "112313", "132113", "132311", "211313",  # 30..39
    "231113", "231311", "112133", "112331", "132131", "113123", "113321", "133121", "313121", "211331",  # 40..49
    "231131", "213113", "213311", "213131", "311123", "311321", "331121", "312113", "312311", "332111",  # 50..59
    "314111", "221411", "431111", "111224", "111422", "121124", "121421", "141122", "141221", "112214",  # 60..69
    "112412", "122114", "122411", "142112", "142211", "241211", "221114", "413111", "241112", "134111",  # 70..79
    "111242", "121142", "121241", "114212", "124112", "124211", "411212", "421112", "421211", "212141",  # 80..89
    "214121", "412121", "111143", "111341", "131141", "114113", "114311", "411113", "411311", "113141",  # 90..99
    "114131", "311141", "411131", "211412", "211214", "211232", "2331112",  # 100..106
)

_START_B = 104
_STOP = 106
_QUIET_ZONE_MODULES = 10


def render_code128_svg(
    code: str,
    *,
    height: int = 56,
    module_width: int = 2,
    show_text: bool = True,
) -> str:
    """Render a Code-128B barcode for printable ASCII characters as standalone SVG."""
    if height <= 0:
        raise ValueError("height must be positive")
    if module_width <= 0:
        raise ValueError("module_width must be positive")

    cleaned = "".join(ch for ch in code if 32 <= ord(ch) <= 126)
    if not cleaned:
        raise ValueError("Barcode value must contain at least one printable ASCII character")

    values = [ord(ch) - 32 for ch in cleaned]
    checksum = (_START_B + sum(val * idx for idx, val in enumerate(values, start=1))) % 103
    symbols = [_START_B, *values, checksum, _STOP]

    widths = [int(digit) for sym in symbols for digit in _CODE128_PATTERNS[sym]]
    quiet = _QUIET_ZONE_MODULES * module_width
    total_modules = sum(widths) + _QUIET_ZONE_MODULES * 2
    svg_width = total_modules * module_width

    pad_y = 6
    text_area = 18 if show_text else 0
    svg_height = height + pad_y * 2 + text_area

    rects: list[str] = []
    x = quiet
    for idx, w_mod in enumerate(widths):
        bar_w = w_mod * module_width
        if idx % 2 == 0:
            rects.append(f'<rect x="{x}" y="{pad_y}" width="{bar_w}" height="{height}" fill="#000000"/>')
        x += bar_w

    escaped = html.escape(cleaned, quote=True)
    parts = [
        (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{svg_width}" height="{svg_height}" '
            f'viewBox="0 0 {svg_width} {svg_height}" role="img" aria-label="{escaped}" '
            'shape-rendering="crispEdges">'
        ),
        f'<rect x="0" y="0" width="{svg_width}" height="{svg_height}" fill="#ffffff"/>',
        *rects,
    ]
    if show_text:
        text_y = pad_y + height + 14
        text_x = svg_width / 2
        font_size = max(11, min(14, module_width * 6 + 2))
        parts.append(
            f'<text x="{text_x:g}" y="{text_y}" text-anchor="middle" '
            f'font-family="monospace" font-size="{font_size}" fill="#000000">{escaped}</text>'
        )
    parts.append("</svg>")
    return "".join(parts)
