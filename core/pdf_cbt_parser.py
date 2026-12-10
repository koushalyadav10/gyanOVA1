"""
PDF-to-CBT Visual Question Cropper & Answer Key Extractor.
Converts Maths/Reasoning/GS practice sheets, DPPs, and selection sheets into
pixel-perfect question images + extracted answer keys for TCS iON CBT simulation.
"""

import json
import re
from pathlib import Path
from typing import Dict, List, Optional, Tuple, Any
import fitz  # PyMuPDF


_Q_NUM_RE = re.compile(r"^(?:Q\.?\s*(\d{1,3})[\.\)]?|(\d{1,3})[\.\)])$", re.IGNORECASE)
_ANS_PAIR_RE = re.compile(r"(?<!\d)(\d{1,3})(?:\.\s*|[ \t]*)\(([a-dA-D])\)")
_SOL_INLINE_RE = re.compile(r"(?:Sol(?:ution)?|Ans(?:wer)?)\s*[:\.\-]?\s*\(([a-dA-D])\)", re.IGNORECASE)


def _clip_text(page: fitz.Page, words: List[tuple], rect: fitz.Rect, ocr_used: bool) -> str:
    """Returns text inside rect; falls back to OCR word boxes on scanned pages."""
    if not ocr_used:
        txt = page.get_text("text", clip=rect) or ""
        if txt.strip():
            return txt
    in_box = [w for w in words if rect.contains(((w[0] + w[2]) / 2.0, (w[1] + w[3]) / 2.0))]
    in_box.sort(key=lambda w: (round(w[1] / 6.0), w[0]))
    lines: List[str] = []
    cur_y = None
    cur_line: List[str] = []
    for w in in_box:
        if cur_y is None or abs(w[1] - cur_y) <= 6.5:
            cur_line.append(w[4])
            if cur_y is None:
                cur_y = w[1]
        else:
            lines.append(" ".join(cur_line))
            cur_line = [w[4]]
            cur_y = w[1]
    if cur_line:
        lines.append(" ".join(cur_line))
    return "\n".join(lines)


_SYMBOL_TRANS = str.maketrans({
    "\uf0d6": "√",
    "\uf02d": "-",
    "\uf02b": "+",
    "\uf0b1": "±",
    "\uf03d": "=",
    "\uf0b4": "×",
    "\uf0b8": "÷",
    "\uf0a3": "≤",
    "\uf0b3": "≥",
    "\uf0b9": "≠",
})


_OPT_LABEL_RE = re.compile(r"^(?:\(([a-dA-D])\)|([a-dA-D])[\.\)])$")


def _detect_marked_option_color(
    page: fitz.Page,
    box_rect: fitz.Rect,
    label_boxes: Dict[str, List[float]],
) -> str:
    """Detects a teacher's red/green checkmark on smartboard option pills (a)-(d)."""
    if not label_boxes:
        return ""
    try:
        from PIL import Image
        import io
        all_b = list(label_boxes.values())
        oy0 = max(box_rect.y0, min(b[1] for b in all_b) - 16.0)
        oy1 = min(box_rect.y1, max(b[3] for b in all_b) + 16.0)
        if oy1 <= oy0 + 10.0:
            return ""
        clip = fitz.Rect(box_rect.x0, oy0, box_rect.x1, oy1)
        pix = page.get_pixmap(matrix=fitz.Matrix(1.0, 1.0), clip=clip, alpha=False)
        img = Image.open(io.BytesIO(pix.tobytes("png"))).convert("RGB")
        px = img.load()
        w_img, h_img = img.size

        scores: Dict[str, int] = {}
        row_ys = sorted({round(b[1], 1) for b in all_b})
        for k, b in label_boxes.items():
            same_row_left = [ob[2] for ob in all_b if abs(ob[1] - b[1]) <= 12.0 and ob[2] < b[0]]
            same_row_right = [ob[0] for ob in all_b if abs(ob[1] - b[1]) <= 12.0 and ob[0] > b[0]]
            rx0 = max(int((max(same_row_left) + 4 if same_row_left else box_rect.x0) - clip.x0), int(b[0] - clip.x0 - 65))
            rx1 = min(w_img, int((min(same_row_right) - 4 if same_row_right else box_rect.x1) - clip.x0))
            ry0 = max(0, int(b[1] - clip.y0 - 18))
            next_rows = [ry for ry in row_ys if ry > b[1] + 10.0]
            ry1 = min(h_img, int((min(next_rows) - 4 if next_rows else oy1) - clip.y0))
            cnt = 0
            for y in range(ry0, ry1):
                for x in range(rx0, rx1):
                    r, g, bl = px[x, y]
                    if (r > 150 and r - max(g, bl) >= 65) or (g > 125 and g - max(r, bl) >= 45):
                        cnt += 1
            scores[k] = cnt

        ranked = sorted(scores.items(), key=lambda kv: kv[1], reverse=True)
        if ranked and ranked[0][1] >= 15:
            second = ranked[1][1] if len(ranked) > 1 else 0
            if ranked[0][1] >= max(15, second * 1.8):
                return ranked[0][0]
    except Exception:
        pass
    return ""


