"""
AI-Powered CBT Step-by-Step Doubt Solver with Permanent SQLite Cache.

Validates question identity against `cbt_questions` / `manifest.json`, computes
a content+answer hash for automatic cache invalidation, prevents concurrent
duplicate AI calls, cross-checks AI output against the official answer key,
and caches verified Hinglish explanations in `cbt_solutions`.
"""

import base64
import datetime
import hashlib
import json
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import requests

from utils.logger import setup_logger

logger = setup_logger("cbt_ai_solver")

DEFAULT_GEMINI_MODEL = os.environ.get("GEMINI_CBT_MODEL", "gemini-3.5-flash-lite")
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def _load_env_key(name: str) -> str:
    val = (os.environ.get(name) or "").strip()
    if val:
        return val
    for env_path in (Path("/opt/prahaar_lms/.env"), Path(".env")):
        try:
            if env_path.is_file():
                for ln in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
                    if ln.startswith(f"{name}="):
                        v = ln.split("=", 1)[1].strip().strip('"').strip("'")
                        if v:
                            os.environ[name] = v
                            return v
        except Exception:
            pass
    return ""


def get_gemini_api_key() -> str:
    """Reads Gemini API key from environment or .env (never logged or returned to client)."""
    return _load_env_key("GEMINI_API_KEY")


def mask_api_key(key: str) -> str:
    if not key:
        return ""
    if len(key) <= 8:
        return "****"
    return f"{key[:4]}...{key[-4:]}"


