"""
HTML Quiz Manager for Prahaar 4.0:
- Parses Telegram .html quiz sheets (both UNIVERSAL_DATA and testData formats)
- Stores them in `html_quizzes` table in courses.db
- Matches each .html quiz to its exact lecture video in `videos`
- Builds sequential Whole Chapter Practice Sheets by merging all chapter quizzes
"""

import os
import re
import json
import zlib
import html as html_lib
import sqlite3
import datetime
from pathlib import Path
from typing import Dict, Any, List, Optional, Tuple


CACHE_HTML_DIR = Path(__file__).resolve().parent.parent / "cache" / "html_quizzes"


def ensure_html_quiz_tables(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS html_quizzes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL UNIQUE,
            message_date TEXT DEFAULT '',
            original_filename TEXT DEFAULT '',
            original_caption TEXT DEFAULT '',
            subject TEXT DEFAULT '',
            chapter TEXT DEFAULT '',
            quiz_label TEXT DEFAULT '',
            lec_num INTEGER DEFAULT 0,
            quiz_num INTEGER DEFAULT 1,
            matched_video_message_id INTEGER DEFAULT NULL,
            time_seconds INTEGER DEFAULT 300,
            total_questions INTEGER DEFAULT 0,
            has_bilingual INTEGER DEFAULT 0,
            questions_json TEXT DEFAULT '[]',
            raw_html_path TEXT DEFAULT '',
            created_at TEXT DEFAULT ''
        );
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS idx_hq_video ON html_quizzes(matched_video_message_id);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_hq_sub_chap ON html_quizzes(subject, chapter);")

    # Ensure cbt_attempts supports video_message_id and quiz_key for per-video & chapter-merged tracking
    cols = {r[1] for r in conn.execute("PRAGMA table_info(cbt_attempts)").fetchall()} if conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='cbt_attempts'"
    ).fetchone() else set()
    if cols:
        if "video_message_id" not in cols:
            conn.execute("ALTER TABLE cbt_attempts ADD COLUMN video_message_id INTEGER DEFAULT NULL;")
        if "quiz_key" not in cols:
            conn.execute("ALTER TABLE cbt_attempts ADD COLUMN quiz_key TEXT DEFAULT '';")


def chapter_quiz_numeric_id(subject: str, chapter: str) -> int:
    """Stable negative integer ID for storing Whole Chapter Practice Sheet attempts in cbt_attempts."""
    key = f"chapter::{subject.strip().lower()}::{chapter.strip().lower()}"
    return -int(zlib.crc32(key.encode("utf-8")) & 0x7FFFFFFF)


def parse_telegram_quiz_html(html_text: str, fallback_title: str = "Practice Quiz") -> Dict[str, Any]:
    """Parses both UNIVERSAL_DATA and testData HTML quiz templates into a unified schema."""
    questions: List[Dict[str, Any]] = []
    time_seconds = 300
    has_bilingual = False
    title = fallback_title

    m_uni = re.search(r"const\s+UNIVERSAL_DATA\s*=\s*(\{.*?\})\s*;", html_text, re.DOTALL)
    m_td = re.search(r"const\s+testData\s*=\s*(\[.*?\])\s*;", html_text, re.DOTALL)

    if m_uni:
        data = json.loads(m_uni.group(1))
        title = (data.get("title") or "").strip() or fallback_title
        time_seconds = int(data.get("time_seconds") or 0) or (len(data.get("questions") or []) * 60)
        has_bilingual = bool(data.get("has_bilingual"))
        for idx, q in enumerate(data.get("questions") or [], 1):
            opts = q.get("options") or []
            # Normalize options list to strings
            norm_opts = [str(o) if o is not None else "" for o in opts]
            q_hi = str(q.get("question_hi") or "").strip()
            if q_hi:
                has_bilingual = True
            questions.append({
                "id": idx,
                "question_en": str(q.get("question_en") or ""),
                "question_hi": q_hi,
                "options": norm_opts,
                "answer": str(q.get("answer") or "").strip(),
                "positive_marks": float(q.get("positive_marks") or 1.0),
                "negative_marks": float(q.get("negative_marks") or 0.0),
                "solution_en": str(q.get("solution_en") or ""),
                "solution_hi": str(q.get("solution_hi") or ""),
                "section_name": str(q.get("section_name") or fallback_title),
            })
    elif m_td:
        arr = json.loads(m_td.group(1))
        for idx, q in enumerate(arr, 1):
            opts = []
            for k in range(1, 6):
                val = q.get(f"option_{k}")
                img = q.get(f"option_image_{k}")
                if val or img:
                    s = str(val or "")
                    if img:
                        s += f' <img src="{html_lib.escape(str(img))}" style="max-width:100%;vertical-align:middle;">'
                    opts.append(s)
            q_en = str(q.get("question") or "")
            for img_k in ("image_link_1", "image_link_2", "image_link_3"):
                if q.get(img_k):
                    q_en += f'<br><img src="{html_lib.escape(str(q[img_k]))}" style="max-width:100%;">'
            sol = str(q.get("solution_text") or "")
            for s_img in ("solution_image_1", "solution_image_2"):
                if q.get(s_img):
                    sol += f'<br><img src="{html_lib.escape(str(q[s_img]))}" style="max-width:100%;">'
            questions.append({
                "id": idx,
                "question_en": q_en,
                "question_hi": "",
                "options": opts,
                "answer": str(q.get("answer") or "").strip(),
                "positive_marks": float(q.get("positive_marks") or 1.0),
                "negative_marks": float(q.get("negative_marks") or 0.0),
                "solution_en": sol,
                "solution_hi": "",
                "section_name": fallback_title,
            })
        time_seconds = max(300, len(questions) * 60)

    return {
        "title": title,
        "time_seconds": time_seconds,
        "total_questions": len(questions),
        "has_bilingual": has_bilingual,
        "questions": questions,
    }


