from PIL import Image

im = Image.open("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/assets/posters/maths_algebra_blank.jpg").resize((1280, 720))

# Save crops at various x positions
im.crop((300, 480, 550, 650)).save("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/cache/thumbs/crop_300_550.jpg")
im.crop((350, 480, 500, 650)).save("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/cache/thumbs/crop_box.jpg")

# Find bounding box of red area by checking color difference
# The red box has high R, low G, low B
pixels = []
for y in range(480, 650):
    for x in range(300, 600):
        r, g, b = im.getpixel((x, y))[:3]
        if r > 100 and g < 40 and b < 40:
            pixels.append((x, y))

print("Red pixels count:", len(pixels))
if pixels:
    xs = [p[0] for p in pixels]
    ys = [p[1] for p in pixels]
    print(f"X: {min(xs)} -> {max(xs)}, Y: {min(ys)} -> {max(ys)}")
    print(f"Center: X={(min(xs)+max(xs))//2}, Y={(min(ys)+max(ys))//2}")
