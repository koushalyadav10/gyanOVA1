"""
Confidence-based CBT Question & Manifest Validator.
Flags incomplete options, missing stems, duplicates, or uncertain extractions
for manual review instead of silently accepting bad questions.
"""

from typing import Any, Dict, List


def validate_cbt_manifest(manifest: Dict[str, Any]) -> Dict[str, Any]:
    """
    Validates every question in a parsed CBT manifest and attaches per-question
    confidence/issues + document-level validation_summary.
    """
    qs = manifest.get("questions") or []
    seen_keys = set()
    valid_count = 0
    review_count = 0
    conf_sum = 0.0
    cross_page_count = 0

    for q in qs:
        issues: List[str] = []
        conf = 1.0

        rect = q.get("rect") or [0, 0, 0, 0]
        if len(rect) == 4 and (rect[3] - rect[1]) < 24.0:
            issues.append("small_question_box")
            conf -= 0.25

        meta = q.get("options_meta") or {}
        opt_status = meta.get("status", "needs_review")
        opt_count = meta.get("extracted_count", 0)
        if opt_status == "needs_review" or opt_count < 2:
            issues.append("missing_options")
            conf -= 0.45
        elif opt_status == "partial" or opt_count < 4:
            issues.append("partial_options")
            conf -= 0.15

        ans = (q.get("answer") or "").lower()
        if ans and ans not in ("a", "b", "c", "d"):
            issues.append("invalid_answer_key")
            conf -= 0.2
        elif not ans:
            conf -= 0.05  # Many sheets omit answer keys; minor confidence note, not a review failure

        sec = q.get("section", 0)
        key = (sec, q.get("q_num"))
        if key in seen_keys:
            issues.append("duplicate_q_num")
            conf -= 0.3
        seen_keys.add(key)

        if q.get("continuation_rect"):
            cross_page_count += 1

        if q.get("ocr_used"):
            conf -= 0.05

        conf = round(max(0.0, min(1.0, conf)), 2)
        v_status = "needs_review" if (opt_status == "needs_review" or conf < 0.65 or "duplicate_q_num" in issues) else "valid"
        if v_status == "valid":
            valid_count += 1
        else:
            review_count += 1
        conf_sum += conf

        q["validation"] = {
            "status": v_status,
            "confidence": conf,
            "issues": issues,
        }

    manifest["validation_summary"] = {
        "total": len(qs),
        "valid_count": valid_count,
        "needs_review_count": review_count,
        "avg_confidence": round(conf_sum / len(qs), 2) if qs else 0.0,
        "cross_page_count": cross_page_count,
        "ocr_pages": manifest.get("ocr_pages", []),
    }
    return manifest