class CbtAiSolver:
    """Thread-safe AI solution generator and cache manager for CBT questions."""

    def __init__(self, db_manager: Any):
        self.db = db_manager
        self._key_locks: Dict[tuple, threading.Lock] = {}
        self._global_lock = threading.Lock()

    def _get_lock(self, doc_id: int, q_num: int) -> threading.Lock:
        k = (int(doc_id), int(q_num))
        with self._global_lock:
            if k not in self._key_locks:
                self._key_locks[k] = threading.Lock()
            return self._key_locks[k]

    @staticmethod
    def _norm_ans(ans: Optional[str]) -> str:
        s = (ans or "").strip().lower()
        m = re.match(r"^\(?([a-d])\)?$", s)
        return m.group(1) if m else s

    def _load_question_context(
        self,
        doc_id: int,
        q_num: int,
        ensure_pdf_fn: Optional[Callable[[int], Any]] = None,
    ) -> Dict[str, Any]:
        with self.db._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            q_row = conn.execute(
                "SELECT * FROM cbt_questions WHERE doc_id = ? AND q_num = ? LIMIT 1",
                (int(doc_id), int(q_num)),
            ).fetchone()
            doc_row = conn.execute(
                "SELECT * FROM cbt_documents WHERE doc_id = ? LIMIT 1",
                (int(doc_id),),
            ).fetchone()
            vid_row = conn.execute(
                "SELECT subject, chapter, resolved_filename FROM videos WHERE message_id = ? LIMIT 1",
                (int(doc_id),),
            ).fetchone()

        cache_dir = Path("cache/cbt") / str(int(doc_id))
        manifest_path = cache_dir / "manifest.json"
        manifest_q = None
        if manifest_path.is_file():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                for mq in manifest.get("questions", []):
                    if int(mq.get("q_num", -1)) == int(q_num):
                        manifest_q = mq
                        break
            except Exception:
                pass

        if not q_row and not manifest_q:
            raise ValueError(f"Question Q.{q_num} does not exist in CBT test {doc_id}")

        q_dict = dict(q_row) if q_row else {}
        official_ans = self._norm_ans(q_dict.get("answer") or (manifest_q or {}).get("answer") or "")
        options_raw = q_dict.get("options_json") or json.dumps((manifest_q or {}).get("options") or {})
        rect_raw = q_dict.get("rect_json") or json.dumps((manifest_q or {}).get("rect") or {})
        section = q_dict.get("section") or (manifest_q or {}).get("section") or ""
        q_text = (manifest_q or {}).get("text") or (manifest_q or {}).get("question_text") or ""
        subject = (vid_row["subject"] if vid_row else "") or (doc_row["subject"] if doc_row and "subject" in doc_row.keys() else "") or section or "General"

        # Locate or render cropped question image
        img_path = None
        for ext in ("jpg", "png"):
            cand = cache_dir / f"q_{int(q_num)}.{ext}"
            if cand.is_file() and cand.stat().st_size > 200:
                img_path = cand
                break

        if not img_path and ensure_pdf_fn is not None:
            try:
                from core.pdf_cbt_parser import render_cbt_question_image
                local_pdf = ensure_pdf_fn(int(doc_id))
                if local_pdf and Path(local_pdf).is_file():
                    rendered = render_cbt_question_image(Path(local_pdf), cache_dir, int(q_num))
                    if rendered and Path(rendered).is_file():
                        img_path = Path(rendered)
            except Exception as e:
                logger.debug(f"Could not render CBT image for {doc_id} Q.{q_num}: {e}")

        img_bytes = img_path.read_bytes() if (img_path and img_path.is_file()) else b""
        img_mime = "image/jpeg" if (img_path and img_path.suffix.lower() == ".jpg") else "image/png"
        img_hash = hashlib.sha256(img_bytes).hexdigest()[:16] if img_bytes else "noimg"

        hash_input = f"{doc_id}|{q_num}|{official_ans}|{options_raw}|{rect_raw}|{q_text}|{img_hash}"
        q_hash = hashlib.sha256(hash_input.encode("utf-8")).hexdigest()[:32]

        return {
            "doc_id": int(doc_id),
            "q_num": int(q_num),
            "question_id": q_dict.get("id"),
            "subject": subject,
            "section": section,
            "official_answer": official_ans,
            "options_raw": options_raw,
            "q_text": q_text,
            "img_bytes": img_bytes,
            "img_mime": img_mime,
            "q_hash": q_hash,
        }

    def get_cached_solution(self, doc_id: int, q_num: int, q_hash: str) -> Optional[Dict[str, Any]]:
        with self.db._get_connection() as conn:
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT * FROM cbt_solutions WHERE doc_id = ? AND q_num = ? LIMIT 1",
                (int(doc_id), int(q_num)),
            ).fetchone()
            if not row:
                return None
            rec = dict(row)
            if rec.get("question_hash") != q_hash:
                return None
            if rec.get("status") == "ready" and rec.get("validation_status") in ("verified", "unverified_key"):
                return rec
            return None

    def _call_gemini(self, ctx: Dict[str, Any], api_key: str) -> Dict[str, Any]:
        model = os.environ.get("GEMINI_CBT_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL
        url = GEMINI_API_URL.format(model=model)

        ans_hint = f"Official Answer Key: ({ctx['official_answer'].upper()})" if ctx["official_answer"] else "Official Answer Key: Not provided"
        prompt = (
            "You are an expert Indian competitive exam teacher (SSC CGL, CHSL, Railway, Banking). "
            "Analyze the provided question (image and/or text) and produce a crystal-clear, accurate solution in simple Hinglish.\n\n"
            f"Subject/Section: {ctx['subject']} ({ctx['section']})\n"
            f"Question Number: {ctx['q_num']}\n"
            f"{ans_hint}\n"
            + (f"Extracted Text: {ctx['q_text']}\n" if ctx["q_text"] else "")
            + (f"Options JSON: {ctx['options_raw']}\n" if ctx["options_raw"] else "")
            + "\nSTRICT RULES:\n"
            "1. Read the question image carefully. If the image is blurry, cropped badly, or unreadable, set image_readable=false and ai_final_answer='unreadable'.\n"
            "2. Never invent missing options or numbers.\n"
            "3. Solve independently first, then compare with Official Answer Key.\n"
            "4. Do NOT force a fake short trick if no genuine shortcut exists; explicitly say standard method is more reliable when true.\n"
            "5. Return ONLY a JSON object with keys:\n"
            "  image_readable (boolean),\n"
            "  ai_final_answer (string: 'a', 'b', 'c', 'd', or 'unreadable'),\n"
            "  difficulty (string: 'easy', 'medium', or 'hard'),\n"
            "  concept_tags (string: comma-separated topic tags),\n"
            "  question_understanding (string: Hinglish summary of what is asked),\n"
            "  core_concept (string: underlying concept/rule),\n"
            "  formula_rule (string: formula or grammar/reasoning rule if applicable, else 'N/A'),\n"
            "  short_trick (string: fast exam shortcut or note that standard method is best),\n"
            "  basic_method (string: clear step-by-step calculation/reasoning in Hinglish),\n"
            "  step_by_step (string: numbered steps),\n"
            "  common_mistake (string: typical student trap to avoid)\n"
        )

        parts: list = [{"text": prompt}]
        if ctx["img_bytes"]:
            parts.append({
                "inline_data": {
                    "mime_type": ctx["img_mime"],
                    "data": base64.b64encode(ctx["img_bytes"]).decode("ascii"),
                }
            })

        payload = {
            "contents": [{"parts": parts}],
            "generationConfig": {
                "temperature": 0.2,
                "responseMimeType": "application/json",
            },
        }

        headers = {"Content-Type": "application/json", "x-goog-api-key": api_key}
        last_err = None
        for attempt in range(3):
            try:
                resp = requests.post(url, headers=headers, json=payload, timeout=45)
                if resp.status_code in (429, 500, 502, 503) and attempt < 2:
                    time.sleep(1.5 * (attempt + 1))
                    continue
                if resp.status_code != 200:
                    raise RuntimeError(f"AI service returned HTTP {resp.status_code}")
                data = resp.json()
                raw_text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                )
                if not raw_text:
                    raise RuntimeError("Empty AI response")
                parsed = json.loads(raw_text)
                if not isinstance(parsed, dict):
                    raise RuntimeError("AI response is not a JSON object")
                return parsed
            except (requests.RequestException, ValueError, RuntimeError) as e:
                last_err = e
                if attempt < 2 and isinstance(e, requests.RequestException):
                    time.sleep(1.0 * (attempt + 1))
                    continue
                break
        raise RuntimeError(str(last_err or "AI generation failed"))

    def explain_question(
        self,
        doc_id: int,
        q_num: int,
        ensure_pdf_fn: Optional[Callable[[int], Any]] = None,
        force_refresh: bool = False,
    ) -> Dict[str, Any]:
        """Returns cached or freshly generated verified Hinglish solution."""
        ctx = self._load_question_context(doc_id, q_num, ensure_pdf_fn=ensure_pdf_fn)

        if not force_refresh:
            cached = self.get_cached_solution(doc_id, q_num, ctx["q_hash"])
            if cached:
                return {"cached": True, "solution": cached}

        lock = self._get_lock(doc_id, q_num)
        with lock:
            if not force_refresh:
                cached = self.get_cached_solution(doc_id, q_num, ctx["q_hash"])
                if cached:
                    return {"cached": True, "solution": cached}

            api_key = get_gemini_api_key()
            if not api_key:
                raise RuntimeError("AI Solver API key is not configured on the server.")

            now_iso = datetime.datetime.utcnow().isoformat()
            model = os.environ.get("GEMINI_CBT_MODEL", DEFAULT_GEMINI_MODEL).strip() or DEFAULT_GEMINI_MODEL

            try:
                parsed = self._call_gemini(ctx, api_key)
                readable = bool(parsed.get("image_readable", True))
                ai_ans = self._norm_ans(str(parsed.get("ai_final_answer") or ""))

                if not readable or ai_ans == "unreadable":
                    val_status = "needs_review"
                    status = "needs_review"
                    err_msg = "Question image/text could not be read clearly enough for a reliable solution."
                elif ctx["official_answer"] and ai_ans in ("a", "b", "c", "d") and ai_ans != ctx["official_answer"]:
                    # Hallucination / conflict protection: NEVER cache conflicting answer as verified
                    val_status = "answer_conflict"
                    status = "needs_review"
                    err_msg = f"AI solved ({ai_ans.upper()}) which conflicts with official answer key ({ctx['official_answer'].upper()}). Marked for review."
                else:
                    val_status = "verified" if ctx["official_answer"] else "unverified_key"
                    status = "ready"
                    err_msg = ""

                rec = {
                    "doc_id": ctx["doc_id"],
                    "q_num": ctx["q_num"],
                    "question_id": ctx["question_id"],
                    "question_hash": ctx["q_hash"],
                    "correct_answer": ctx["official_answer"] or ai_ans,
                    "subject": ctx["subject"],
                    "concept_tags": str(parsed.get("concept_tags") or "")[:300],
                    "core_concept": str(parsed.get("core_concept") or ""),
                    "formula_rule": str(parsed.get("formula_rule") or ""),
                    "short_trick": str(parsed.get("short_trick") or ""),
                    "basic_method": str(parsed.get("basic_method") or ""),
                    "step_by_step": str(parsed.get("step_by_step") or ""),
                    "common_mistake": str(parsed.get("common_mistake") or ""),
                    "difficulty": str(parsed.get("difficulty") or "medium")[:20],
                    "question_understanding": str(parsed.get("question_understanding") or ""),
                    "final_verified_answer": ctx["official_answer"] or ai_ans,
                    "ai_provider": "gemini",
                    "ai_model": model,
                    "status": status,
                    "validation_status": val_status,
                    "error_message": err_msg,
                    "created_at": now_iso,
                    "updated_at": now_iso,
                }

                with self.db._get_connection() as conn:
                    conn.execute(
                        """
                        INSERT INTO cbt_solutions (
                            doc_id, q_num, question_id, question_hash, correct_answer, subject,
                            concept_tags, core_concept, formula_rule, short_trick, basic_method,
                            step_by_step, common_mistake, difficulty, question_understanding,
                            final_verified_answer, ai_provider, ai_model, status, validation_status,
                            error_message, created_at, updated_at
                        ) VALUES (
                            :doc_id, :q_num, :question_id, :question_hash, :correct_answer, :subject,
                            :concept_tags, :core_concept, :formula_rule, :short_trick, :basic_method,
                            :step_by_step, :common_mistake, :difficulty, :question_understanding,
                            :final_verified_answer, :ai_provider, :ai_model, :status, :validation_status,
                            :error_message, :created_at, :updated_at
                        )
                        ON CONFLICT(doc_id, q_num) DO UPDATE SET
                            question_id=excluded.question_id,
                            question_hash=excluded.question_hash,
                            correct_answer=excluded.correct_answer,
                            subject=excluded.subject,
                            concept_tags=excluded.concept_tags,
                            core_concept=excluded.core_concept,
                            formula_rule=excluded.formula_rule,
                            short_trick=excluded.short_trick,
                            basic_method=excluded.basic_method,
                            step_by_step=excluded.step_by_step,
                            common_mistake=excluded.common_mistake,
                            difficulty=excluded.difficulty,
                            question_understanding=excluded.question_understanding,
                            final_verified_answer=excluded.final_verified_answer,
                            ai_provider=excluded.ai_provider,
                            ai_model=excluded.ai_model,
                            status=excluded.status,
                            validation_status=excluded.validation_status,
                            error_message=excluded.error_message,
                            updated_at=excluded.updated_at
                        """,
                        rec,
                    )
                    conn.commit()
                return {"cached": False, "solution": rec}
            except Exception as e:
                with self.db._get_connection() as conn:
                    conn.execute(
                        """
                        INSERT INTO cbt_solutions (
                            doc_id, q_num, question_id, question_hash, correct_answer,
                            status, validation_status, error_message, created_at, updated_at
                        ) VALUES (?, ?, ?, ?, ?, 'failed', 'error', ?, ?, ?)
                        ON CONFLICT(doc_id, q_num) DO UPDATE SET
                            status='failed', validation_status='error', error_message=excluded.error_message, updated_at=excluded.updated_at
                        """,
                        (ctx["doc_id"], ctx["q_num"], ctx["question_id"], ctx["q_hash"], ctx["official_answer"], str(e)[:400], now_iso, now_iso),
                    )
                    conn.commit()
                raise
