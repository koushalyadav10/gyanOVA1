"""
Unified Document Ingestor for PDF and PPT/PPTX -> Layout-Normalized PDF + OCR Words.
- Converts .ppt / .pptx via LibreOffice headless (or python-pptx -> PyMuPDF fallback).
- Runs local RapidOCR (rapidocr-onnxruntime) on scanned / image-only PDF pages
  and emits PyMuPDF-compatible word bounding boxes in PDF point coordinates.
"""

import gc
import io
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
import fitz  # PyMuPDF

_OCR_ENGINE = None


def _get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR
        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def find_soffice() -> Optional[str]:
    """Locates LibreOffice headless binary if installed."""
    for candidate in (
        shutil.which("soffice"),
        shutil.which("libreoffice"),
        "/usr/bin/soffice",
        "/usr/bin/libreoffice",
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ):
        if candidate and os.path.exists(candidate):
            return candidate
    return None


def extract_pptx_notes(pptx_path: Path) -> Dict[int, str]:
    """Extracts speaker notes (0-based slide index -> text) from a .pptx file."""
    notes_map: Dict[int, str] = {}
    try:
        from pptx import Presentation
        prs = Presentation(str(pptx_path))
        for idx, slide in enumerate(prs.slides):
            if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
                txt = (slide.notes_slide.notes_text_frame.text or "").strip()
                if txt:
                    notes_map[idx] = txt
    except Exception:
        pass
    return notes_map


def _fallback_pptx_to_pdf(pptx_path: Path, pdf_out: Path) -> Path:
    """Pure-Python fallback rendering PPTX text, tables, and embedded images into a PDF when LibreOffice is absent."""
    from pptx import Presentation
    from pptx.enum.shapes import MSO_SHAPE_TYPE

    prs = Presentation(str(pptx_path))
    sw = prs.slide_width.pt if prs.slide_width else 720.0
    sh = prs.slide_height.pt if prs.slide_height else 540.0
    doc = fitz.open()
    try:
        for slide in prs.slides:
            page = doc.new_page(width=sw, height=sh)
            for shape in slide.shapes:
                left = shape.left.pt if shape.left is not None else 20.0
                top = shape.top.pt if shape.top is not None else 20.0
                width = shape.width.pt if shape.width is not None else (sw - 40.0)
                height = shape.height.pt if shape.height is not None else 60.0
                rect = fitz.Rect(left, top, left + max(10.0, width), top + max(10.0, height))

                if shape.shape_type == MSO_SHAPE_TYPE.PICTURE:
                    try:
                        page.insert_image(rect, stream=shape.image.blob)
                    except Exception:
                        pass
                elif shape.has_table:
                    y_cur = top
                    row_h = max(16.0, height / max(1, len(shape.table.rows)))
                    for row in shape.table.rows:
                        row_txt = " | ".join((c.text or "").strip() for c in row.cells)
                        page.insert_textbox(fitz.Rect(left, y_cur, left + width, y_cur + row_h), row_txt, fontsize=11)
                        y_cur += row_h
                elif shape.has_text_frame:
                    txt = (shape.text_frame.text or "").strip()
                    if txt:
                        page.insert_textbox(rect, txt, fontsize=12)
        doc.save(str(pdf_out))
    finally:
        doc.close()
    return pdf_out