def _extract_options_spatial(
    words: List[tuple],
    drawings: List[fitz.Rect],
    box_rect: fitz.Rect,
    box_txt: str,
) -> Tuple[Dict[str, str], Dict[str, List[float]], Dict[str, Any]]:
    """
    Layout-aware 2D option extractor using PyMuPDF word & vector-drawing coordinates.
    Returns (options_text, option_rects_for_image_render, options_meta).
    """
    box_words = [w for w in words if fitz.Rect(w[:4]).intersects(box_rect)]
    label_hits: List[Tuple[str, tuple]] = []
    for w in box_words:
        txt = w[4].strip()
        m = _OPT_LABEL_RE.match(txt)
        if m:
            key = (m.group(1) or m.group(2)).lower()
            label_hits.append((key, w))

    # Fallback for Vidyagram / Smartboard standalone 'a', 'b', 'c', 'd' labels
    if len(label_hits) < 2:
        standalone_hits = []
        for w in box_words:
            ch = w[4].strip().lower()
            if ch not in ("a", "b", "c", "d") or w[1] <= box_rect.y0 + 18.0:
                continue
            # Ignore English article 'a'/'A' inside a sentence (e.g. "If a book..." or "A shopkeeper...")
            if ch == "a":
                has_left = any(abs(ow[1] - w[1]) <= 6.0 and 0.0 < (w[0] - ow[2]) < 28.0 for ow in box_words)
                is_cap_article = (
                    w[4].strip() == "A"
                    and any(
                        abs(ow[1] - w[1]) <= 6.0 and 0.0 < (ow[0] - w[2]) < 25.0 and ow[4][:1].islower()
                        for ow in box_words
                    )
                )
                if has_left or is_cap_article:
                    continue
            standalone_hits.append((ch, w))
        if len(standalone_hits) >= 2 and any(k in ("b", "c", "d") for k, _ in standalone_hits):
            label_hits = standalone_hits

    # Keep the last sequence starting at 'a'
    label_map: Dict[str, tuple] = {}
    if label_hits:
        last_a = None
        for idx, (k, _) in enumerate(label_hits):
            if k == "a":
                last_a = idx
        seq = label_hits[last_a:] if last_a is not None else label_hits
        for k, w in seq:
            if k not in label_map:
                label_map[k] = w

    # Complete 2x2 smartboard grid whenever >= 2 corner badges are found on wide boxes (width >= 450pt)
    if (box_rect.x1 - box_rect.x0) >= 450.0 and 2 <= len(label_map) < 4:
        # Infer from 2 diagonal or 2 same-row / same-col badges
        def _synth(ch: str, x0: float, y0: float, ref: tuple) -> tuple:
            w_ref = max(16.0, ref[2] - ref[0])
            h_ref = max(16.0, ref[3] - ref[1])
            return (x0, y0, x0 + w_ref, y0 + h_ref, ch, ref[5], ref[6], 0)

        if "a" in label_map and "d" in label_map and "b" not in label_map and "c" not in label_map:
            a, d = label_map["a"], label_map["d"]
            if d[0] > a[0] + 120.0 and d[1] > a[1] + 25.0:
                label_map["b"] = _synth("b", d[0], a[1], a)
                label_map["c"] = _synth("c", a[0], d[1], d)
        elif "b" in label_map and "c" in label_map and "a" not in label_map and "d" not in label_map:
            b, c = label_map["b"], label_map["c"]
            if b[0] > c[0] + 120.0 and c[1] > b[1] + 25.0:
                label_map["a"] = _synth("a", c[0], b[1], b)
                label_map["d"] = _synth("d", b[0], c[1], c)
        elif "c" in label_map and "d" in label_map and "a" not in label_map and "b" not in label_map:
            c, d = label_map["c"], label_map["d"]
            if d[0] > c[0] + 120.0 and c[1] - 74.0 > box_rect.y0 + 30.0:
                label_map["a"] = _synth("a", c[0], c[1] - 74.0, c)
                label_map["b"] = _synth("b", d[0], d[1] - 74.0, d)
        elif "a" in label_map and "b" in label_map and "c" not in label_map and "d" not in label_map:
            a, b = label_map["a"], label_map["b"]
            if b[0] > a[0] + 120.0 and a[1] + 74.0 < box_rect.y1 - 15.0:
                label_map["c"] = _synth("c", a[0], a[1] + 74.0, a)
                label_map["d"] = _synth("d", b[0], b[1] + 74.0, b)
        elif "a" in label_map and "c" in label_map and "b" not in label_map and "d" not in label_map:
            a, c = label_map["a"], label_map["c"]
            if c[1] > a[1] + 25.0:
                xr = min(box_rect.x1 - 120.0, a[0] + 325.0)
                label_map["b"] = _synth("b", xr, a[1], a)
                label_map["d"] = _synth("d", xr, c[1], c)
        elif "b" in label_map and "d" in label_map and "a" not in label_map and "c" not in label_map:
            b, d = label_map["b"], label_map["d"]
            if d[1] > b[1] + 25.0:
                xl = max(box_rect.x0 + 10.0, b[0] - 325.0)
                label_map["a"] = _synth("a", xl, b[1], b)
                label_map["c"] = _synth("c", xl, d[1], d)

    # Infer missing 4th corner on a 2x2 grid (common when OCR misses one dark-blue circular badge)
    if len(label_map) == 3:
        missing = ({"a", "b", "c", "d"} - set(label_map.keys())).pop()
        pair = {"a": ("c", "b"), "b": ("d", "a"), "c": ("a", "d"), "d": ("b", "c")}[missing]
        xk_col, yk_row = label_map[pair[0]], label_map[pair[1]]
        if abs(yk_row[1] - xk_col[1]) > 18.0 and abs(yk_row[0] - xk_col[0]) > 50.0:
            label_map[missing] = (
                xk_col[0],
                yk_row[1],
                xk_col[2],
                yk_row[3],
                missing,
                yk_row[5],
                yk_row[6],
                0,
            )

    # Fallback for 2x2 smartboard option grids when OCR misses one or more circular badges (e.g. 0, 1, 2, or 3 badges detected)
    if len(label_map) < 4 and box_words:
        stem_end_y = max((w[3] for w in box_words if w[4].strip().endswith(("?", ":")) and w[1] < box_rect.y0 + 220), default=box_rect.y0 + 80.0)
        cand_words = [
            w for w in box_words
            if w[1] > stem_end_y + 12.0
            and w[4].strip().lower() not in ("a", "b", "c", "d")
            and not (w[1] > box_rect.y1 - 45.0 and w[0] > box_rect.x1 - 75.0 and re.match(r"^\d{1,3}$", w[4].strip()))
        ]
        # Cluster cand_words into y-rows (tolerance 14pt)
        rows_2d: List[List[tuple]] = []
        for cw in sorted(cand_words, key=lambda x: (x[1], x[0])):
            if cw[4].strip().lower() in ("a", "b", "c", "d"):
                continue
            if not rows_2d or abs(cw[1] - rows_2d[-1][0][1]) > 14.0:
                rows_2d.append([cw])
            else:
                rows_2d[-1].append(cw)
        # Keep rows that clearly split into left-half and right-half (gap >= 140pt)
        split_rows = []
        mid_x = box_rect.x0 + (box_rect.x1 - box_rect.x0) * 0.45
        for rw in rows_2d:
            left_w = [w for w in rw if w[0] < mid_x]
            right_w = [w for w in rw if w[0] >= mid_x]
            if left_w and right_w:
                split_rows.append((left_w, right_w))
        if len(split_rows) == 2 and 35.0 <= (split_rows[1][0][0][1] - split_rows[0][0][0][1]) <= 130.0:
            (r1l, r1r), (r2l, r2r) = split_rows
            def _mk_lbl(ch: str, grp: List[tuple]) -> tuple:
                gx0 = min(w[0] for w in grp)
                gy0 = min(w[1] for w in grp)
                gy1 = max(w[3] for w in grp)
                return (max(box_rect.x0, gx0 - 38.0), gy0, max(box_rect.x0 + 4.0, gx0 - 10.0), gy1, ch, 0, 0, 0)
            label_map = {
                "a": _mk_lbl("a", r1l),
                "b": _mk_lbl("b", r1r),
                "c": _mk_lbl("c", r2l),
                "d": _mk_lbl("d", r2r),
            }

    if len(label_map) < 2:
        # Fallback to text-only regex if spatial labels didn't match
        fallback_txt = _extract_options_from_box(box_txt)
        status = "complete" if len(fallback_txt) >= 4 else ("partial" if fallback_txt else "needs_review")
        return fallback_txt, {}, {"status": status, "mode": "text" if fallback_txt else "none", "extracted_count": len(fallback_txt)}

    all_labels = list(label_map.values())
    row_ys = sorted({round(lw[1], 1) for lw in all_labels})

    options_text: Dict[str, str] = {}
    option_rects: Dict[str, List[float]] = {}
    modes_used = set()

    for k in ("a", "b", "c", "d"):
        lw = label_map.get(k)
        if not lw:
            continue
        lx0, ly0, lx1, ly1 = lw[0], lw[1], lw[2], lw[3]

        # Horizontal bounds: right of label up to next label on same row (or box_rect.x1)
        vx0 = lx1 + 1.0
        same_row_right = [ow[0] for ow in all_labels if abs(ow[1] - ly0) <= 10.0 and ow[0] > lx1]
        vx1 = min(same_row_right) - 3.0 if same_row_right else box_rect.x1

        # Vertical bounds: adapt padding to actual row spacing so tight rows (12pt) don't clip
        # while tall stacked-fraction rows (25pt+) capture numerators without touching stem text.
        prev_rows = [ry for ry in row_ys if ry < ly0 - 10.0]
        next_rows = [ry for ry in row_ys if ry > ly0 + 10.0]
        if prev_rows:
            gap_above = ly0 - max(prev_rows)
            vy0 = max(box_rect.y0, ly0 - (8.0 if gap_above >= 22.0 else 2.5))
        else:
            # First option row: keep tight (-3pt) unless a math numerator/drawing sits right above ly0
            has_stacked_top = any(
                (vx0 - 1.0 <= w[0] <= vx1) and (ly0 - 8.5 <= w[1] < ly0 - 2.0) and (w[3] >= ly0 - 1.5)
                for w in box_words
            ) or any(
                dr.x0 >= vx0 - 2.0 and dr.x1 <= vx1 + 2.0 and (ly0 - 8.5 <= dr.y0 < ly0)
                for dr in drawings
            )
            vy0 = max(box_rect.y0, ly0 - (8.5 if has_stacked_top else 3.0))

        if next_rows:
            gap_below = min(next_rows) - ly0
            vy1 = min(box_rect.y1, min(next_rows) - (6.0 if gap_below >= 22.0 else 1.5))
        else:
            vy1 = min(box_rect.y1, ly1 + 18.0)
        if vy1 <= vy0 + 4.0:
            vy1 = min(box_rect.y1, ly1 + 10.0)

        search_rect = fitz.Rect(vx0 - 1.0, vy0, vx1, vy1)
        val_words = [
            w for w in box_words
            if search_rect.contains(((w[0] + w[2]) / 2.0, (w[1] + w[3]) / 2.0))
            and w[4].replace("\u200b", "").strip() != ""
        ]
        val_drawings = [
            dr for dr in drawings
            if dr.intersects(search_rect)
            and dr.x0 >= vx0 - 4.0 and dr.x1 <= vx1 + 4.0
        ]

        # Clean text reconstruction
        val_words_sorted = sorted(val_words, key=lambda w: (round(w[1] / 6.0), w[0]))
        raw_joined = " ".join(w[4].replace("\u200b", "").strip() for w in val_words_sorted).translate(_SYMBOL_TRANS)
        clean_txt = re.sub(r"\s+", " ", raw_joined).strip()

        # Detect 2D math / vector symbols (e.g., √ paths, stacked fractions, zero-width equation markers)
        has_zwsp = any("\u200b" in w[4] for w in box_words if search_rect.intersects(fitz.Rect(w[:4])))
        y_span = (max(w[1] for w in val_words) - min(w[1] for w in val_words)) if len(val_words) >= 2 else 0.0
        needs_img = bool(val_drawings) or (y_span > 6.5) or has_zwsp or (not clean_txt)

        if clean_txt:
            options_text[k] = clean_txt

        if needs_img:
            rects_to_union = [fitz.Rect(w[:4]) for w in val_words] + val_drawings
            if rects_to_union:
                ux0 = max(vx0 - 2.5, min(r.x0 for r in rects_to_union) - 3.5)
                uy0 = max(box_rect.y0, min(r.y0 for r in rects_to_union) - 3.0)
                ux1 = min(vx1, max(r.x1 for r in rects_to_union) + 4.5)
                uy1 = min(box_rect.y1, max(r.y1 for r in rects_to_union) + 4.0)
            else:
                ux0, uy0, ux1, uy1 = vx0, max(box_rect.y0, ly0 - 4.5), vx1, min(box_rect.y1, ly1 + 5.0)
            if ux1 > ux0 + 2.0 and uy1 > uy0 + 2.0:
                option_rects[k] = [round(ux0, 1), round(uy0, 1), round(ux1, 1), round(uy1, 1)]
                modes_used.add("image")
        else:
            modes_used.add("text")

    found_count = len(set(options_text.keys()) | set(option_rects.keys()))
    status = "complete" if found_count >= 4 else ("partial" if found_count >= 2 else "needs_review")
    mode = "mixed" if len(modes_used) > 1 else (next(iter(modes_used)) if modes_used else "none")
    min_opt_y = min((lw[1] for lw in all_labels), default=None)
    max_opt_y = max((lw[3] for lw in all_labels), default=None)
    meta = {
        "status": status,
        "mode": mode,
        "extracted_count": found_count,
        "min_opt_y": min_opt_y,
        "max_opt_y": max_opt_y,
        "label_boxes": {k: [round(v[0], 1), round(v[1], 1), round(v[2], 1), round(v[3], 1)] for k, v in label_map.items()},
    }
    return options_text, option_rects, meta


