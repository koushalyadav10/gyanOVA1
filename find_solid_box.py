from PIL import Image

im = Image.open("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/assets/posters/maths_algebra_blank.jpg").resize((1280, 720))

# For every x, count how many y pixels (from 520 to 610) are dark red
# The text "LECTURE" will have gaps (white background), but the solid box will have 80-90 consecutive red pixels!
solid_x = []
for x in range(200, 600):
    red_col_count = sum(1 for y in range(520, 615) if im.getpixel((x, y))[0] > 100 and im.getpixel((x, y))[1] < 40 and im.getpixel((x, y))[2] < 40)
    if red_col_count > 80: # 80+ consecutive pixels in column
        solid_x.append(x)

if solid_x:
    print(f"Solid red box X range: {min(solid_x)} to {max(solid_x)}, Width: {max(solid_x)-min(solid_x)}")
    center_x = (min(solid_x) + max(solid_x)) // 2
    print(f"Solid red box Center X: {center_x}")
