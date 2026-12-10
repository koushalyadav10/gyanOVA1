import os
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "web" / "static"
STATIC_DIR.mkdir(parents=True, exist_ok=True)

# 1. SVG Favicon
svg_content = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">
  <defs>
    <linearGradient id="grad" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FF0000"/>
      <stop offset="100%" stop-color="#CC0000"/>
    </linearGradient>
    <linearGradient id="gold" x1="0%" y1="0%" x2="100%" y2="100%">
      <stop offset="0%" stop-color="#FFD700"/>
      <stop offset="100%" stop-color="#FFA500"/>
    </linearGradient>
    <filter id="shadow" x="-10%" y="-10%" width="120%" height="120%">
      <feDropShadow dx="0" dy="2" stdDeviation="2" flood-color="#000" flood-opacity="0.4"/>
    </filter>
  </defs>
  <!-- Background Badge -->
  <rect x="2" y="10" width="60" height="44" rx="13" fill="url(#grad)" filter="url(#shadow)"/>
  <!-- Play Triangle -->
  <polygon points="25,21 44,32 25,43" fill="#FFFFFF"/>
  <!-- Gold 4.0 Pill Badge -->
  <rect x="40" y="6" width="20" height="14" rx="7" fill="url(#gold)" stroke="#FFFFFF" stroke-width="1.2"/>
  <text x="50" y="16.5" font-family="'Segoe UI', Roboto, sans-serif" font-size="8.5" font-weight="900" fill="#000" text-anchor="middle">4.0</text>
</svg>"""

with open(STATIC_DIR / "favicon.svg", "w", encoding="utf-8") as f:
    f.write(svg_content)
print("Created favicon.svg")

# 2. PNG / ICO Favicon (192x192 & 512x512)
def create_png_icon(size: int, output_path: Path):
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(im)
    
    # Scaling factors
    scale = size / 64.0
    
    # Red Pill
    rx1, ry1 = int(2 * scale), int(10 * scale)
    rx2, ry2 = int(62 * scale), int(54 * scale)
    draw.rounded_rectangle([rx1, ry1, rx2, ry2], radius=int(13 * scale), fill=(255, 0, 0))
    
    # Inner gradient / darker bottom
    draw.rounded_rectangle([rx1, int(32 * scale), rx2, ry2], radius=int(13 * scale), fill=(204, 0, 0))
    draw.rectangle([rx1, int(32 * scale), rx2, int(45 * scale)], fill=(204, 0, 0))
    
    # Play Triangle
    p1 = (int(25 * scale), int(21 * scale))
    p2 = (int(44 * scale), int(32 * scale))
    p3 = (int(25 * scale), int(43 * scale))
    draw.polygon([p1, p2, p3], fill=(255, 255, 255))
    
    # Gold badge at top-right
    gx1, gy1 = int(38 * scale), int(5 * scale)
    gx2, gy2 = int(60 * scale), int(21 * scale)
    draw.rounded_rectangle([gx1, gy1, gx2, gy2], radius=int(7 * scale), fill=(255, 215, 0), outline=(255, 255, 255), width=max(1, int(1.2 * scale)))
    
    # 4.0 text in badge
    try:
        font = ImageFont.truetype("arialbd.ttf", int(9 * scale))
    except Exception:
        font = ImageFont.load_default()
    
    draw.text((int(49 * scale), int(13 * scale)), "4.0", fill=(0, 0, 0), font=font, anchor="mm")
    
    im.save(output_path, "PNG")
    print(f"Created {output_path.name} ({size}x{size})")

create_png_icon(192, STATIC_DIR / "icon-192.png")
create_png_icon(512, STATIC_DIR / "icon-512.png")
create_png_icon(64, STATIC_DIR / "favicon.png")
create_png_icon(180, STATIC_DIR / "apple-touch-icon.png")

# Also copy to favicon.ico
img64 = Image.open(STATIC_DIR / "favicon.png")
img64.save(STATIC_DIR / "favicon.ico", format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
print("Created favicon.ico")