def _extract_lec_and_quiz_num(filename: str, caption: str = "") -> Tuple[int, int, str]:
    """Extracts (lecture_number, quiz_number, clean_stem) from quiz filename/caption."""
    base = re.sub(r"\.html$", "", (filename or "").strip(), flags=re.IGNORECASE)
    m_q = re.search(r"QUIZ\s*(\d+)", base, flags=re.IGNORECASE)
    quiz_num = int(m_q.group(1)) if m_q else 1

    # Remove QUIZ N suffix to get lecture stem
    stem = re.sub(r"\bQUIZ\s*\d*\b", "", base, flags=re.IGNORECASE).strip(" _-:")
    # Find lecture number in stem (e.g. "Algebra 16", "Digital Sum 01", "Idioms & Phrases 05")
    nums = re.findall(r"\b(\d{1,3})\b", stem)
    lec_num = int(nums[-1]) if nums else 0
    clean_stem = re.sub(r"[^a-z0-9]+", " ", stem.lower()).strip()
    return lec_num, quiz_num, clean_stem


def _clean_video_stem(filename: str) -> Tuple[int, str]:
    base = re.sub(r"\.(mp4|mkv|webm|avi|mov)$", "", (filename or "").strip(), flags=re.IGNORECASE)
    base = re.sub(r"^\s*\d+\s*[-_.]+\s*", "", base)  # drop leading sequence prefix like "02 - "
    nums = re.findall(r"\b(\d{1,3})\b", base)
    lec_num = int(nums[-1]) if nums else 0
    clean_stem = re.sub(r"[^a-z0-9]+", " ", base.lower()).strip()
    return lec_num, clean_stem


def infer_subject_chapter_from_caption(caption: str, filename: str = "") -> Tuple[str, str]:
    """Uses Telegram caption Subject/Topic metadata if available."""
    subj = ""
    chap = ""
    if caption:
        m_s = re.search(r"Subject Name[^:\n]*:\s*`?([^\n`]+)`?", caption, re.IGNORECASE)
        if m_s:
            raw_s = m_s.group(1).strip()
            sl = raw_s.lower()
            if "math" in sl:
                subj = "Mathematics"
            elif "english" in sl:
                subj = "English"
            elif "reason" in sl:
                subj = "Reasoning"
            elif "gs" in sl or "decode" in sl or "science" in sl or "static" in sl or "current" in sl:
                subj = "General Studies"
        m_t = re.search(r"Topic Name[^:\n]*:\s*`?([^\n`]+)`?", caption, re.IGNORECASE)
        if m_t:
            chap = m_t.group(1).strip().title()
    return subj, chap


def match_quiz_to_video(
    conn: sqlite3.Connection,
    channel_id: int,
    filename: str,
    caption: str,
    quiz_message_id: int,
    subject_hint: str = "",
    chapter_hint: str = "",
) -> Tuple[Optional[int], str, str, int, int]:
    """
    Finds the best matching video in `videos` for a Telegram .html quiz message.
    Returns (matched_video_message_id, subject, chapter, lec_num, quiz_num).
    """
    lec_num, quiz_num, q_stem = _extract_lec_and_quiz_num(filename, caption)
    cap_sub, cap_chap = infer_subject_chapter_from_caption(caption, filename)
    subj = subject_hint or cap_sub
    chap = chapter_hint or cap_chap

    # Fetch candidate videos from same channel (prefer nearby message_ids or matching subject)
    rows = conn.execute(
        """
        SELECT message_id, subject, chapter, resolved_filename, original_filename, sequence_index
        FROM videos
        WHERE channel_id = ? AND mime_type LIKE 'video/%'
        """,
        (channel_id,),
    ).fetchall()

    best_score = -1
    best_row = None

    q_words = set(q_stem.split())
    for r in rows:
        vid_mid = r[0]
        v_sub = r[1] or ""
        v_chap = r[2] or ""
        v_fn = r[3] or r[4] or ""
        v_lec, v_stem = _clean_video_stem(v_fn)

        score = 0
        # 1. Exact/strong stem match
        if q_stem and v_stem:
            if q_stem == v_stem:
                score += 120
            elif q_stem in v_stem or v_stem in q_stem:
                score += 80
            else:
                v_words = set(v_stem.split())
                overlap = len(q_words & v_words)
                if overlap >= 2:
                    score += overlap * 20

        # 2. Subject & Chapter alignment
        if subj and v_sub.lower() == subj.lower():
            score += 30
        if chap and v_chap.lower() == chap.lower():
            score += 40
        elif chap and (chap.lower() in v_chap.lower() or v_chap.lower() in chap.lower()):
            score += 20

        # 3. Lecture number match
        if lec_num > 0 and v_lec == lec_num:
            score += 35

        # 4. Telegram message proximity (bot posts video + PDF + quiz together!)
        dist = abs(quiz_message_id - vid_mid)
        if dist <= 5:
            score += 50
        elif dist <= 15:
            score += 30
        elif dist <= 40:
            score += 10

        if score > best_score:
            best_score = score
            best_row = r

    if best_row and best_score >= 45:
        return best_row[0], (best_row[1] or subj), (best_row[2] or chap), lec_num, quiz_num

    return None, subj, chap, lec_num, quiz_num


