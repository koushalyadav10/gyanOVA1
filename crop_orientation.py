from PIL import Image

im = Image.open("C:/Users/hp/.gemini/antigravity/brain/bbf3d453-3bd7-4754-a458-9a09dd2dd72e/.user_uploaded/media_1795511212123_26f5e1fc.jpg")
# The card thumbnail is from y=410 to y=665
crop = im.crop((0, 410, 460, 665))
crop.resize((1280, 720)).save("C:/Users/hp/.gemini/antigravity/scratch/telegram_course_downloader/assets/posters/prahaar_combo_orientation.jpg", quality=95)
print("Saved orientation poster!")