def _extract_options_from_box(box_txt: str) -> Dict[str, str]:
    """Extracts actual (a)-(d) option text values from a cropped question box."""
    cleaned = (box_txt or "").translate(_SYMBOL_TRANS)
    opts: Dict[str, str] = {}

    # Pattern 1: (a) val  (b) val  or  a) val  b) val
    matches = list(re.finditer(r"(?:^|[\s\t])\(?([a-dA-D])\)\s*", cleaned))
    if len(matches) >= 2:
        # Keep the last sequence starting with 'a' so question-body '(a)' references don't confuse it
        last_a_idx = None
        for idx, m in enumerate(matches):
            if m.group(1).lower() == "a":
                last_a_idx = idx
        seq = matches[last_a_idx:] if last_a_idx is not None else matches
        for i, m in enumerate(seq):
            key = m.group(1).lower()
            start = m.end()
            end = seq[i + 1].start() if i + 1 < len(seq) else len(cleaned)
            val = re.sub(r"\s+", " ", cleaned[start:end]).strip()
            if val and len(val) <= 140 and key not in opts:
                opts[key] = val
        if len(opts) >= 3:
            return opts

    # Pattern 2: Standalone option letters on separate lines (e.g. Vidyagram: a\n25\nb\n24\nc\n26\nd\n23)
    opts = {}
    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip()]
    for i, ln in enumerate(lines[:-1]):
        if ln.lower() in ("a", "b", "c", "d") and ln.lower() not in opts:
            val = lines[i + 1]
            if val.lower() not in ("a", "b", "c", "d") and len(val) <= 140:
                opts[ln.lower()] = val
    return opts if len(opts) >= 3 else {}


