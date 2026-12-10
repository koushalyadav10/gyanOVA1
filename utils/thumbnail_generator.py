"""
Dynamic HD Thumbnail Generator for Prahaar 4.0 LMS.
Generates 1280x720 high-res cover thumbnails for all subjects, chapters, and document types.
Supports:
1. Dedicated PDF Document Thumbnails (Clean paper mockup, red PDF badge, document title, NO photos).
2. Master Faculty Poster Templates (Aditya Ranjan Sir Maths, Jai Sir English, Akash Sir Reasoning,
   Deepak Sharma Sir GS, Pushpendra Sir Science, Combo Orientation) with dynamic Lecture numbers.
3. Fallback modern high-aesthetic thumbnails for remaining chapters.
"""

import os
import re
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont
from typing import Optional, Dict, Any

BASE_DIR = Path(__file__).resolve().parent.parent
THUMB_CACHE_DIR = BASE_DIR / "cache" / "thumbs"
THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
ASSETS_DIR = BASE_DIR / "assets"
POSTERS_DIR = ASSETS_DIR / "posters"
POSTERS_DIR.mkdir(parents=True, exist_ok=True)


def get_font(size: int = 28, bold: bool = True):
    font_names = [
        "arialbd.ttf" if bold else "arial.ttf",
        "segoeuib.ttf" if bold else "segoeui.ttf",
        "DejaVuSans-Bold.ttf" if bold else "DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    ]
    for fn in font_names:
        try:
            return ImageFont.truetype(fn, size)
        except Exception:
            continue
    return ImageFont.load_default()


def generate_pdf_thumb(subject: str, chapter: str, seq: int, filename: str, message_id: int) -> Path:
    """
    Generates a dedicated, highly authentic 1280x720 PDF Document thumbnail.
    Renders a clean white document paper with folded corner, red Acrobat-style badge,
    and clear typography so users instantly distinguish PDFs from video lectures.
    """
    dest = THUMB_CACHE_DIR / f"{message_id}.jpg"
    w, h = 1280, 720

    # Determine document type
    fn_lower = filename.lower()
    if "dpp" in fn_lower or "practice" in fn_lower:
        doc_type = "DPP PRACTICE SHEET"
        badge_color = (220, 38, 38)   # Red
        tag_color = (248, 113, 113)
    elif "notes" in fn_lower or "handwritten" in fn_lower:
        doc_type = "CLASSROOM NOTES"
        badge_color = (185, 28, 28)   # Deep Crimson
        tag_color = (252, 165, 165)
    else:
        doc_type = "OFFICIAL PDF DOCUMENT"
        badge_color = (220, 38, 38)
        tag_color = (254, 202, 202)

    # 1. Dark graphite canvas background
    im = Image.new("RGB", (w, h), (15, 23, 42))
    draw = ImageDraw.Draw(im)

    # Subtle ambient glow
    for r in range(400, 0, -30):
        alpha = int(25 * (1 - r / 400))
        draw.ellipse([640 - r, 360 - int(r * 0.7), 640 + r, 360 + int(r * 0.7)], fill=(30, 41, 59))

    # 2. Main Paper Sheet mockup (white with soft shadow)
    pw, ph = 460, 560
    px1 = (w - pw) // 2
    py1 = (h - ph) // 2 + 10
    px2 = px1 + pw
    py2 = py1 + ph

    # Paper shadow
    draw.rounded_rectangle([px1 + 8, py1 + 8, px2 + 8, py2 + 8], radius=16, fill=(10, 15, 26))
    # Paper base
    draw.rounded_rectangle([px1, py1, px2, py2], radius=16, fill=(248, 250, 252))

    # Top-right folded corner
    fold_sz = 52
    draw.polygon([
        (px2 - fold_sz, py1),
        (px2, py1 + fold_sz),
        (px2 - fold_sz, py1 + fold_sz)
    ], fill=(203, 213, 225))

    # 3. Big Red PDF Badge on Paper
    bw, bh = 140, 56
    bx1 = px1 + 36
    by1 = py1 + 36
    draw.rounded_rectangle([bx1, by1, bx1 + bw, by1 + bh], radius=10, fill=badge_color)

    font_badge = get_font(32, bold=True)
    draw.text((bx1 + 34, by1 + 10), "PDF", fill=(255, 255, 255), font=font_badge)

    # Category Tag beside red badge
    font_tag = get_font(18, bold=True)
    draw.text((bx1 + bw + 18, by1 + 18), doc_type, fill=(100, 116, 139), font=font_tag)

    # 4. Document Title on Paper
    clean_title = re.sub(r'[\r\n_]+', ' ', filename).strip()
    clean_title = re.sub(r'\.pdf$', '', clean_title, flags=re.I)
    if len(clean_title) > 36:
        clean_title = clean_title[:34] + "..."

    font_doc_title = get_font(26, bold=True)
    draw.text((px1 + 36, by1 + bh + 30), clean_title, fill=(15, 23, 42), font=font_doc_title)

    font_sub_info = get_font(18, bold=False)
    draw.text((px1 + 36, by1 + bh + 70), f"{subject} • {chapter}", fill=(71, 85, 105), font=font_sub_info)

    # 5. Simulated printed lines on paper
    line_y = by1 + bh + 120
    for i in range(7):
        lw = pw - 72 if i != 3 else int((pw - 72) * 0.6)
        draw.rounded_rectangle([px1 + 36, line_y, px1 + 36 + lw, line_y + 8], radius=4, fill=(226, 232, 240))
        line_y += 34

    # 6. Paper Footer
    font_footer = get_font(14, bold=True)
    draw.text((px1 + 36, py2 - 40), "PRAHAAR 4.0 STUDY VAULT • PRINT READY", fill=(148, 163, 184), font=font_footer)

    # 7. Top-Left & Top-Right Canvas Badges
    font_top = get_font(20, bold=True)
    # Left pill
    draw.rounded_rectangle([48, 36, 48 + 260, 80], radius=12, fill=(30, 41, 59), outline=(51, 65, 85), width=2)
    draw.text((64, 46), f"📄 {subject[:16].upper()}", fill=(241, 245, 249), font=font_top)

    # Right pill
    draw.rounded_rectangle([w - 48 - 180, 36, w - 48, 80], radius=12, fill=badge_color)
    draw.text((w - 48 - 150, 46), f"DOC {seq:02d}", fill=(255, 255, 255), font=font_top)

    # 8. Bottom Canvas Banner
    draw.rounded_rectangle([48, h - 72, w - 48, h - 28], radius=12, fill=(24, 24, 27, 230), outline=(39, 39, 42), width=1)
    font_bot = get_font(16, bold=False)
    draw.text((68, h - 56), "Click to View Interactive Document • Fast S3 CDN • Direct Download Available", fill=(161, 161, 170), font=font_bot)

    final_img = im.convert("RGB")
    final_img.save(dest, quality=92)
    return dest


def generate_video_thumb_with_poster(subject: str, chapter: str, seq: int, message_id: int) -> Path:
    """
    Renders video thumbnail using the user-provided master posters with dynamic lecture badging.
    """
    dest = THUMB_CACHE_DIR / f"{message_id}.jpg"
    w, h = 1280, 720

    chap_lower = chapter.lower()
    sub_lower = subject.lower()

    poster_file: Optional[Path] = None

    # Match chapter / subject to uploaded posters
    is_master_maths_poster = False
    is_orientation = False
    if "digital sum" in chap_lower:
        p = POSTERS_DIR / "maths_digital_sum.png"
        if not p.exists(): p = POSTERS_DIR / "maths_digital_sum.jpg"
        if p.exists():
            poster_file = p
            is_master_maths_poster = True
    elif "algebra" in chap_lower:
        p = POSTERS_DIR / "maths_algebra.png"
        if p.exists():
            poster_file = p
            is_master_maths_poster = True
    elif "profit" in chap_lower:
        p = POSTERS_DIR / "maths_profit_loss.png"
        if not p.exists(): p = POSTERS_DIR / "maths_profit_loss.jpg"
        if p.exists():
            poster_file = p
            is_master_maths_poster = True
    elif "calculation" in chap_lower or "cube" in chap_lower or "trick" in chap_lower:
        p = POSTERS_DIR / "maths_calculation.png"
        if p.exists():
            poster_file = p
            is_master_maths_poster = True
    elif "quadratic" in chap_lower or "equation" in chap_lower:
        p = POSTERS_DIR / "maths_quadratic.png"
        if p.exists():
            poster_file = p
            is_master_maths_poster = True
    elif "calendar" in chap_lower:
        p = POSTERS_DIR / "reasoning_calendar.jpg"
        if p.exists(): poster_file = p
    elif "geography" in chap_lower:
        p = POSTERS_DIR / "gs_geography.jpg"
        if p.exists(): poster_file = p
    elif "chemistry" in chap_lower or "acid" in chap_lower or "pushpendra" in chap_lower:
        p = POSTERS_DIR / "science_chemistry.jpg"
        if p.exists(): poster_file = p
    elif "grammar" in chap_lower:
        p = POSTERS_DIR / "english_grammar.jpg"
        if p.exists(): poster_file = p
    elif "intro" in chap_lower or "orientation" in chap_lower:
        p = POSTERS_DIR / "prahaar_combo_orientation.jpg"
        if p.exists():
            poster_file = p
            is_orientation = True

    if poster_file and poster_file.exists():
        with Image.open(poster_file) as p_img:
            im = p_img.convert("RGBA").resize((w, h), Image.Resampling.LANCZOS)
    else:
        # Fallback to subject generator
        return generate_default_subject_thumb(subject, chapter, seq, message_id)

    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)

    # 1. Top-Right Glowing Lecture Badge
    bw, bh = 240, 64
    bx1 = w - bw - 36
    by1 = 36
    draw.rounded_rectangle([bx1, by1, bx1 + bw, by1 + bh], radius=16, fill=(15, 23, 42, 235), outline=(56, 189, 248, 255), width=3)
    font_badge = get_font(28, bold=True)
    text_badge = "ORIENTATION" if is_orientation else f"LECTURE {seq:02d}"
    bbox = draw.textbbox((0, 0), text_badge, font=font_badge)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.text((bx1 + (bw - tw) // 2, by1 + (bh - th) // 2 - 2), text_badge, fill=(255, 255, 255), font=font_badge)

    # 2. Bottom-Left Lecture Badge
    if is_orientation:
        # Keep orientation poster clean (no bottom number patch covering teachers)
        pass
    elif is_master_maths_poster:
        # For Lecture 01, the master posters already have original 'LECTURE 01'.
        # For Lecture 02+, dynamically cover the red square with precision so zero background text leaks.
        if "algebra" in chap_lower:
            rx1, ry1, rx2, ry2 = 466, 514, 620, 620
            r_rad = 16
            draw.rounded_rectangle([rx1, ry1, rx2, ry2], radius=r_rad, fill=(145, 12, 12, 255), outline=(195, 20, 20, 255), width=3)
            font_num = get_font(74, bold=True)
            num_str = f"{seq:02d}"
            bbox = draw.textbbox((0, 0), num_str, font=font_num)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            tx = rx1 + (rx2 - rx1 - tw) // 2
            ty = ry1 + (ry2 - ry1 - th) // 2 - 8
            draw.text((tx, ty), num_str, fill=(255, 255, 255, 255), font=font_num)
        elif seq > 1:
            rx1, ry1, rx2, ry2 = 432, 506, 636, 636
            r_rad = 16
            draw.rounded_rectangle([rx1, ry1, rx2, ry2], radius=r_rad, fill=(145, 12, 12, 255), outline=(195, 20, 20, 255), width=3)
            font_num = get_font(74, bold=True)
            num_str = f"{seq:02d}"
            bbox = draw.textbbox((0, 0), num_str, font=font_num)
            tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
            tx = rx1 + (rx2 - rx1 - tw) // 2
            ty = ry1 + (ry2 - ry1 - th) // 2 - 8
            draw.text((tx, ty), num_str, fill=(255, 255, 255, 255), font=font_num)

    elif any(k in chap_lower for k in ["calendar", "geography", "chemistry", "grammar"]):
        # Original posters have DEMO-02 / LECTURE-01 in black capsule
        lx1, ly1 = 150, 545
        lw, lh = 460, 105
        draw.rounded_rectangle([lx1, ly1, lx1 + lw, ly1 + lh], radius=26, fill=(10, 10, 12, 255), outline=(245, 158, 11, 255), width=4)
        font_pill = get_font(46, bold=True)
        txt = f"LECTURE - {seq:02d}"
        t_box = draw.textbbox((0, 0), txt, font=font_pill)
        draw.text((lx1 + (lw - (t_box[2]-t_box[0])) // 2, ly1 + (lh - (t_box[3]-t_box[1])) // 2 - 3), txt, fill=(255, 255, 255), font=font_pill)

    final_img = Image.alpha_composite(im, overlay).convert("RGB")
    final_img.save(dest, quality=92)
    return dest


def generate_default_subject_thumb(subject: str, chapter: str, seq: int, message_id: int) -> Path:
    """Fallback modern high-aesthetic thumbnail for remaining chapters."""
    dest = THUMB_CACHE_DIR / f"{message_id}.jpg"
    sub_lower = subject.lower()

    if "math" in sub_lower:
        bg_color, accent, teacher, icon = (9, 21, 46), (56, 189, 248), "Aditya Ranjan Sir", "📐 MATHS"
    elif "reasoning" in sub_lower:
        bg_color, accent, teacher, icon = (30, 13, 59), (192, 132, 252), "Akash Sir", "🧠 REASONING"
    elif "english" in sub_lower:
        bg_color, accent, teacher, icon = (46, 11, 31), (244, 63, 94), "Jai Sir", "📖 ENGLISH"
    elif "science" in sub_lower or "physics" in sub_lower or "chemistry" in sub_lower or "biology" in sub_lower:
        bg_color, accent, teacher, icon = (6, 38, 29), (52, 211, 153), "Pushpendra Sir / Arti Ma'am", "🔬 SCIENCE"
    elif "polity" in sub_lower or "geography" in sub_lower or "gs" in sub_lower or "gk" in sub_lower:
        bg_color, accent, teacher, icon = (38, 24, 6), (245, 158, 11), "Deepak Sir / Himanshu Sir", "🌍 GS/GK"
    else:
        bg_color, accent, teacher, icon = (24, 24, 27), (228, 228, 231), "Prahaar 4.0 Faculty", "▶ LECTURE"

    w, h = 1280, 720
    im = Image.new("RGBA", (w, h), bg_color)
    draw = ImageDraw.Draw(im)

    # 1. Radial glow
    for r in range(350, 0, -25):
        alpha = int(40 * (1 - r / 350))
        draw.ellipse([640 - r, 320 - (r * 0.7), 640 + r, 320 + (r * 0.7)], fill=(*accent[:3], alpha))

    # 2. Subject Badge (Top-Left)
    draw.rounded_rectangle([48, 40, 48 + 320, 96], radius=16, fill=(10, 10, 12, 200), outline=accent, width=2)
    font_sub = get_font(24, bold=True)
    draw.text((68, 54), icon, fill=accent, font=font_sub)

    # 3. Big 'LECTURE XX' Badge (Top-Right)
    badge_seq_w = 260
    draw.rounded_rectangle([1280 - 48 - badge_seq_w, 40, 1280 - 48, 96], radius=16, fill=accent)
    font_seq = get_font(28, bold=True)
    seq_text = f"LECTURE {seq:02d}"
    bbox = draw.textbbox((0, 0), seq_text, font=font_seq)
    stx = (1280 - 48 - badge_seq_w) + (badge_seq_w - (bbox[2] - bbox[0])) // 2
    draw.text((stx, 52), seq_text, fill=(10, 10, 15), font=font_seq)

    # 4. Center Glowing Play Ring
    cx, cy = 640, 320
    draw.ellipse([cx - 80, cy - 80, cx + 80, cy + 80], fill=(15, 23, 42, 220), outline=accent, width=4)
    draw.polygon([(cx - 20, cy - 35), (cx + 35, cy), (cx - 20, cy + 35)], fill=(255, 255, 255, 255))

    # 5. Bottom Chapter Glass Card
    draw.rounded_rectangle([48, 520, 1280 - 48, 670], radius=20, fill=(10, 10, 14, 230), outline=(255, 255, 255, 30), width=1)
    font_title = get_font(40, bold=True)
    safe_chap = chapter[:32].upper()
    draw.text((80, 545), safe_chap, fill=(255, 255, 255), font=font_title)

    font_teacher = get_font(24, bold=False)
    draw.text((80, 610), f"Prahaar 4.0 Course • {teacher} • Full HD 1080p", fill=accent, font=font_teacher)

    final_img = im.convert("RGB")
    final_img.save(dest, quality=92)
    return dest


def extract_lecture_num(fn: str, fallback_seq: int = 1) -> int:
    m = re.findall(r'\b0*(\d+)\b', fn)
    if m:
        try:
            return int(m[-1])
        except Exception:
            pass
    return fallback_seq


def ensure_thumbnail_for_item(item: dict, force: bool = False) -> Path:
    """Ensures the appropriate high-res cover thumbnail exists based on media type."""
    mid = item.get("message_id")
    dest = THUMB_CACHE_DIR / f"{mid}.jpg"
    if not force and dest.exists() and dest.stat().st_size > 35000:
        return dest

    sub = item.get("subject", "Mathematics")
    chap = item.get("chapter", "General")
    fn = item.get("resolved_filename") or item.get("original_filename") or ""
    raw_seq = item.get("sequence_index", 1)
    seq = extract_lecture_num(fn, raw_seq)
    is_pdf = item.get("is_pdf") or fn.lower().endswith(".pdf") or bool(item.get("mime_type") and "pdf" in item.get("mime_type", ""))

    if is_pdf:
        return generate_pdf_thumb(sub, chap, seq, fn, mid)
    else:
        return generate_video_thumb_with_poster(sub, chap, seq, mid)
