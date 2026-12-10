"""
Content Organizer and Folder Tree Manager.
Organizes scanned video records into sequential chapters, handles path generation,
and provides hierarchical tree models for GUI preview and folder editing (rename/merge/move).
"""

import re
from collections import defaultdict
from pathlib import Path
from typing import List, Dict, Any, Optional, Tuple

from core.classifier import ContentClassifier
from database.models import VideoRecord, FolderNode
from database.db_manager import DatabaseManager
from utils.filename_utils import sanitize_filename, generate_sequential_filename, format_bytes
from utils.logger import setup_logger

logger = setup_logger("content_organizer")


class ContentOrganizer:
    """Organizes videos into subject/chapter folders with sequential video naming."""

    def __init__(self, db_manager: DatabaseManager, base_download_dir: Path):
        self.db_manager = db_manager
        self.base_download_dir = Path(base_download_dir)
        self.classifier = ContentClassifier()

    def set_base_download_dir(self, new_dir: Path):
        self.base_download_dir = Path(new_dir)

    def process_and_classify_scanned_items(
        self,
        raw_items: List[Dict[str, Any]],
        channel_id: int
    ) -> List[VideoRecord]:
        """
        Classifies scanned raw video records, assigns sequential numbering,
        determines local storage paths, and saves them to the database.
        """
        # Step 1: Run classifier on each item
        preliminary_records: List[Dict[str, Any]] = []

        for item in raw_items:
            caption = item.get("original_caption", "")
            filename = item.get("original_filename", "")
            announcement = item.get("nearby_context", "")

            subj, chap, clean_title, conf = self.classifier.classify_video(caption, filename, announcement)

            # Determine extension
            ext = ".mp4"
            if filename and "." in filename:
                ext = "." + filename.rsplit(".", 1)[1].lower()

            preliminary_records.append({
                "item": item,
                "subject": subj,
                "chapter": chap,
                "clean_title": clean_title,
                "confidence": conf,
                "ext": ext,
                "message_id": item["message_id"]
            })

        # Step 2: Group by (Subject, Chapter) to compute chronological sequential numbering
        grouped = defaultdict(list)
        for rec in preliminary_records:
            key = (rec["subject"], rec["chapter"])
            grouped[key].append(rec)

        final_records: List[VideoRecord] = []

        for (subj, chap), rec_list in grouped.items():
            # Sort chronologically by message_id
            rec_list.sort(key=lambda x: x["message_id"])

            for idx, rec in enumerate(rec_list, start=1):
                item = rec["item"]
                clean_subj = sanitize_filename(subj, max_length=60)
                clean_chap = sanitize_filename(chap, max_length=60)

                # Check if lecture number is present in title e.g. "Algebra 05" or "Profit & Loss 02"
                lec_idx = idx
                num_match = re.search(r'\b0*(\d{1,3})\b', rec["clean_title"])
                if num_match:
                    try:
                        parsed_n = int(num_match.group(1))
                        if 0 < parsed_n < 500:
                            lec_idx = parsed_n
                    except Exception:
                        pass

                # Generate '01 - Title.mp4' or '01 - Title.pdf'
                resolved_filename = generate_sequential_filename(
                    index=lec_idx,
                    title=rec["clean_title"],
                    original_filename=item.get("original_filename"),
                    preferred_ext=rec["ext"]
                )

                # Local folder path: <download_dir>/<Subject>/<Chapter>/<01 - Title.ext>
                target_folder = self.base_download_dir / clean_subj / clean_chap
                target_path = target_folder / resolved_filename

                v_rec = VideoRecord(
                    channel_id=channel_id,
                    message_id=item["message_id"],
                    message_date=item["message_date"],
                    original_caption=item.get("original_caption", ""),
                    original_filename=item.get("original_filename", ""),
                    mime_type=item.get("mime_type", "video/mp4"),
                    file_size=item.get("file_size", 0),
                    duration_seconds=item.get("duration_seconds", 0),
                    subject=clean_subj,
                    chapter=clean_chap,
                    sequence_index=idx,
                    resolved_filename=resolved_filename,
                    local_file_path=str(target_path),
                    confidence_score=rec["confidence"],
                    is_classified=rec["confidence"] >= 0.50
                )
                final_records.append(v_rec)

        # Deduplicate against existing channel records (and within this batch) by safe multi-signal match
        deduped_records = self._filter_duplicate_records(final_records, channel_id)

        # Batch upsert into database
        self.db_manager.batch_upsert_videos(deduped_records)
        logger.info(
            f"Organized and classified {len(deduped_records)} videos "
            f"(skipped {len(final_records) - len(deduped_records)} duplicates) across {len(grouped)} chapters."
        )
        return deduped_records

    @staticmethod
    def _norm_dedup_title(fn: str, orig_fn: str) -> str:
        s = (fn or orig_fn or "").lower().strip()
        s = re.sub(r'\.[a-z0-9]{2,4}$', '', s)
        s = re.sub(r'^\d+\s*[-_.]\s*', '', s)
        s = s.replace('&', ' and ')
        s = re.sub(r'[^a-z0-9]+', ' ', s).strip()
        s = re.sub(r'\s+pdf$', '', s).strip()
        return s

    def _filter_duplicate_records(self, records: List[VideoRecord], channel_id: int) -> List[VideoRecord]:
        """Skips new message_ids that are exact duplicates of existing videos/PDFs in the channel."""
        if not records:
            return records
        existing = self.db_manager.get_videos_by_channel(channel_id)
        existing_mids = {v.message_id for v in existing}

        seen_title: Dict[Tuple[str, str, str], List[Tuple[int, int]]] = defaultdict(list)
        seen_bytes: Dict[Tuple[str, str, str, int, int], List[str]] = defaultdict(list)

        def _register(subj: str, chap: str, is_vid: bool, ntitle: str, dur: int, fsize: int):
            kind = "video" if is_vid else "pdf"
            if ntitle:
                seen_title[(subj, kind, ntitle)].append((dur, fsize))
            if fsize > 0:
                seen_bytes[(subj, chap.lower(), kind, fsize, dur if is_vid else 0)].append(ntitle)

        for v in existing:
            is_vid = (v.mime_type or "").startswith("video") or (v.duration_seconds or 0) > 0
            nt = self._norm_dedup_title(v.resolved_filename, v.original_filename)
            _register(v.subject or "", v.chapter or "", is_vid, nt, v.duration_seconds or 0, v.file_size or 0)

        kept: List[VideoRecord] = []
        for rec in records:
            if rec.message_id in existing_mids:
                kept.append(rec)
                continue
            is_vid = (rec.mime_type or "").startswith("video") or (rec.duration_seconds or 0) > 0
            kind = "video" if is_vid else "pdf"
            nt = self._norm_dedup_title(rec.resolved_filename, rec.original_filename)
            dur = rec.duration_seconds or 0
            fsize = rec.file_size or 0

            is_dup = False
            bkey = (rec.subject or "", (rec.chapter or "").lower(), kind, fsize, dur if is_vid else 0)
            if fsize > 0 and bkey in seen_bytes:
                nt_nums = re.findall(r'\d+', nt)
                for e_nt in seen_bytes[bkey]:
                    if not nt or not e_nt or nt == e_nt or (nt_nums and nt_nums == re.findall(r'\d+', e_nt)):
                        is_dup = True
                        break
            if not is_dup and nt and (rec.subject or "", kind, nt) in seen_title:
                for e_dur, e_size in seen_title[(rec.subject or "", kind, nt)]:
                    if is_vid:
                        if (dur > 0 and e_dur > 0 and abs(dur - e_dur) <= 2) or (dur == 0 and e_dur == 0 and fsize > 0 and fsize == e_size):
                            is_dup = True
                            break
                    else:
                        if fsize > 0 and fsize == e_size:
                            is_dup = True
                            break
            if not is_dup:
                _register(rec.subject or "", rec.chapter or "", is_vid, nt, dur, fsize)
                kept.append(rec)
        return kept

    def build_folder_tree(self, channel_id: int) -> FolderNode:
        """
        Builds a hierarchical tree representation of all videos for the channel.
        Root -> Subject Nodes -> Chapter Nodes -> Video lists.
        """
        videos = self.db_manager.get_videos_by_channel(channel_id)
        root = FolderNode(name="Root", path=str(self.base_download_dir))

        for v in videos:
            s_name = v.subject or "Unclassified"
            c_name = v.chapter or "General"

            # Subject node
            if s_name not in root.children:
                root.children[s_name] = FolderNode(
                    name=s_name,
                    path=str(self.base_download_dir / s_name),
                    is_subject=True
                )
            s_node = root.children[s_name]
            s_node.video_count += 1

            # Chapter node
            if c_name not in s_node.children:
                s_node.children[c_name] = FolderNode(
                    name=c_name,
                    path=str(self.base_download_dir / s_name / c_name),
                    is_chapter=True
                )
            c_node = s_node.children[c_name]
            c_node.video_count += 1
            c_node.videos.append(v)

        return root

    def recompute_folder_paths(self, channel_id: int):
        """
        Recomputes sequential filenames and local paths when the base download dir
        changes or when folders are reorganized.
        """
        videos = self.db_manager.get_videos_by_channel(channel_id)
        grouped = defaultdict(list)
        for v in videos:
            grouped[(v.subject, v.chapter)].append(v)

        for (subj, chap), v_list in grouped.items():
            v_list.sort(key=lambda x: (x.sequence_index, x.message_id))
            for idx, v in enumerate(v_list, start=1):
                clean_subj = sanitize_filename(v.subject, max_length=60)
                clean_chap = sanitize_filename(v.chapter, max_length=60)

                # Strip old prefix if already has '01 - '
                title_part = v.resolved_filename
                if " - " in title_part and title_part[:2].isdigit():
                    title_part = title_part.split(" - ", 1)[1]

                new_filename = generate_sequential_filename(
                    index=idx,
                    title=title_part or v.original_caption or f"Video {v.message_id}",
                    original_filename=v.original_filename
                )
                target_path = self.base_download_dir / clean_subj / clean_chap / new_filename

                self.db_manager.update_classification(
                    channel_id=channel_id,
                    message_id=v.message_id,
                    subject=clean_subj,
                    chapter=clean_chap,
                    resolved_filename=new_filename,
                    local_file_path=str(target_path)
                )

    def rename_subject(self, channel_id: int, old_subject: str, new_subject: str) -> int:
        """Renames a subject folder across all affected records."""
        clean_new = sanitize_filename(new_subject.strip())
        count = self.db_manager.apply_folder_rename(channel_id, old_subject, clean_new)
        self.recompute_folder_paths(channel_id)
        return count

    def rename_chapter(self, channel_id: int, subject: str, old_chapter: str, new_chapter: str) -> int:
        """Renames a chapter folder under a subject."""
        clean_new = sanitize_filename(new_chapter.strip())
        count = self.db_manager.apply_folder_rename(
            channel_id=channel_id,
            old_subject=subject,
            new_subject=subject,
            old_chapter=old_chapter,
            new_chapter=clean_new
        )
        self.recompute_folder_paths(channel_id)
        return count

    def move_video(self, channel_id: int, message_id: int, new_subject: str, new_chapter: str):
        """Moves a single video to a different subject and chapter."""
        video = self.db_manager.get_video_by_message_id(channel_id, message_id)
        if not video:
            return

        clean_subj = sanitize_filename(new_subject.strip())
        clean_chap = sanitize_filename(new_chapter.strip())

        self.db_manager.update_classification(
            channel_id=channel_id,
            message_id=message_id,
            subject=clean_subj,
            chapter=clean_chap,
            resolved_filename=video.resolved_filename,
            local_file_path=None
        )
        self.recompute_folder_paths(channel_id)