def upsert_html_quiz(
    conn: sqlite3.Connection,
    channel_id: int,
    message_id: int,
    message_date: str,
    original_filename: str,
    original_caption: str,
    html_text: str,
    subject_hint: str = "",
    chapter_hint: str = "",
) -> Dict[str, Any]:
    ensure_html_quiz_tables(conn)
    CACHE_HTML_DIR.mkdir(parents=True, exist_ok=True)
    raw_path = CACHE_HTML_DIR / f"{message_id}.html"
    raw_path.write_text(html_text, encoding="utf-8")

    quiz_label = re.sub(r"\.html$", "", (original_filename or f"Quiz {message_id}"), flags=re.IGNORECASE).strip()
    parsed = parse_telegram_quiz_html(html_text, fallback_title=quiz_label)
    matched_vid, subj, chap, lec_num, quiz_num = match_quiz_to_video(
        conn, channel_id, original_filename, original_caption, message_id, subject_hint, chapter_hint
    )
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    conn.execute(
        """
        INSERT INTO html_quizzes (
            channel_id, message_id, message_date, original_filename, original_caption,
            subject, chapter, quiz_label, lec_num, quiz_num, matched_video_message_id,
            time_seconds, total_questions, has_bilingual, questions_json, raw_html_path, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT(message_id) DO UPDATE SET
            subject = excluded.subject,
            chapter = excluded.chapter,
            quiz_label = excluded.quiz_label,
            lec_num = excluded.lec_num,
            quiz_num = excluded.quiz_num,
            matched_video_message_id = excluded.matched_video_message_id,
            time_seconds = excluded.time_seconds,
            total_questions = excluded.total_questions,
            has_bilingual = excluded.has_bilingual,
            questions_json = excluded.questions_json,
            raw_html_path = excluded.raw_html_path
        """,
        (
            channel_id,
            message_id,
            message_date,
            original_filename,
            original_caption,
            subj,
            chap,
            quiz_label,
            lec_num,
            quiz_num,
            matched_vid,
            parsed["time_seconds"],
            parsed["total_questions"],
            1 if parsed["has_bilingual"] else 0,
            json.dumps(parsed["questions"], ensure_ascii=False),
            str(raw_path),
            now_iso,
        ),
    )
    conn.commit()
    return {
        "message_id": message_id,
        "quiz_label": quiz_label,
        "subject": subj,
        "chapter": chap,
        "matched_video_message_id": matched_vid,
        "total_questions": parsed["total_questions"],
    }


def get_chapter_merged_quiz(conn: sqlite3.Connection, subject: str, chapter: str) -> Optional[Dict[str, Any]]:
    ensure_html_quiz_tables(conn)
    rows = conn.execute(
        """
        SELECT message_id, quiz_label, lec_num, quiz_num, time_seconds, has_bilingual, questions_json
        FROM html_quizzes
        WHERE subject = ? AND chapter = ?
        ORDER BY lec_num ASC, quiz_num ASC, message_id ASC
        """,
        (subject, chapter),
    ).fetchall()
    if not rows:
        return None

    merged_questions: List[Dict[str, Any]] = []
    total_time = 0
    has_bi = False
    q_idx = 1
    for r in rows:
        total_time += int(r[4] or 300)
        if r[5]:
            has_bi = True
        try:
            qs = json.loads(r[6] or "[]")
        except Exception:
            qs = []
        for q in qs:
            item = dict(q)
            item["id"] = q_idx
            item["section_name"] = r[1] or chapter
            merged_questions.append(item)
            q_idx += 1

    return {
        "quiz_id": chapter_quiz_numeric_id(subject, chapter),
        "quiz_key": f"chapter::{subject}::{chapter}",
        "title": f"{chapter} — Whole Chapter Practice Sheet",
        "subject": subject,
        "chapter": chapter,
        "quiz_count": len(rows),
        "time_seconds": total_time,
        "total_questions": len(merged_questions),
        "has_bilingual": has_bi,
        "questions": merged_questions,
    }
