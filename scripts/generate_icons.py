"""Generate PC (.ico, .svg) and mobile (PWA, iOS, Android mipmaps) icons for Media Converter.

Design: Purple rounded square (#8B5CF6 -> #6D28D9 gradient, ~22% corner radius)
with a clean, centered white (#FFFFFF) download icon (downward arrow + bottom tray).
"""
from __future__ import annotations

from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
WEB_ICONS_DIR = ROOT / "source" / "static" / "icons"
ANDROID_RES_DIR = ROOT / "android" / "app" / "src" / "main" / "res"

TOP_RGB = (139, 92, 246)     # #8B5CF6
BOTTOM_RGB = (109, 40, 217)  # #6D28D9

ICON_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 512 512">
  <defs>
    <linearGradient id="bg" x1="0" y1="0" x2="0" y2="1">
      <stop offset="0%" stop-color="#8B5CF6"/>
      <stop offset="100%" stop-color="#6D28D9"/>
    </linearGradient>
  </defs>
  <rect x="0" y="0" width="512" height="512" rx="112" ry="112" fill="url(#bg)"/>
  <g fill="none" stroke="#FFFFFF" stroke-width="44" stroke-linecap="round" stroke-linejoin="round">
    <path d="M256 120V304"/>
    <path d="M174 226L256 308L338 226"/>
    <path d="M132 324V372C132 385.255 142.745 396 156 396H356C369.255 396 380 385.255 380 372V324"/>
  </g>
</svg>
"""


def make_gradient(size: int) -> Image.Image:
    """Create a vertical purple gradient RGBA image."""
    grad = Image.new("RGBA", (size, size))
    pixels = grad.load()
    denom = max(size - 1, 1)
    for y in range(size):
        t = y / denom
        r = round(TOP_RGB[0] + (BOTTOM_RGB[0] - TOP_RGB[0]) * t)
        g = round(TOP_RGB[1] + (BOTTOM_RGB[1] - TOP_RGB[1]) * t)
        b = round(TOP_RGB[2] + (BOTTOM_RGB[2] - TOP_RGB[2]) * t)
        for x in range(size):
            pixels[x, y] = (r, g, b, 255)
    return grad


def draw_download_glyph(draw: ImageDraw.ImageDraw, size: int, scale: float = 1.0) -> None:
    """Draw the white download arrow + U-shaped tray centered on a size x size canvas."""
    cx = size / 2.0
    cy = size / 2.0

    def pt(nx: float, ny: float) -> tuple[float, float]:
        # Map 512x512 SVG coordinate space into scaled canvas coordinates
        dx = (nx - 256.0) / 512.0 * size * scale
        dy = (ny - 256.0) / 512.0 * size * scale
        return (cx + dx, cy + dy)

    stroke = max(1, round(44.0 / 512.0 * size * scale))
    half_stroke = stroke / 2.0
    white = (255, 255, 255, 255)

    def thick_line(p1: tuple[float, float], p2: tuple[float, float]) -> None:
        draw.line([p1, p2], fill=white, width=stroke)
        for p in (p1, p2):
            draw.ellipse(
                [p[0] - half_stroke, p[1] - half_stroke, p[0] + half_stroke, p[1] + half_stroke],
                fill=white,
            )

    # Vertical arrow shaft
    shaft_top = pt(256, 120)
    shaft_bot = pt(256, 304)
    thick_line(shaft_top, shaft_bot)

    # Chevron head
    chev_l = pt(174, 226)
    chev_tip = pt(256, 308)
    chev_r = pt(338, 226)
    thick_line(chev_l, chev_tip)
    thick_line(chev_tip, chev_r)

    # U-shaped tray with rounded bottom corners
    tray_lt = pt(132, 324)
    tray_lb = pt(132, 384)
    tray_rb = pt(380, 384)
    tray_rt = pt(380, 324)
    thick_line(tray_lt, tray_lb)
    thick_line(tray_lb, tray_rb)
    thick_line(tray_rb, tray_rt)


def render_icon(size: int, shape: str = "rounded", glyph_scale: float = 1.0) -> Image.Image:
    """Render a crisp supersampled icon at size x size."""
    ss = 4
    hi = size * ss
    img = make_gradient(hi)

    if shape == "rounded":
        mask = Image.new("L", (hi, hi), 0)
        mdraw = ImageDraw.Draw(mask)
        radius = round(hi * 0.22)
        mdraw.rounded_rectangle([0, 0, hi - 1, hi - 1], radius=radius, fill=255)
        img.putalpha(mask)
    elif shape == "circle":
        mask = Image.new("L", (hi, hi), 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.ellipse([0, 0, hi - 1, hi - 1], fill=255)
        img.putalpha(mask)
    elif shape == "square":
        pass
    else:
        raise ValueError(f"Unknown shape: {shape}")

    draw = ImageDraw.Draw(img)
    draw_download_glyph(draw, hi, scale=glyph_scale)
    return img.resize((size, size), Image.Resampling.LANCZOS)


def render_splash(width: int = 420, height: int = 260) -> Image.Image:
    """Render a solid-background 420x260 splash PNG for PyInstaller's native splash screen."""
    img = Image.new("RGB", (width, height), (23, 24, 29))  # #17181D
    draw = ImageDraw.Draw(img)

    # Subtle purple outer border and 4px bottom accent bar
    draw.rectangle([0, 0, width - 1, height - 1], outline=(124, 58, 237), width=2)
    draw.rectangle([0, height - 4, width - 1, height - 1], fill=(124, 58, 237))

    # Centered 88x88 purple rounded-square app icon
    icon = render_icon(88, shape="rounded")
    icon_x = (width - 88) // 2
    icon_y = 42
    img.paste(icon, (icon_x, icon_y), icon)

    # Load Segoe UI fonts on Windows, falling back cleanly if unavailable
    try:
        title_font = ImageFont.truetype(r"C:\Windows\Fonts\segoeuib.ttf", 24)
        sub_font = ImageFont.truetype(r"C:\Windows\Fonts\segoeui.ttf", 14)
    except OSError:
        title_font = ImageFont.load_default()
        sub_font = ImageFont.load_default()

    title = "Media Converter"
    tb = draw.textbbox((0, 0), title, font=title_font)
    tw = tb[2] - tb[0]
    draw.text(((width - tw) / 2, 148), title, fill=(236, 238, 243), font=title_font)

    subtitle = "Loading…"
    sb = draw.textbbox((0, 0), subtitle, font=sub_font)
    sw = sb[2] - sb[0]
    draw.text(((width - sw) / 2, 186), subtitle, fill=(154, 160, 173), font=sub_font)
    return img


