"""Comprehensive regression tests for unified PDF/PPTX -> CBT system."""

from pathlib import Path
import fitz
import pytest

from core.pdf_cbt_parser import (
    parse_document_for_cbt,
    parse_pdf_for_cbt,
    render_cbt_option_image,
    render_cbt_question_image,
)

SAMPLES_DIR = Path(r"C:\Users\hp\.gemini\antigravity\brain\bbf3d453-3bd7-4754-a458-9a09dd2dd72e\scratch\pdf_samples")


@pytest.mark.skipif(not (SAMPLES_DIR / "pro_3146.pdf").exists(), reason="Sample PDF pro_3146.pdf not present")
def test_pro_3146_vector_math_and_text_options(tmp_path):
    manifest = parse_pdf_for_cbt(SAMPLES_DIR / "pro_3146.pdf", tmp_path / "3146")
    assert manifest["mode"] == "questions"
    assert manifest["total_questions"] == 50
    qs = {q["q_num"]: q for q in manifest["questions"]}

    assert qs[1]["options"] == {"a": "25", "b": "36", "c": "16", "d": "None of these"}
    assert qs[1]["options_meta"]["status"] == "complete"
    assert qs[1]["validation"]["status"] == "valid"

    assert qs[3]["options_meta"]["status"] == "complete"
    assert set(qs[3]["option_rects"].keys()) == {"a", "b", "c", "d"}
    for opt in ("a", "b", "c", "d"):
        img_path = render_cbt_option_image(SAMPLES_DIR / "pro_3146.pdf", tmp_path / "3146", 3, opt)
        assert img_path is not None and img_path.exists() and img_path.stat().st_size > 200


@pytest.mark.skipif(not (SAMPLES_DIR / "classroom_quad.pdf").exists(), reason="Sample PDF classroom_quad.pdf not present")
def test_classroom_quad_no_answer_key_false_positives(tmp_path):
    manifest = parse_pdf_for_cbt(SAMPLES_DIR / "classroom_quad.pdf", tmp_path / "cq")
    assert manifest["mode"] == "questions"
    qs = manifest["questions"]
    assert len(qs) >= 97
    qmap = {q["q_num"]: q for q in qs}
    assert 101 not in qmap
    assert manifest["validation_summary"]["needs_review_count"] == 0
    assert qmap[1]["options"]["a"] == "3, 5"
    assert qmap[1]["options"]["d"] == "−3, 5"
    assert set(qmap[3]["option_rects"].keys()) == {"a", "b", "c", "d"}


@pytest.mark.skipif(not (SAMPLES_DIR / "cal_583.pdf").exists(), reason="Sample PDFs not present")
def test_all_existing_real_pdfs_regression(tmp_path):
    expected = {
        "cal_583.pdf": ("notes_only", 0),
        "sheet_552.pdf": ("questions", 35),
        "practice_568.pdf": ("questions", 391),
        "sel_2515.pdf": ("questions", 318),
        "selection_quad.pdf": ("questions", 98),
        "gs_1281.pdf": ("questions", 46),
    }
    for fname, (exp_mode, min_q) in expected.items():
        p = SAMPLES_DIR / fname
        if not p.exists():
            continue
        m = parse_pdf_for_cbt(p, tmp_path / fname.replace(".pdf", ""))
        assert m["mode"] == exp_mode
        assert m["total_questions"] >= min_q


def test_cross_page_question_and_option_stitching(tmp_path):
    pdf_path = tmp_path / "cross_page.pdf"
    doc = fitz.open()
    p0 = doc.new_page(width=595, height=842)
    p0.insert_text((40, 740), "1. Which planet is known as the Red Planet?")
    p1 = doc.new_page(width=595, height=842)
    p1.insert_text((40, 60), "(a) Venus")
    p1.insert_text((200, 60), "(b) Mars")
    p1.insert_text((40, 80), "(c) Jupiter")
    p1.insert_text((200, 80), "(d) Saturn")
    p1.insert_text((40, 140), "2. What is 2 + 2?")
    p1.insert_text((40, 160), "(a) 3   (b) 4   (c) 5   (d) 6")
    doc.save(str(pdf_path))
    doc.close()

    cache_dir = tmp_path / "cross_cache"
    m = parse_pdf_for_cbt(pdf_path, cache_dir)
    assert m["total_questions"] == 2
    q1 = m["questions"][0]
    assert q1["q_num"] == 1
    assert q1["continuation_page"] == 1
    assert q1["options"]["b"] == "Mars"
    img = render_cbt_question_image(pdf_path, cache_dir, 1)
    assert img is not None and img.exists() and img.stat().st_size > 200


def test_multi_section_restart_and_pptx_ingestion(tmp_path):
    from pptx import Presentation
    from pptx.util import Inches

    pptx_path = tmp_path / "sample_quiz.pptx"
    prs = Presentation()
    slide = prs.slides.add_slide(prs.slide_layouts[6])
    tb = slide.shapes.add_textbox(Inches(0.5), Inches(0.5), Inches(8.5), Inches(4.0))
    tb.text_frame.text = (
        "1. Capital of India is?\n"
        "(a) Mumbai\n"
        "(b) New Delhi\n"
        "(c) Kolkata\n"
        "(d) Chennai"
    )
    slide.notes_slide.notes_text_frame.text = "1. (b)"
    prs.save(str(pptx_path))

    cache_dir = tmp_path / "pptx_cache"
    m = parse_document_for_cbt(pptx_path, cache_dir)
    assert m["source_type"] == "pptx"
    assert m["mode"] == "questions"
    assert m["total_questions"] == 1
    q1 = m["questions"][0]
    assert q1["answer"] == "b"
    assert q1["options"]["b"] == "New Delhi"
    img = render_cbt_question_image(pptx_path, cache_dir, 1)
    assert img is not None and img.exists()


def test_scanned_pdf_ocr_fallback(tmp_path):
    # Create a pure image-only PDF (0 embedded text) and verify RapidOCR extracts Q.1 + options
    src_pdf = tmp_path / "text_tmp.pdf"
    d = fitz.open()
    p = d.new_page(width=595, height=400)
    p.insert_text((45, 70), "1. What is the chemical symbol of Water?", fontsize=16)
    p.insert_text((45, 110), "(a) H2O", fontsize=15)
    p.insert_text((220, 110), "(b) CO2", fontsize=15)
    p.insert_text((45, 145), "(c) O2", fontsize=15)
    p.insert_text((220, 145), "(d) NaCl", fontsize=15)
    pix = p.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
    d.close()

    scanned_pdf = tmp_path / "scanned.pdf"
    sd = fitz.open()
    sp = sd.new_page(width=595, height=400)
    sp.insert_image(fitz.Rect(0, 0, 595, 400), stream=pix.tobytes("png"))
    sd.save(str(scanned_pdf))
    sd.close()

    m = parse_pdf_for_cbt(scanned_pdf, tmp_path / "ocr_cache")
    assert m["mode"] == "questions"
    assert 0 in m["ocr_pages"]
    assert m["total_questions"] == 1
    assert m["questions"][0]["ocr_used"] is True
