"""
Smart Content Classifier for Educational Telegram Channels.
Extracts Subject, Chapter, and Lecture titles from message captions, filenames,
and surrounding announcement context using heuristic pattern matching and NLP rules.
"""

import re
from typing import Dict, Any, Optional, Tuple, List
from utils.logger import setup_logger

logger = setup_logger("content_classifier")

# Broad taxonomy of educational subjects and common chapter keywords
# (Not restrictive: acts as a baseline heuristic library for classification scoring)
SUBJECT_TAXONOMY = {
    "Mathematics": [
        "math", "maths", "mathematics", "quantitative", "quant", "arithmetic", "algebra",
        "profit and loss", "percentage", "ratio and proportion", "ratio", "proportion",
        "average", "time and work", "pipes and cistern", "speed distance time", "boat and stream",
        "simple interest", "compound interest", "si and ci", "mensuration", "geometry",
        "trigonometry", "number system", "hcf", "lcm", "permutation", "combination", "probability"
    ],
    "English": [
        "english", "verbal", "grammar", "tenses", "noun", "pronoun", "adjective", "adverb",
        "preposition", "conjunction", "voice", "narration", "active passive", "direct indirect",
        "comprehension", "reading comprehension", "vocabulary", "vocab", "synonyms", "antonyms",
        "idioms", "phrases", "one word substitution", "error detection", "fillers", "cloze test"
    ],
    "Reasoning": [
        "reasoning", "logical reasoning", "series", "number series", "coding decoding",
        "blood relation", "direction sense", "syllogism", "order and ranking", "sitting arrangement",
        "seating arrangement", "puzzle", "inequality", "analogy", "classification", "clock",
        "calendar", "dice", "cube", "venn diagram", "statement assumption", "statement conclusion"
    ],
    "General Knowledge": [
        "gk", "gs", "general knowledge", "general studies", "general awareness",
        "history", "ancient history", "medieval history", "modern history", "national movement",
        "geography", "physical geography", "indian geography", "world geography",
        "polity", "indian constitution", "preamble", "fundamental rights", "parliament", "judiciary",
        "economics", "economy", "macroeconomics", "inflation", "banking", "budget",
        "current affairs", "ca", "static gk"
    ],
    "Science": [
        "science", "general science", "physics", "chemistry", "biology", "zoology", "botany",
        "cell", "human body", "genetics", "diseases", "vitamins", "periodic table",
        "motion", "work energy", "gravitation", "optics", "electricity", "magnetism"
    ],
    "Computer Science": [
        "computer", "computer awareness", "programming", "python", "java", "c++",
        "operating system", "os", "dbms", "database", "networking", "data structures",
        "algorithms", "cyber security", "software engineering", "web development"
    ]
}


