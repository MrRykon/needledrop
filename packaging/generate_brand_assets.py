"""Generate supersampled brand icons and Windows installer bitmaps for NeedleDrop.

Matches the exact NeedleDrop logo palette:
- Matte obsidian base: #121211
- Warm alabaster grooves & spindle: #f2efe8
- Signal vermilion tonearm & stylus tip: #e8623a
"""

from __future__ import annotations

import math
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
ICONS_DIR = ROOT / "packaging" / "icons"
WIN_DIR = ROOT / "packaging" / "windows"
DOCS_ASSETS = ROOT / "docs" / "assets"

BG = (18, 18, 17, 255)           # #121211
SURFACE = (28, 28, 26, 255)      # #1c1c1a
ALABASTER = (242, 239, 232, 255) # #f2efe8
ALABASTER_DIM = (242, 239, 232, 85)
ALABASTER_SUBTLE = (242, 239, 232, 42)
VERMILION = (232, 98, 58, 255)   # #e8623a
MUTED = (138, 133, 123, 255)     # #8a857b


def draw_vinyl_logo(size: int = 512, rounded_bg: bool = True) -> Image.Image:
    """Render the NeedleDrop vinyl + vermilion stylus emblem with 4x supersampling."""
    scale = 4
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img, "RGBA")

    if rounded_bg:
        margin = int(s * 0.04)
        radius = int(s * 0.22)
        draw.rounded_rectangle(
            [margin, margin, s - margin, s - margin],
            radius=radius,
            fill=BG,
            outline=(56, 54, 48, 255),
            width=int(s * 0.012),
        )

    cx = s * 0.46
    cy = s * 0.51

    # Subtle vinyl disc body
    disc_r = s * 0.34
    draw.ellipse([cx - disc_r, cy - disc_r, cx + disc_r, cy + disc_r], fill=SURFACE)

    # Outer alabaster rim
    draw.ellipse(
        [cx - disc_r, cy - disc_r, cx + disc_r, cy + disc_r],
        outline=ALABASTER,
        width=max(2, int(s * 0.022)),
    )

    # Concentric record grooves
    for ratio, col in [
        (0.84, ALABASTER_SUBTLE),
        (0.73, ALABASTER_DIM),
        (0.62, ALABASTER_SUBTLE),
        (0.51, ALABASTER_DIM),
        (0.40, ALABASTER_SUBTLE),
    ]:
        gr = disc_r * ratio
        draw.ellipse(
            [cx - gr, cy - gr, cx + gr, cy + gr],
            outline=col,
            width=max(1, int(s * 0.008)),
        )

    # Subtle warm sheen arc on the vinyl
    sheen_r = disc_r * 0.68
    draw.arc(
        [cx - sheen_r, cy - sheen_r, cx + sheen_r, cy + sheen_r],
        start=205,
        end=255,
        fill=(242, 239, 232, 110),
        width=max(2, int(s * 0.014)),
    )

    # Center label + spindle
    label_r = disc_r * 0.28
    draw.ellipse(
        [cx - label_r, cy - label_r, cx + label_r, cy + label_r],
        fill=ALABASTER,
    )
    spindle_r = disc_r * 0.09
    draw.ellipse(
        [cx - spindle_r, cy - spindle_r, cx + spindle_r, cy + spindle_r],
        fill=BG,
    )

    # Tonearm pivot (top-right) -> stylus tip dropping onto groove
    px, py = s * 0.79, s * 0.23
    tx, ty = s * 0.635, s * 0.625

    # Pivot mount ring
    pivot_outer = s * 0.072
    pivot_inner = s * 0.038
    draw.ellipse(
        [px - pivot_outer, py - pivot_outer, px + pivot_outer, py + pivot_outer],
        fill=SURFACE,
        outline=ALABASTER,
        width=max(2, int(s * 0.015)),
    )
    draw.ellipse(
        [px - pivot_inner, py - pivot_inner, px + pivot_inner, py + pivot_inner],
        fill=ALABASTER,
    )

    # Vermilion tonearm shaft
    draw.line([(px, py), (tx, ty)], fill=VERMILION, width=max(4, int(s * 0.032)))

    # Headshell accent slightly angled perpendicular to tonearm
    dx, dy = tx - px, ty - py
    length = math.hypot(dx, dy)
    ux, uy = dx / length, dy / length
    hx1, hy1 = tx - ux * (s * 0.045), ty - uy * (s * 0.045)
    hx2, hy2 = tx + ux * (s * 0.025), ty + uy * (s * 0.025)
    draw.line([(hx1, hy1), (hx2, hy2)], fill=VERMILION, width=max(6, int(s * 0.048)))

    # Rounded stylus tip dot
    tip_r = s * 0.024
    draw.ellipse(
        [hx2 - tip_r, hy2 - tip_r, hx2 + tip_r, hy2 + tip_r],
        fill=VERMILION,
    )

    # Precision cap over pivot so tonearm anchors cleanly
    cap_r = s * 0.022
    draw.ellipse([px - cap_r, py - cap_r, px + cap_r, py + cap_r], fill=BG)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def draw_wizard_sidebar() -> Image.Image:
    """Create a 164x314 BMP sidebar image for the Inno Setup Windows installer."""
    w, h = 164, 314
    scale = 4
    sw, sh = w * scale, h * scale
    img = Image.new("RGB", (sw, sh), BG[:3])
    draw = ImageDraw.Draw(img)

    # Subtle vertical accent hairline along right edge
    draw.rectangle([sw - 2 * scale, 0, sw - 1, sh], fill=(46, 45, 41))

    # Decorative oversized partial vinyl grooves extending from bottom-left
    cx, cy = -18 * scale, 260 * scale
    for r, col in [
        (165, (38, 37, 34)),
        (144, (46, 44, 40)),
        (123, (38, 37, 34)),
        (102, (54, 52, 46)),
        (81, (38, 37, 34)),
        (60, (66, 63, 56)),
    ]:
        rr = r * scale
        draw.ellipse([cx - rr, cy - rr, cx + rr, cy + rr], outline=col, width=scale)

    # Subtle vermilion needle line sweeping across grooves well below subtitle
    px, py = 132 * scale, 182 * scale
    tx, ty = 80 * scale, 262 * scale
    draw.line([(px, py), (tx, ty)], fill=VERMILION[:3], width=3 * scale)
    draw.ellipse([tx - 4 * scale, ty - 4 * scale, tx + 4 * scale, ty + 4 * scale], fill=VERMILION[:3])
    draw.ellipse([px - 7 * scale, py - 7 * scale, px + 7 * scale, py + 7 * scale], fill=ALABASTER[:3])
    draw.ellipse([px - 3 * scale, py - 3 * scale, px + 3 * scale, py + 3 * scale], fill=BG[:3])

    out = img.resize((w, h), Image.Resampling.LANCZOS)
    odraw = ImageDraw.Draw(out)

    # Top logo emblem
    logo = draw_vinyl_logo(size=72, rounded_bg=True)
    out.paste(logo, (46, 30), logo)

    # Wordmark + tagline
    try:
        title_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 18)
        sub_font = ImageFont.truetype("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 10)
    except OSError:
        title_font = ImageFont.load_default()
        sub_font = ImageFont.load_default()

    odraw.text((w // 2, 120), "NeedleDrop", fill=ALABASTER[:3], font=title_font, anchor="mm")
    odraw.text((w // 2, 140), "Lossless Audio Studio", fill=MUTED[:3], font=sub_font, anchor="mm")

    return out


def main() -> None:
    ICONS_DIR.mkdir(parents=True, exist_ok=True)
    WIN_DIR.mkdir(parents=True, exist_ok=True)
    DOCS_ASSETS.mkdir(parents=True, exist_ok=True)

    icon_512 = draw_vinyl_logo(size=512, rounded_bg=True)
    png_path = ICONS_DIR / "needledrop.png"
    icon_512.save(png_path, format="PNG")
    icon_512.save(DOCS_ASSETS / "needledrop-icon.png", format="PNG")

    ico_path = ICONS_DIR / "needledrop.ico"
    icon_512.save(
        ico_path,
        format="ICO",
        bitmap_format="bmp",
        sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)],
    )

    sidebar = draw_wizard_sidebar()
    sidebar.save(WIN_DIR / "wizard-sidebar.bmp", format="BMP")

    small = draw_vinyl_logo(size=55, rounded_bg=True).convert("RGB")
    small.save(WIN_DIR / "wizard-small.bmp", format="BMP")

    print("Generated NeedleDrop brand assets:")
    for p in [png_path, ico_path, WIN_DIR / "wizard-sidebar.bmp", WIN_DIR / "wizard-small.bmp", DOCS_ASSETS / "needledrop-icon.png"]:
        print(f"  - {p.relative_to(ROOT)} ({p.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
