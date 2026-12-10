from PIL import Image
from pathlib import Path

p = Path("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/assets/posters/maths_algebra_blank.jpg")
im = Image.open(p).resize((1280, 720))

red_pixels = []
for y in range(480, 680):
    for x in range(350, 650):
        r, g, b = im.getpixel((x, y))[:3]
        if r > 110 and g < 40 and b < 40:
            red_pixels.append((x, y))

if red_pixels:
    min_x = min(p[0] for p in red_pixels)
    max_x = max(p[0] for p in red_pixels)
    min_y = min(p[1] for p in red_pixels)
    max_y = max(p[1] for p in red_pixels)
    print(f"Red box bounds: x1={min_x}, y1={min_y}, x2={max_x}, y2={max_y}")
else:
    print("No red pixels found")