class ContentClassifier:
    """Classifies video lessons into hierarchical Subject and Chapter folders."""

    def __init__(self, custom_rules: Optional[Dict[str, Any]] = None):
        self.custom_rules = custom_rules or {}

    def classify_video(
        self,
        caption: str,
        filename: str,
        nearby_announcement: str = ""
    ) -> Tuple[str, str, str, float]:
        """
        Extracts:
        (Subject, Chapter, CleanTitle, ConfidenceScore)

        Confidence Score:
        - 0.90 to 1.0: Explicit tags or subject/chapter delimiters found.
        - 0.65 to 0.89: Good keyword matching with surrounding context.
        - Below 0.50: Low confidence (routed to Unclassified).
        """
        combined_text = f"{caption} {nearby_announcement}".strip()
        name_without_ext = filename.rsplit(".", 1)[0] if filename else ""

        # 1. First, check structured delimiters in caption or announcement
        # e.g., "Subject: Mathematics | Chapter: Profit and Loss | Class 01"
        # or "Maths - Percentage - Lecture 1"
        subject, chapter, title, score = self._try_structured_extraction(combined_text)
        if score >= 0.85:
            return self._sanitize_result(subject, chapter, title, score, filename)

        # 2. Try nearby announcement context if present
        if nearby_announcement:
            ann_subj, ann_chap = self._extract_from_announcement(nearby_announcement)
            if ann_chap:
                subject = ann_subj or self._infer_subject_from_chapter(ann_chap) or "General Studies"
                clean_title = self._clean_title_string(caption or name_without_ext) or f"Lesson - {ann_chap}"
                return self._sanitize_result(subject, ann_chap, clean_title, 0.80, filename)

        # 3. Check keywords across caption and filename
        text_to_search = f"{caption} {name_without_ext}"
        matched_subj, matched_chap, kw_score = self._match_taxonomy(text_to_search)
        if matched_subj and matched_chap:
            clean_title = self._clean_title_string(caption or name_without_ext)
            return self._sanitize_result(matched_subj, matched_chap, clean_title, kw_score, filename)
        elif matched_chap:
            subj = self._infer_subject_from_chapter(matched_chap) or "General"
            clean_title = self._clean_title_string(caption or name_without_ext)
            return self._sanitize_result(subj, matched_chap, clean_title, 0.70, filename)
        elif matched_subj:
            clean_title = self._clean_title_string(caption or name_without_ext)
            return self._sanitize_result(matched_subj, "General", clean_title, 0.60, filename)

        # 4. Low confidence fallback
        fallback_title = self._clean_title_string(caption or name_without_ext) or "Lecture Video"
        return "Unclassified", "General", fallback_title, 0.20

    def _try_structured_extraction(self, text: str) -> Tuple[Optional[str], Optional[str], Optional[str], float]:
        """Looks for explicit labeled patterns like 'Subject Name : ...' or 'Topic Name : ...'."""
        if not text:
            return None, None, None, 0.0

        clean_text = re.sub(r'\*{1,2}', '', text)
        subj = None
        chap = None
        title = None

        # 1. Structured Subject Name: e.g. "Subject Name : 🎯 Maths Special Champions 5.0 Batch"
        subj_match = re.search(r'Subject(?:\s*Name)?\s*[:\-]\s*[`\'"]?([^`\'"\n\r]+)', clean_text, re.IGNORECASE)
        if subj_match:
            s_raw = subj_match.group(1).strip()
            s_lower = s_raw.lower()
            if "math" in s_lower or "quant" in s_lower or "arithmetic" in s_lower:
                subj = "Mathematics"
            elif "reasoning" in s_lower:
                subj = "Reasoning"
            elif "english" in s_lower:
                subj = "English"
            elif "science" in s_lower:
                subj = "Science"
            elif any(k in s_lower for k in ["gs", "gk", "polity", "history", "geography", "economics", "current affairs"]):
                subj = "General Studies"
            else:
                subj = re.sub(r'[^a-zA-Z0-9\s]', '', s_raw).strip().title()

        # 2. Structured Topic Name: e.g. "Topic Name : `PROFIT & LOSS`" or "Topic: 🎯 Maths Special Champions 5•0 Batch → Algebra"
        topic_match = re.search(r'Topic(?:\s*Name)?\s*[:\-]\s*[`\'"]?([^`\'"\n\r]+)', clean_text, re.IGNORECASE)
        if topic_match:
            t_raw = topic_match.group(1).strip()
            t_clean = re.sub(r'[`\'\*\"]', '', t_raw).strip()
            t_clean = re.sub(r'^[–\-\s:]+', '', t_clean)
            if '→' in t_clean or '->' in t_clean:
                prefix, suffix = re.split(r'\s*(?:→|->)\s*', t_clean, maxsplit=1)
                p_low = prefix.lower()
                if not subj:
                    if any(k in p_low for k in ("math", "quant", "arithmetic")):
                        subj = "Mathematics"
                    elif "reasoning" in p_low:
                        subj = "Reasoning"
                    elif "english" in p_low:
                        subj = "English"
                    elif "science" in p_low:
                        subj = "Science"
                    elif any(k in p_low for k in ("gs", "gk", "general")):
                        subj = "General Studies"
                t_clean = suffix.strip()
            t_clean = t_clean.replace("&", "and")
            
            # If topic is generic like "GS BY HIMANSHU SIR", check if specific subject like (Polity) is mentioned
            t_lower = t_clean.lower()
            if "by" in t_lower and ("sir" in t_lower or "mam" in t_lower or "ma'am" in t_lower):
                if re.search(r'\bpolity\b', clean_text, re.IGNORECASE):
                    chap = "Polity"
                elif re.search(r'\bgeography\b', clean_text, re.IGNORECASE):
                    chap = "Geography"
                elif re.search(r'\bhistory\b', clean_text, re.IGNORECASE):
                    chap = "History"
                elif re.search(r'\bphysics\b', clean_text, re.IGNORECASE):
                    chap = "Physics"
                elif re.search(r'\bchemistry\b', clean_text, re.IGNORECASE):
                    chap = "Chemistry"
                elif re.search(r'\bbiology\b', clean_text, re.IGNORECASE):
                    chap = "Biology"
                else:
                    chap = t_clean.title()
            else:
                chap = t_clean.title()

        # 3. Structured Title: e.g. "Title : (Video) (Profit & Loss 02) Profit & Loss 02 PDF [20-11-2026]"
        title = self._clean_title_string(clean_text)

        # Standard Subject/Chapter fallback from delimiters if not found yet
        if not subj or not chap:
            alt_subj_match = re.search(r'(?:Subject|Sub|Course)\s*[:\-]\s*([^|\n,;]+)', text, re.IGNORECASE)
            if alt_subj_match and not subj:
                subj = self._match_subject_name(alt_subj_match.group(1).strip()) or alt_subj_match.group(1).strip()

            alt_chap_match = re.search(r'(?:Chapter|Chap|Topic|Unit)\s*[:\-#]?\s*([^|\n,;]+)', text, re.IGNORECASE)
            if alt_chap_match and not chap:
                chap = alt_chap_match.group(1).strip()

        if subj and chap:
            return subj, chap.title(), title, 0.98
        elif chap:
            inferred = self._infer_subject_from_chapter(chap)
            return inferred or "General", chap.title(), title, 0.88
        elif subj:
            return subj, "General", title, 0.70

        return None, None, None, 0.0

    def _extract_from_announcement(self, announcement: str) -> Tuple[Optional[str], Optional[str]]:
        """Parses a text announcement message to identify chapter or subject."""
        # Check explicit chapter keywords
        chap_match = re.search(r'(?:Chapter|Chap|Topic|Unit)\s*[:\-#]?\s*([^|\n,;]+)', announcement, re.IGNORECASE)
        if chap_match:
            chap_candidate = chap_match.group(1).strip()
            # Clean up chapter candidate
            chap_candidate = re.sub(r'^(?:is|are|\d+[\.:\-])\s*', '', chap_candidate).strip()
            subj = self._infer_subject_from_chapter(chap_candidate)
            return subj, chap_candidate.title()

        # Search against taxonomy
        subj, chap, _ = self._match_taxonomy(announcement)
        return subj, chap

    def _match_taxonomy(self, text: str) -> Tuple[Optional[str], Optional[str], float]:
        """Matches text against the known subject taxonomy."""
        lower_text = " " + text.lower() + " "
        best_subj = None
        best_chap = None
        max_score = 0.0

        for subject, keywords in SUBJECT_TAXONOMY.items():
            for kw in keywords:
                # Look for whole word keyword boundary
                pattern = rf'\b{re.escape(kw)}\b'
                if re.search(pattern, lower_text):
                    # Check if kw is the subject itself or a chapter
                    if kw in ("math", "maths", "mathematics", "english", "reasoning", "gk", "science"):
                        if not best_subj:
                            best_subj = subject
                            max_score = max(max_score, 0.65)
                    else:
                        best_subj = subject
                        best_chap = kw.title()
                        max_score = max(max_score, 0.85)
                        break

        return best_subj, best_chap, max_score

    def _match_subject_name(self, candidate: str) -> Optional[str]:
        cand_lower = candidate.strip().lower()
        for subj, kws in SUBJECT_TAXONOMY.items():
            if cand_lower == subj.lower() or cand_lower in kws[:3]:
                return subj
        return None

    def _infer_subject_from_chapter(self, chapter: str) -> Optional[str]:
        chap_lower = chapter.lower()
        for subj, keywords in SUBJECT_TAXONOMY.items():
            for kw in keywords:
                if kw in chap_lower or chap_lower in kw:
                    return subj
        return None

    def _clean_title_string(self, raw_title: str) -> str:
        """Strips noise, decorative borders, links, hashtags, and telegram tags from titles."""
        if not raw_title:
            return ""

        # 1. First, check if there is an explicit 'Title :' line
        title_match = re.search(r'Title\s*[:\-]\s*([^\n\r]+)', raw_title, re.IGNORECASE)
        candidate = ""
        if title_match:
            candidate = title_match.group(1).strip()
        else:
            # Filter lines: skip decorative borders like '——— ✦ ... ✦ ———' or '=====' or '━━━━'
            for line in raw_title.splitlines():
                line_str = line.strip()
                if not line_str:
                    continue
                # Skip decorative border lines
                if re.match(r'^[—\-=_\*#~✦●★•\s\d]+$', line_str) or '✦' in line_str or '━' in line_str:
                    continue
                # Skip batch header lines
                if any(w in line_str.lower() for w in ["batch name", "subject name", "topic name", "extracted by"]):
                    continue
                candidate = line_str
                break

        if not candidate:
            candidate = raw_title.splitlines()[0].strip()

        # Clean markdown symbols
        cleaned = re.sub(r'[\*_`]', '', candidate)
        # Remove date stamps like [20-11-2026]
        cleaned = re.sub(r'\[\d{2}[-\.]\d{2}[-\.]\d{4}\]', '', cleaned)
        # Remove URLs
        cleaned = re.sub(r'https?://\S+', '', cleaned)
        # Remove hashtags
        cleaned = re.sub(r'#\w+', '', cleaned)

        # Repeatedly strip leading (Tag) brackets like (Video), (Polity), (Practice Set)
        while True:
            m = re.match(r'^\s*\([^)]*\)\s*(.+)$', cleaned)
            if m and m.group(1):
                cleaned = m.group(1).strip()
            else:
                break

        # If duplicate pattern like '(Algebra 01) Algebra 01', collapse
        dup_match = re.search(r'\(([^)]+)\)\s*(.+)', cleaned)
        if dup_match:
            c1, c2 = dup_match.group(1).strip(), dup_match.group(2).strip()
            cleaned = c2 if len(c2) >= len(c1) else c1

        # Clean extra symbols and whitespace
        cleaned = re.sub(r'[|►▶●★•✦—━]+', ' ', cleaned)
        cleaned = re.sub(r'\s+', ' ', cleaned).strip(" -:,.")
        return cleaned

    def _sanitize_result(
        self,
        subject: Optional[str],
        chapter: Optional[str],
        title: Optional[str],
        score: float,
        fallback_filename: str
    ) -> Tuple[str, str, str, float]:
        s = (subject or "Unclassified").strip().title()
        raw_c = (chapter or "General").strip()
        if "→" in raw_c or "->" in raw_c:
            raw_c = re.split(r'\s*(?:→|->)\s*', raw_c, maxsplit=1)[-1].strip()
        c = (raw_c or "General").title()
        c_low = re.sub(r'\s+', ' ', c.lower().replace('&', 'and')).strip()
        if c_low in ("profit loss", "profit and loss"):
            c = "Profit And Loss"
        elif c_low in ("static gk by shubham ma", "static gk by shubham maam"):
            c = "Static Gk By Shubham Maam"

        if s == "General Knowledge":
            s = "Science" if "science by" in c_low else "General Studies"
        if c_low == "maths operators":
            s = "Reasoning"
        elif c_low == "lmc series":
            s = "General Studies"

        t = (title or "").strip()
        if not t:
            t = fallback_filename.rsplit(".", 1)[0] if fallback_filename else "Video Lesson"
        return s, c, t, score
