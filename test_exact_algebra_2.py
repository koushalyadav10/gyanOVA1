from PIL import Image, ImageDraw
from pathlib import Path
from utils.thumbnail_generator import get_font

p = Path("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/assets/posters/maths_algebra_blank.jpg")
im = Image.open(p).convert("RGBA").resize((1280, 720))
draw = ImageDraw.Draw(im)

rx1, ry1, rx2, ry2 = 360, 508, 486, 624
font_num = get_font(84, bold=True)
num_str = "01"
bbox = draw.textbbox((0, 0), num_str, font=font_num)
tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
tx = rx1 + (rx2 - rx1 - tw) // 2
ty = ry1 + (ry2 - ry1 - th) // 2 - 8
draw.text((tx, ty), num_str, fill=(255, 255, 255, 255), font=font_num)

im.convert("RGB").save("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/cache/thumbs/test_alg_01_center.jpg", quality=92)
print("Saved test_alg_01_center.jpg")
