from utils.thumbnail_generator import generate_video_thumb_with_poster

for seq in [1, 2, 3, 4]:
    p = generate_video_thumb_with_poster("Mathematics", "Algebra", seq, 9000 + seq)
    print(f"Generated Algebra {seq}: {p}")
