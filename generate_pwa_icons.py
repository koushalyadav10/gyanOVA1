from PIL import Image, ImageOps
from pathlib import Path

src_path = Path("C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/.user_uploaded/media_1795520536469_f4d2a837.jpg")
static_dir = Path("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/web/static")

with Image.open(src_path) as im:
    im = im.convert("RGBA")
    w, h = im.size
    print(f"Source size: {w}x{h}")

    # 1. Standard Icons (purpose: any)
    # 512x512
    icon_512 = im.resize((512, 512), Image.Resampling.LANCZOS)
    icon_512.save(static_dir / "icon-512.png", "PNG")

    # 192x192
    icon_192 = im.resize((192, 192), Image.Resampling.LANCZOS)
    icon_192.save(static_dir / "icon-192.png", "PNG")

    # apple-touch-icon (180x180)
    icon_apple = im.resize((180, 180), Image.Resampling.LANCZOS)
    icon_apple.save(static_dir / "apple-touch-icon.png", "PNG")

    # favicon.png (64x64)
    icon_fav = im.resize((64, 64), Image.Resampling.LANCZOS)
    icon_fav.save(static_dir / "favicon.png", "PNG")

    # favicon.ico
    icon_fav.save(static_dir / "favicon.ico", format="ICO", sizes=[(64, 64), (32, 32), (16, 16)])

    # 2. Maskable Icons with 15% Safe-Zone Margin
    # Background color matches the outer glow/frame of the artwork: dark navy (#09152e)
    bg_color = (9, 21, 46, 255)

    def create_maskable(target_size):
        bg = Image.new("RGBA", (target_size, target_size), bg_color)
        inner_size = int(target_size * 0.80) # 80% size for 10% safe zone padding
        inner_img = im.resize((inner_size, inner_size), Image.Resampling.LANCZOS)
        offset = (target_size - inner_size) // 2
        bg.paste(inner_img, (offset, offset), inner_img)
        return bg

    mask_512 = create_maskable(512)
    mask_512.save(static_dir / "icon-maskable-512.png", "PNG")

    mask_192 = create_maskable(192)
    mask_192.save(static_dir / "icon-maskable-192.png", "PNG")

print("All PWA app icons generated successfully!")