def main() -> None:
    WEB_ICONS_DIR.mkdir(parents=True, exist_ok=True)

    # SVG
    (WEB_ICONS_DIR / "icon.svg").write_text(ICON_SVG, encoding="utf-8")

    # Windows multi-size ICO
    ico_sizes = [16, 24, 32, 48, 64, 128, 256]
    ico_base = render_icon(256, shape="rounded")
    ico_imgs = [render_icon(s, shape="rounded") for s in ico_sizes]
    ico_base.save(
        WEB_ICONS_DIR / "icon.ico",
        format="ICO",
        sizes=[(s, s) for s in ico_sizes],
        append_images=ico_imgs[:-1],
    )

    # Web / PWA PNG icons
    render_icon(192, shape="rounded").save(WEB_ICONS_DIR / "icon-192.png", format="PNG")
    render_icon(512, shape="rounded").save(WEB_ICONS_DIR / "icon-512.png", format="PNG")
    render_icon(512, shape="square", glyph_scale=0.70).save(
        WEB_ICONS_DIR / "icon-maskable-512.png", format="PNG"
    )
    render_icon(180, shape="square", glyph_scale=0.92).save(
        WEB_ICONS_DIR / "apple-touch-icon.png", format="PNG"
    )
    render_splash().save(WEB_ICONS_DIR / "splash.png", format="PNG")

    # Android legacy & round mipmaps
    android_densities = {
        "mipmap-mdpi": 48,
        "mipmap-hdpi": 72,
        "mipmap-xhdpi": 96,
        "mipmap-xxhdpi": 144,
        "mipmap-xxxhdpi": 192,
    }
    for folder, px in android_densities.items():
        out_dir = ANDROID_RES_DIR / folder
        out_dir.mkdir(parents=True, exist_ok=True)
        render_icon(px, shape="rounded").save(out_dir / "ic_launcher.png", format="PNG")
        render_icon(px, shape="circle", glyph_scale=0.90).save(
            out_dir / "ic_launcher_round.png", format="PNG"
        )

    print("Generated all icons successfully.")


if __name__ == "__main__":
    main()