def _cluster_columns(hits: List[Tuple[float, float, int]], tol: float = 24.0) -> List[Tuple[float, List[Tuple[float, float, int]]]]:
    """Groups (x0, y0, q_num) hits into left-to-right columns by x0."""
    if not hits:
        return []
    sorted_by_x = sorted(hits, key=lambda h: h[0])
    cols: List[List[Tuple[float, float, int]]] = []
    for h in sorted_by_x:
        if not cols:
            cols.append([h])
        else:
            col_x = sum(item[0] for item in cols[-1]) / len(cols[-1])
            if abs(h[0] - col_x) <= tol:
                cols[-1].append(h)
            else:
                cols.append([h])
    result = []
    for c in cols:
        avg_x = sum(item[0] for item in c) / len(c)
        c_sorted = sorted(c, key=lambda item: item[1])
        result.append((avg_x, c_sorted))
    result.sort(key=lambda pair: pair[0])
    return result


def _is_answer_key_page(text: str, words: List[tuple]) -> bool:
    """Detects dedicated Answer Key / Solution-only pages without skipping mixed question+key pages."""
    low = text.lower()
    stripped = _ANS_PAIR_RE.sub("", low)
    real_opt_cd = stripped.count("(c)") + stripped.count("(d)") + stripped.count("c)") + stripped.count("d)")
    if ("answer key" in low or "उत्तर कुंजी" in low) and real_opt_cd < 2:
        return True
    pairs = _ANS_PAIR_RE.findall(text)
    has_standalone_opt = all(bool(re.search(rf"(?m)^{ch}\s*$", low)) for ch in ("a", "b", "c"))
    if len(pairs) >= 6:
        opt_count = stripped.count("(a)") + stripped.count("(b)") + stripped.count("(c)") + stripped.count("(d)")
        if opt_count < 4 and not has_standalone_opt:
            return True
    if len(pairs) >= 4 and real_opt_cd < 2 and not has_standalone_opt:
        return True
    if len(re.findall(r"(?:^|\s)(?:sol|solution)\b", low)) >= 3 and real_opt_cd < 2 and not has_standalone_opt:
        return True
    return False


def parse_document_for_cbt(
    doc_path: Path,
    cache_dir: Path,
    title: str = "",
    progress_cb: Optional[Any] = None,
) -> Dict[str, Any]:
    """Unified entry point supporting .pdf, .ppt, and .pptx documents."""
    ext = doc_path.suffix.lower()
    if ext in (".ppt", ".pptx"):
        from core.document_ingestor import convert_ppt_to_pdf
        if progress_cb:
            progress_cb(0, 1, "converting")
        pdf_path, slide_notes = convert_ppt_to_pdf(doc_path, cache_dir / "converted")
        return parse_pdf_for_cbt(
            pdf_path,
            cache_dir,
            title=title or doc_path.name,
            slide_notes=slide_notes,
            source_type=ext.lstrip("."),
            progress_cb=progress_cb,
        )
    return parse_pdf_for_cbt(
        doc_path,
        cache_dir,
        title=title or doc_path.name,
        source_type="pdf",
        progress_cb=progress_cb,
    )