def convert_ppt_to_pdf(src_path: Path, out_dir: Path) -> Tuple[Path, Dict[int, str]]:
    """
    Converts .ppt or .pptx to PDF (via LibreOffice headless if available, else python-pptx fallback).
    Returns (pdf_path, slide_notes_map).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    ext = src_path.suffix.lower()
    slide_notes = extract_pptx_notes(src_path) if ext == ".pptx" else {}
    target_pdf = out_dir / f"{src_path.stem}.pdf"

    soffice = find_soffice()
    if soffice:
        try:
            subprocess.run(
                [soffice, "--headless", "--convert-to", "pdf", "--outdir", str(out_dir), str(src_path)],
                check=True,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=120,
            )
            if target_pdf.exists() and target_pdf.stat().st_size > 500:
                return target_pdf, slide_notes
        except Exception:
            pass

    if ext == ".pptx":
        return _fallback_pptx_to_pdf(src_path, target_pdf), slide_notes

    raise RuntimeError("LibreOffice (soffice) is required to convert legacy .ppt files.")


def prevalidate_document(doc_path: Path, title: str = "") -> Dict[str, Any]:
    """
    Fast (<1s) pre-validation and classification before expensive CBT parsing.
    Returns:
      {
        "supported": bool,
        "classification": "valid_questions" | "notes_only" | "scanned_pdf" |
                          "pptx_presentation" | "ppt_presentation" |
                          "unsupported_ppt" | "corrupted_or_encrypted",
        "requires_ocr": bool,
        "total_pages": int,
        "message": str,
        "source_type": str,
      }
    """
    ext = doc_path.suffix.lower()
    if ext not in (".pdf", ".ppt", ".pptx"):
        return {
            "supported": False,
            "classification": "corrupted_or_encrypted",
            "requires_ocr": False,
            "total_pages": 0,
            "source_type": ext.lstrip(".") or "unknown",
            "message": "Unsupported file type. Please upload a PDF, PPTX, or PPT file.",
        }

    if ext == ".ppt":
        if find_soffice():
            return {
                "supported": True,
                "classification": "ppt_presentation",
                "requires_ocr": False,
                "total_pages": 0,
                "source_type": "ppt",
                "message": "Legacy PPT presentation detected. Converting and preparing your CBT exam...",
            }
        return {
            "supported": False,
            "classification": "unsupported_ppt",
            "requires_ocr": False,
            "total_pages": 0,
            "source_type": "ppt",
            "message": "This legacy .ppt presentation cannot currently be converted reliably (LibreOffice is not installed on the server). Please save as .pptx or .pdf, or open the PPT file directly.",
        }

    if ext == ".pptx":
        try:
            from pptx import Presentation
            prs = Presentation(str(doc_path))
            slide_count = len(prs.slides)
            if slide_count == 0:
                return {
                    "supported": False,
                    "classification": "corrupted_or_encrypted",
                    "requires_ocr": False,
                    "total_pages": 0,
                    "source_type": "pptx",
                    "message": "This PPTX file contains 0 slides.",
                }
            return {
                "supported": True,
                "classification": "pptx_presentation",
                "requires_ocr": False,
                "total_pages": slide_count,
                "source_type": "pptx",
                "message": f"PPTX presentation detected ({slide_count} slides). Preparing your CBT exam...",
            }
        except Exception:
            return {
                "supported": False,
                "classification": "corrupted_or_encrypted",
                "requires_ocr": False,
                "total_pages": 0,
                "source_type": "pptx",
                "message": "File is damaged or unsupported. Could not open PPTX presentation.",
            }

    # PDF pre-validation
    try:
        doc = fitz.open(str(doc_path))
    except Exception:
        return {
            "supported": False,
            "classification": "corrupted_or_encrypted",
            "requires_ocr": False,
            "total_pages": 0,
            "source_type": "pdf",
            "message": "File is damaged or unsupported. Please upload another PDF file.",
        }

    try:
        if doc.needs_pass:
            return {
                "supported": False,
                "classification": "corrupted_or_encrypted",
                "requires_ocr": False,
                "total_pages": len(doc),
                "source_type": "pdf",
                "message": "This PDF is password-protected. Please upload an unlocked PDF.",
            }
        total_pages = len(doc)
        if total_pages == 0:
            return {
                "supported": False,
                "classification": "corrupted_or_encrypted",
                "requires_ocr": False,
                "total_pages": 0,
                "source_type": "pdf",
                "message": "This PDF has 0 pages.",
            }

        sample_indices = list(range(min(8, total_pages)))
        if total_pages > 8:
            mid = total_pages // 2
            if mid not in sample_indices:
                sample_indices.append(mid)

        total_words = 0
        img_only_pages = 0
        q_marker_hits = 0
        opt_marker_hits = 0

        q_re = re.compile(r"(?:^|\n)\s*(?:Q\.?\s*\d{1,3}|\d{1,3}[\.\)])\s+\S", re.IGNORECASE)
        opt_re = re.compile(r"(?:\([a-dA-D]\)|\b[a-dA-D]\))")

        for idx in sample_indices:
            pg = doc[idx]
            txt = pg.get_text("text") or ""
            w_cnt = len(pg.get_text("words") or [])
            total_words += w_cnt
            if w_cnt < 10 and len(pg.get_images()) > 0:
                img_only_pages += 1
            if q_re.search(txt):
                q_marker_hits += 1
            if len(opt_re.findall(txt)) >= 2:
                opt_marker_hits += 1

        if total_words < 20 and img_only_pages > 0:
            return {
                "supported": True,
                "classification": "scanned_pdf",
                "requires_ocr": True,
                "total_pages": total_pages,
                "source_type": "pdf",
                "message": f"Scanned PDF detected ({total_pages} pages). OCR processing is required — preparing your CBT exam...",
            }

        if total_words >= 30 and q_marker_hits == 0 and opt_marker_hits == 0:
            return {
                "supported": False,
                "classification": "notes_only",
                "requires_ocr": False,
                "total_pages": total_pages,
                "source_type": "pdf",
                "message": "No questions detected. This document appears to contain notes or theory.",
            }

        return {
            "supported": True,
            "classification": "valid_questions",
            "requires_ocr": False,
            "total_pages": total_pages,
            "source_type": "pdf",
            "message": f"Questions detected ({total_pages} pages). Preparing your CBT exam...",
        }
    finally:
        doc.close()


def ocr_page_words(page: fitz.Page, scale: float = 1.5) -> Tuple[str, List[tuple]]:
    """
    Runs local RapidOCR on a scanned PDF page and converts detected boxes
    into PyMuPDF-compatible word tuples: (x0, y0, x1, y1, word, block_no, line_no, word_no).
    """
    engine = _get_ocr_engine()
    max_dim = max(page.rect.width, page.rect.height, 1.0)
    eff_scale = min(scale, 1280.0 / max_dim)
    eff_scale = max(1.0, eff_scale)
    pix = page.get_pixmap(matrix=fitz.Matrix(eff_scale, eff_scale), alpha=False)
    img_bytes = pix.tobytes("png")
    del pix
    result, _ = engine(img_bytes)
    del img_bytes
    gc.collect()
    if not result:
        return "", []

    words: List[tuple] = []
    lines_text: List[str] = []
    for line_idx, item in enumerate(result):
        box, text, _conf = item[0], (item[1] or "").strip(), item[2]
        if not text:
            continue
        lines_text.append(text)
        xs = [pt[0] / eff_scale for pt in box]
        ys = [pt[1] / eff_scale for pt in box]
        lx0, ly0, lx1, ly1 = min(xs), min(ys), max(xs), max(ys)
        tokens = text.split()
        if not tokens:
            continue
        total_chars = max(1, sum(len(t) for t in tokens))
        cur_x = lx0
        span_w = max(1.0, lx1 - lx0)
        for w_idx, tok in enumerate(tokens):
            tw = span_w * (len(tok) / total_chars)
            wx1 = min(lx1, cur_x + tw)
            words.append((cur_x, ly0, wx1, ly1, tok, line_idx, 0, w_idx))
            cur_x = wx1 + 2.0

    return "\n".join(lines_text), words