def parse_pdf_for_cbt(
    pdf_path: Path,
    cache_dir: Path,
    title: str = "",
    slide_notes: Optional[Dict[int, str]] = None,
    source_type: str = "pdf",
    progress_cb: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Parses a PDF into numbered question crops + options + answer key + validation + manifest.json.
    Supports native text PDFs, scanned PDFs (via RapidOCR), multi-column layouts,
    cross-page question/option stitching, and multi-section numbering.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = cache_dir / "manifest.json"
    if manifest_path.exists():
        try:
            data = json.loads(manifest_path.read_text(encoding="utf-8"))
            if (
                data.get("status") == "success"
                and data.get("parser_version") == 10
                and data.get("mode") in ("questions", "notes_only")
            ):
                return data
        except Exception:
            pass

    doc = fitz.open(str(pdf_path))
    answer_key: Dict[int, str] = {}
    if slide_notes:
        for _sidx, ntxt in slide_notes.items():
            for q_str, ans_ch in _ANS_PAIR_RE.findall(ntxt):
                qn = int(q_str)
                if 1 <= qn <= 999 and qn not in answer_key:
                    answer_key[qn] = ans_ch.lower()

    questions_raw: List[Dict[str, Any]] = []
    seen_section_qs = set()
    section_idx = 0
    section_q_count = 0
    pending_q: Optional[Dict[str, Any]] = None
    ocr_pages: List[int] = []
    ocr_attempts = 0
    total_pages = len(doc)

    # Pre-check whether this is a text-based PDF so we don't load RapidOCR
    # just for image-only cover/back-cover pages!
    sample_word_count = 0
    sample_text_pages = 0
    for si in range(min(6, total_pages)):
        sw = len(doc[si].get_text("words") or [])
        sample_word_count += sw
        if sw >= 15:
            sample_text_pages += 1
    doc_has_text = (sample_text_pages >= 2) or (sample_word_count >= 50)

    for page_idx in range(total_pages):
        if progress_cb and (page_idx == 0 or (page_idx + 1) % 3 == 0 or page_idx + 1 == total_pages):
            progress_cb(page_idx + 1, total_pages, "parsing")
        page = doc[page_idx]
        text = page.get_text("text") or ""
        words = page.get_text("words") or []
        page_ocr = False

        max_probe_ocr = 14 if len(doc) <= 50 else 4
        if (not doc_has_text) and len(words) < 10 and len(page.get_images()) > 0 and (ocr_attempts < max_probe_ocr or len(questions_raw) > 0):
            ocr_attempts += 1
            try:
                from core.document_ingestor import ocr_page_words
                ocr_txt, ocr_words = ocr_page_words(page)
                if len(ocr_words) >= 6:
                    text = ocr_txt
                    words = ocr_words
                    page_ocr = True
                    ocr_pages.append(page_idx)
            except Exception:
                pass
        page_drawings = [
            d["rect"] for d in (page.get_drawings() or [])
            if d.get("rect")
            and 1.0 <= d["rect"].width < 120.0
            and 0.5 <= d["rect"].height < 45.0
            and not (d["rect"].width > 80.0 and d["rect"].height < 2.5)
            and not (d["rect"].height > 25.0 and d["rect"].width < 2.5)
        ]

        # Always harvest any answer pairs on the page
        for q_str, ans_ch in _ANS_PAIR_RE.findall(text):
            qn = int(q_str)
            if 1 <= qn <= 999 and qn not in answer_key:
                answer_key[qn] = ans_ch.lower()

        if _is_answer_key_page(text, words):
            continue

        # Skip cover / index pages (never skip if page has actual question/option markers)
        if page_idx <= 1 and ("INDEX" in text.upper() or (len(text.strip()) < 80 and not re.search(r"\(?[aA]\)|(?:^|\s)(?:Q\.?\s*)?1[\.\)]", text))):
            continue

        pw, ph = page.rect.width, page.rect.height
        # If an "ANSWER KEY" section starts partway down a question page (e.g. page 8 of ClassRoom Sheet),
        # only parse questions ABOVE that header so questions 24..35 are preserved!
        ak_y_limit = ph - 30.0
        for iw, w in enumerate(words[:-1]):
            if w[4].strip().upper() == "ANSWER" and words[iw + 1][4].strip().upper().startswith("KEY") and w[1] > 60.0:
                ak_y_limit = min(ak_y_limit, w[1] - 6.0)
                break

        hits: List[Tuple[float, float, int]] = []
        for idx_w, w in enumerate(words):
            x0, y0, x1, y1, wtxt, b_no, l_no, w_no = w[0], w[1], w[2], w[3], w[4].strip(), w[5], w[6], w[7]
            if w_no > 1:
                continue
            m = _Q_NUM_RE.match(wtxt)
            if not m:
                continue
            if y0 < 30 or y0 > ak_y_limit or x0 > pw * 0.9:
                continue
            # Skip Examples ("Ex 01.", "Ex. 1", "Example 1.") so solved examples are excluded from CBT
            prev_w = words[idx_w - 1][4].strip().lower() if idx_w > 0 else ""
            if prev_w in ("ex", "ex.", "example", "eg", "e.g."):
                continue
            qn = int(m.group(1) or m.group(2))
            if 1 <= qn <= 999:
                # On wide landscape smartboard OCR slides (>= 900pt), only accept 'Q.'-prefixed hits once Q.-style slides are detected
                if page_ocr and pw >= 900.0 and pw > ph * 1.3 and not wtxt.upper().startswith("Q"):
                    if x0 < pw * 0.38 or any(q.get("ocr_used") for q in questions_raw):
                        continue
                hits.append((x0, y0, qn))

        used_bare_nums = False
        # Fallback for Vidyagram/CLASSROOM SHEET style PDFs that use bare badge numbers
        # (e.g. "01", "06", "327" bold in left margin, no trailing dot/paren).
        # Key distinguisher: q_num badge is at x ≤ 56pt (col1) or x in [320,330]pt (col2).
        if len(hits) < 2 and ("SOLUTION" in text or "Ans." in text or re.search(r"(?m)^[aA]\s*$", text)):
            bare_hits: List[Tuple[float, float, int]] = []
            for idx_w, w in enumerate(words):
                x0, y0, x1, y1, wtxt, b_no, l_no, w_no = w[0], w[1], w[2], w[3], w[4].strip(), w[5], w[6], w[7]
                if w_no != 0 or y0 < 40 or y0 > ak_y_limit:
                    continue
                # Must be in a narrow left-margin band: col1 <= 56pt or col2 in [318,332]
                in_col1 = x0 <= 56.0
                in_col2 = (318.0 <= x0 <= 332.0)
                if not (in_col1 or in_col2):
                    continue
                # Must be a number (optionally zero-padded) but NOT a single bare digit (1-9)
                # to avoid picking up solution step numbers like "2", "7", "9"
                if not re.match(r"^(?:0\d{1}|[1-9]\d{1,2})$", wtxt):
                    continue
                prev_w = words[idx_w - 1][4].strip().lower() if idx_w > 0 else ""
                if prev_w in ("ex", "ex.", "example", "eg", "e.g.", "type", "lecture"):
                    continue
                qn = int(wtxt)
                if 1 <= qn <= 999:
                    bare_hits.append((x0, y0, qn))
            if len(bare_hits) >= 1:
                hits = bare_hits
                used_bare_nums = True

        if not hits:
            continue

        cols = _cluster_columns(hits, tol=14.0 if used_bare_nums else 28.0)
        # For normal sheets: filter out false-positive columns requiring >=2 hits
        if not used_bare_nums and len(cols) > 1:
            valid_cols = [c for c in cols if len(c[1]) >= 2]
            if valid_cols:
                cols = valid_cols
        # Merge any remaining columns closer than 130pt
        merged_cols: List[Tuple[float, List[Tuple[float, float, int]]]] = []
        for cx, chits in cols:
            if not merged_cols or (cx - merged_cols[-1][0]) >= 130.0:
                merged_cols.append((cx, list(chits)))
            else:
                merged_cols[-1][1].extend(chits)
                merged_cols[-1] = (merged_cols[-1][0], sorted(merged_cols[-1][1], key=lambda item: item[1]))
        cols = merged_cols

        # Find inline "Sol:" / "Ans:" / "SOLUTION" markers so we trim solution boxes cleanly
        # while still scanning down to orig_y_bottom to extract the "(x)" answer letter.
        sol_words = [
            w for w in words
            if re.match(r"^(?:Sol(?:ution)?[:\.]|Ans(?:wer)?[:\.]|✓\s*Ans|SOLUTION)$", w[4].strip(), re.IGNORECASE)
        ]
        footer_y = min(ak_y_limit, ph - 26.0)
        for w in words:
            if w[1] > ph - 75.0 and any(k in w[4] for k in ("Aditya", "Selected", "Subscribe", "Telegram", "Vidyagram", "WhatsApp")):
                footer_y = min(footer_y, w[1] - 6.0)

        for col_idx, (col_x, col_hits) in enumerate(cols):
            x_left = max(4.0, col_x - 10.0)
            if col_idx + 1 < len(cols):
                x_right = max(x_left + 120.0, cols[col_idx + 1][0] - 3.0)
            else:
                x_right = pw - 8.0

            def _hit_top_y(hx: float, hy: float) -> float:
                # Line-1 fraction numerators (e.g. 1/a, 1/x) sit 5-8pt above the Q-number baseline hy.
                line1_tops = [
                    w[1] for w in words
                    if (x_left <= w[0] <= x_right)
                    and (hy - 9.0 <= w[1] <= hy + 5.0)
                    and w[0] > hx + 4.0
                ]
                top_y = min([hy] + line1_tops)
                # Expand upward for tightly-stacked multi-line brace systems (e.g. { a+b=... / b+c=... })
                # Never cross into an option line (a)/(b)/(c)/(d) of the previous question.
                for _ in range(3):
                    above = [
                        w for w in words
                        if (hx + 18.0 <= w[0] <= x_right)
                        and (top_y - 12.0 <= w[1] < top_y)
                        and w[3] >= top_y - 2.0
                    ]
                    if not above:
                        break
                    nxt = min(w[1] for w in above)
                    if nxt >= top_y - 0.1:
                        break
                    has_opt_on_band = any(
                        (x_left <= ow[0] <= x_right)
                        and abs(ow[1] - nxt) <= 4.5
                        and re.match(r"^\(?[a-dA-D]\)$", ow[4].strip())
                        for ow in words
                    )
                    if has_opt_on_band:
                        break
                    top_y = nxt
                return top_y - 1.5

            prev_col_bottom = 8.0

            # Cross-page / cross-column continuation check:
            # If previous column ended with a stem lacking options, check region above first hit here.
            if pending_q is not None:
                cont_top = 35.0
                if col_hits:
                    first_qx, first_qy, _ = col_hits[0]
                    cont_bottom = max(cont_top + 12.0, _hit_top_y(first_qx, first_qy) - 1.5)
                else:
                    cont_bottom = footer_y
                if cont_bottom - cont_top >= 18.0:
                    cont_rect = fitz.Rect(x_left, cont_top, x_right, cont_bottom)
                    cont_txt = _clip_text(page, words, cont_rect, page_ocr)
                    c_opt_a = bool(re.search(r"(?:^|\s)\(?[aA]\)", cont_txt))
                    c_opt_b = bool(re.search(r"(?:^|\s)\(?[bB]\)", cont_txt))
                    if c_opt_a and c_opt_b:
                        c_opts, c_opt_rects, c_meta = _extract_options_spatial(words, page_drawings, cont_rect, cont_txt)
                        pending_q["continuation_page"] = page_idx
                        pending_q["continuation_rect"] = [round(x_left, 1), round(cont_top, 1), round(x_right, 1), round(cont_bottom, 1)]
                        pending_q["options"] = c_opts
                        pending_q["option_rects"] = c_opt_rects
                        pending_q["options_meta"] = c_meta
                        pending_q["ocr_used"] = pending_q.get("ocr_used", False) or page_ocr
                        questions_raw.append(pending_q)
                        seen_section_qs.add((pending_q["section"], pending_q["q_num"]))
                        prev_col_bottom = cont_bottom
                pending_q = None

            # Keep strictly increasing question numbers or multi-section restarts
            for idx, (qx, qy, qn) in enumerate(col_hits):
                if qn == 1 and section_q_count >= 5 and (section_idx, 1) in seen_section_qs and text.lower().count("(c)") >= 2:
                    section_idx += 1
                    section_q_count = 0
                if (section_idx, qn) in seen_section_qs:
                    continue
                y_top = max(8.0, prev_col_bottom, _hit_top_y(qx, qy))
                if idx + 1 < len(col_hits):
                    next_qx, next_qy, _ = col_hits[idx + 1]
                    y_bottom = max(y_top + 24.0, _hit_top_y(next_qx, next_qy) - 1.5)
                else:
                    y_bottom = footer_y
                prev_col_bottom = y_bottom

                orig_y_bottom = y_bottom
                sol_hits_in_box = [
                    sw for sw in sol_words
                    if (x_left - 10.0) <= sw[0] <= x_right and (y_top + 15.0) < sw[1] < y_bottom
                ]
                if sol_hits_in_box:
                    first_sw = min(sol_hits_in_box, key=lambda sw: sw[1])
                    full_sol_rect = fitz.Rect(x_left, first_sw[1] - 4, x_right, orig_y_bottom)
                    full_sol_txt = _clip_text(page, words, full_sol_rect, page_ocr)
                    sm = _SOL_INLINE_RE.search(full_sol_txt)
                    if sm:
                        answer_key[qn] = sm.group(1).lower()
                    y_bottom = max(y_top + 28.0, first_sw[1] - 3.0)

                if (y_bottom - y_top) < 24.0:
                    continue

                # On landscape smartboard slides (e.g. 1280x720) where the question card sits on the right half
                # and handwritten notes sit on the left half, crop from qx - 24pt to exclude handwritten solutions.
                q_x_left = max(x_left, qx - 24.0) if (pw > ph * 1.3 and qx > pw * 0.35 and len(cols) == 1) else x_left

                # Strict MCQ Verification: exclude theory/notes rules & solved examples
                box_rect = fitz.Rect(q_x_left, y_top, x_right, y_bottom)
                box_txt = _clip_text(page, words, box_rect, page_ocr)
                first_line = box_txt.strip().splitlines()[0].lower() if box_txt.strip() else ""
                if first_line.startswith(("ex", "example", "eg ", "e.g.", "note:")):
                    continue
                if re.search(r"\b(?:for example|ex\s*[:\.]\s*\d+|उदाहरण के लिए)", box_txt, re.IGNORECASE):
                    continue
                has_opt_a = bool(re.search(r"(?:^|\s)\(?[aA]\)", box_txt))
                has_opt_b = bool(re.search(r"(?:^|\s)\(?[bB]\)", box_txt))
                has_standalone_abcd = (
                    bool(re.search(r"(?m)^[aA]\s*$", box_txt))
                    and bool(re.search(r"(?m)^[bB]\s*$", box_txt))
                    and bool(re.search(r"(?m)^[cCdD]\s*$", box_txt))
                )
                if not has_standalone_abcd and page_ocr:
                    ocr_opt_keys = {
                        w[4].strip().lower()
                        for w in words
                        if box_rect.contains(((w[0] + w[2]) / 2.0, (w[1] + w[3]) / 2.0))
                        and w[1] > qy + 30.0
                        and w[4].strip().lower() in ("a", "b", "c", "d")
                    }
                    has_standalone_abcd = len(ocr_opt_keys) >= 2 and bool(ocr_opt_keys & {"b", "c", "d"})
                    if not has_standalone_abcd:
                        _t_opts, _t_rects, _t_meta = _extract_options_spatial(words, page_drawings, box_rect, box_txt)
                        if _t_meta.get("extracted_count", 0) >= 4:
                            has_standalone_abcd = True
                if not ((has_opt_a and has_opt_b) or has_standalone_abcd):
                    # If at the bottom of a column, hold as pending_q for cross-page/cross-column stitching
                    if idx == len(col_hits) - 1 and len(box_txt.strip()) >= 15:
                        pending_q = {
                            "q_num": qn,
                            "section": section_idx,
                            "page": page_idx,
                            "rect": [round(q_x_left, 1), round(y_top, 1), round(x_right, 1), round(y_bottom, 1)],
                            "answer": answer_key.get(qn, ""),
                            "ocr_used": page_ocr,
                        }
                    continue

                seen_section_qs.add((section_idx, qn))
                section_q_count += 1
                opts_map, opt_rects, opts_meta = _extract_options_spatial(words, page_drawings, box_rect, box_txt)

                # On wide smartboard OCR slides, skip spurious OCR hits (like Q.122) that have 0 extracted options
                if page_ocr and pw >= 900.0 and pw > ph * 1.3 and opts_meta.get("extracted_count", 0) == 0:
                    seen_section_qs.discard((section_idx, qn))
                    section_q_count -= 1
                    continue

                # Trim trailing blank whitespace at the bottom of the question box
                box_words_inner = [
                    w for w in words
                    if box_rect.contains(((w[0] + w[2]) / 2.0, (w[1] + w[3]) / 2.0))
                    and w[4].strip()
                ]
                if box_words_inner:
                    max_wy = max(w[3] for w in box_words_inner)
                    if opts_meta.get("max_opt_y"):
                        max_wy = max(max_wy, opts_meta["max_opt_y"])
                    y_bottom = min(y_bottom, max_wy + 10.0)

                # On smartboard / OCR slides, detect teacher's red/green checkmark on options (a)-(d)
                if page_ocr and not answer_key.get(qn) and len(opts_meta.get("label_boxes") or {}) >= 3:
                    detected_ans = _detect_marked_option_color(page, fitz.Rect(q_x_left, y_top, x_right, y_bottom), opts_meta["label_boxes"])
                    if detected_ans:
                        answer_key[qn] = detected_ans

                # Crop Question Box above options when all 4 options are cleanly extracted (hides checkmark & saves space)
                min_opt_y = opts_meta.get("min_opt_y")
                opt_pad = 14.0 if page_ocr else 6.0
                if (
                    opts_meta.get("extracted_count", 0) >= 4
                    and min_opt_y is not None
                    and (min_opt_y - y_top) >= 24.0
                    and all(bool(opts_map.get(k) or opt_rects.get(k)) for k in ("a", "b", "c", "d"))
                ):
                    y_bottom = min(y_bottom, min_opt_y - opt_pad)

                questions_raw.append({
                    "q_num": qn,
                    "section": section_idx,
                    "page": page_idx,
                    "rect": [round(q_x_left, 1), round(y_top, 1), round(x_right, 1), round(y_bottom, 1)],
                    "answer": answer_key.get(qn, ""),
                    "options": opts_map,
                    "option_rects": opt_rects,
                    "options_meta": opts_meta,
                    "ocr_used": page_ocr,
                })

    # Attach answer keys found on later pages and sort by (section, q_num)
    questions_raw.sort(key=lambda q: (q.get("section", 0), q["q_num"]))
    for q in questions_raw:
        if not q["answer"] and q["q_num"] in answer_key:
            q["answer"] = answer_key[q["q_num"]]

    mode = "questions" if len(questions_raw) > 0 else "notes_only"

    manifest = {
        "status": "success",
        "parser_version": 10,
        "source_type": source_type,
        "ocr_pages": ocr_pages,
        "mode": mode,
        "title": title or pdf_path.name,
        "total_questions": len(questions_raw),
        "has_answer_key": any(bool(q["answer"]) for q in questions_raw),
        "answered_count": sum(1 for q in questions_raw if q["answer"]),
        "questions": [
            {
                "q_num": q["q_num"],
                "section": q.get("section", 0),
                "page": q["page"],
                "rect": q["rect"],
                "continuation_page": q.get("continuation_page"),
                "continuation_rect": q.get("continuation_rect"),
                "answer": q["answer"],
                "options": q.get("options", {}),
                "option_rects": q.get("option_rects", {}),
                "options_meta": q.get("options_meta", {}),
                "ocr_used": q.get("ocr_used", False),
            }
            for q in questions_raw
        ],
    }
    doc.close()
    from core.cbt_validator import validate_cbt_manifest
    manifest = validate_cbt_manifest(manifest)
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    return manifest


def _trim_blank_right_margin(pix: fitz.Pixmap) -> fitz.Pixmap:
    """Trims empty right-side column whitespace (e.g. 1-col question on 2-col A4 page) so all questions render at uniform mobile size."""
    if pix.width < 750:
        return pix
    try:
        from PIL import Image
        import io
        im = Image.open(io.BytesIO(pix.tobytes("png"))).convert("L")
        w, h = im.size
        px = im.load()
        step_y = max(1, h // 40)
        # Scan right-to-left skipping isolated 1-3px vertical divider lines
        dark_cols = []
        for x in range(w - 1, w // 3, -2):
            cnt = 0
            for y in range(4, h - 4, step_y):
                if px[x, y] < 225:
                    cnt += 1
                    if cnt >= 2:
                        dark_cols.append(x)
                        break
        # Find rightmost cluster of dark columns (not a lone 1-3px rule)
        right_edge = w
        for idx, cx in enumerate(dark_cols):
            if idx + 1 < len(dark_cols) and (cx - dark_cols[idx + 1]) <= 14:
                right_edge = min(w, cx + 24)
                break
        if right_edge < int(w * 0.72):
            new_w = max(int(w * 0.52), right_edge)
            cropped = Image.open(io.BytesIO(pix.tobytes("png"))).crop((0, 0, new_w, h))
            buf = io.BytesIO()
            cropped.save(buf, format="PNG")
            return fitz.Pixmap(buf.getvalue())
    except Exception:
        pass
    return pix


def _resolve_render_pdf(doc_path: Path, cache_dir: Path) -> Path:
    if doc_path.suffix.lower() in (".ppt", ".pptx"):
        conv = cache_dir / "converted" / f"{doc_path.stem}.pdf"
        if conv.exists():
            return conv
    return doc_path


def prerender_cbt_images(pdf_path: Path, cache_dir: Path, start_idx: int = 0, count: int = 6) -> None:
    """Pre-renders a small batch of question PNGs in the background so switching questions is instant."""
    manifest_path = cache_dir / "manifest.json"
    if not manifest_path.exists() or not pdf_path.exists():
        return
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        is_slides = manifest.get("mode") == "slides"
        qs = manifest.get("questions", [])[start_idx:start_idx + count]
        if not qs:
            return
        doc = fitz.open(str(_resolve_render_pdf(pdf_path, cache_dir)))
        opt_mat = fitz.Matrix(2.0, 2.0)
        try:
            for q in qs:
                page = doc[q["page"]]
                use_jpg = is_slides or bool(q.get("ocr_used"))
                scale = 1.25 if is_slides else (1.35 if q.get("ocr_used") else 1.85)
                ext = "jpg" if use_jpg else "png"
                img_file = cache_dir / f"q_{q['q_num']}.{ext}"
                if not img_file.exists():
                    clip = fitz.Rect(*q["rect"])
                    pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, alpha=False)
                    if not is_slides and not q.get("ocr_used"):
                        pix = _trim_blank_right_margin(pix)
                    if use_jpg:
                        img_file.write_bytes(pix.tobytes("jpeg", jpg_quality=88))
                    else:
                        pix.save(str(img_file))
                for opt_k, orect in (q.get("option_rects") or {}).items():
                    opt_file = cache_dir / f"opt_{q['q_num']}_{opt_k}.png"
                    if not opt_file.exists():
                        opix = page.get_pixmap(matrix=opt_mat, clip=fitz.Rect(*orect), alpha=False)
                        opix.save(str(opt_file))
        finally:
            doc.close()
    except Exception:
        pass


def render_cbt_question_image(pdf_path: Path, cache_dir: Path, q_num: int) -> Optional[Path]:
    """Renders and caches a single question PNG/JPEG on demand from manifest.json."""
    for ext in ("jpg", "png"):
        existing = cache_dir / f"q_{q_num}.{ext}"
        if existing.exists():
            return existing

    manifest_path = cache_dir / "manifest.json"
    if not manifest_path.exists():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target = next((q for q in manifest.get("questions", []) if q["q_num"] == q_num), None)
    if not target or "page" not in target or "rect" not in target:
        return None

    is_slides = manifest.get("mode") == "slides"
    use_jpg = is_slides or bool(target.get("ocr_used"))
    scale = 1.25 if is_slides else (1.35 if target.get("ocr_used") else 1.85)
    img_file = cache_dir / f"q_{q_num}.{'jpg' if use_jpg else 'png'}"
    doc = fitz.open(str(_resolve_render_pdf(pdf_path, cache_dir)))
    try:
        page = doc[target["page"]]
        clip = fitz.Rect(*target["rect"])
        mat = fitz.Matrix(scale, scale)
        pix = page.get_pixmap(matrix=mat, clip=clip, alpha=False)
        if not is_slides and not target.get("ocr_used"):
            pix = _trim_blank_right_margin(pix)
        cont_rect = target.get("continuation_rect")
        cont_page = target.get("continuation_page")
        if cont_rect is not None and cont_page is not None and 0 <= cont_page < len(doc):
            from PIL import Image
            import io
            pix2 = doc[cont_page].get_pixmap(matrix=mat, clip=fitz.Rect(*cont_rect), alpha=False)
            im1 = Image.open(io.BytesIO(pix.tobytes("png")))
            im2 = Image.open(io.BytesIO(pix2.tobytes("png")))
            merged = Image.new("RGB", (max(im1.width, im2.width), im1.height + im2.height + 4), (255, 255, 255))
            merged.paste(im1, (0, 0))
            merged.paste(im2, (0, im1.height + 4))
            merged.save(str(img_file))
        elif use_jpg:
            img_file.write_bytes(pix.tobytes("jpeg", jpg_quality=88))
        else:
            pix.save(str(img_file))
    finally:
        doc.close()
    return img_file


def render_cbt_option_image(pdf_path: Path, cache_dir: Path, q_num: int, opt: str) -> Optional[Path]:
    """Renders and caches a high-res (2.5x) PNG of a single math/vector option region."""
    opt_key = opt.lower().strip()
    if opt_key not in ("a", "b", "c", "d"):
        return None
    existing = cache_dir / f"opt_{q_num}_{opt_key}.png"
    if existing.exists():
        return existing

    manifest_path = cache_dir / "manifest.json"
    if not manifest_path.exists():
        return None
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    target = next((q for q in manifest.get("questions", []) if q["q_num"] == q_num), None)
    if not target:
        return None
    orect = (target.get("option_rects") or {}).get(opt_key)
    if not orect or "page" not in target:
        return None

    opt_page = target.get("continuation_page") if target.get("continuation_page") is not None else target["page"]
    doc = fitz.open(str(_resolve_render_pdf(pdf_path, cache_dir)))
    try:
        page = doc[opt_page]
        pix = page.get_pixmap(matrix=fitz.Matrix(2.5, 2.5), clip=fitz.Rect(*orect), alpha=False)
        pix.save(str(existing))
    finally:
        doc.close()
    return existing
