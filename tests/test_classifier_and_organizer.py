"""
Unit tests for ContentClassifier and ContentOrganizer.
Verifies taxonomy classification, announcement context association, sequential naming, and tree building.
"""

import tempfile
from pathlib import Path
import pytest

from core.classifier import ContentClassifier
from core.organizer import ContentOrganizer
from database.db_manager import DatabaseManager
from database.models import ChannelInfo


@pytest.fixture
def classifier():
    return ContentClassifier()


def test_structured_caption_classification(classifier):
    caption = "Subject: Mathematics | Chapter: Profit and Loss | Class 01 - Basics"
    subj, chap, title, conf = classifier.classify_video(caption, "video1.mp4")

    assert subj == "Mathematics"
    assert chap == "Profit And Loss"
    assert "Class 01" in title or "Basics" in title
    assert conf >= 0.85


def test_keyword_matching_classification(classifier):
    # Caption contains topic keywords from English grammar
    caption = "Today's lecture covers Tenses and Noun rules in English Grammar"
    subj, chap, title, conf = classifier.classify_video(caption, "eng_01.mp4")

    assert subj == "English"
    assert chap in ("Tenses", "Grammar", "Noun")
    assert conf >= 0.70


def test_announcement_context_inheritance(classifier):
    # A video message with minimal caption preceded by an announcement message
    announcement = "Chapter 4: Ratio and Proportion"
    video_caption = "Part 1 Introduction"
    video_filename = "vid_lec_1.mp4"

    subj, chap, title, conf = classifier.classify_video(
        caption=video_caption,
        filename=video_filename,
        nearby_announcement=announcement
    )

    assert subj == "Mathematics"
    assert "Ratio And Proportion" in chap
    assert "Part 1" in title
    assert conf >= 0.75


def test_unclassified_fallback(classifier):
    # Ambiguous or non-matching text
    caption = "hello guys check this out"
    subj, chap, title, conf = classifier.classify_video(caption, "clip.mp4")

    assert subj == "Unclassified"
    assert conf < 0.50


def test_sequential_video_naming_and_tree_organization():
    with tempfile.TemporaryDirectory() as tmpdir:
        base_dl = Path(tmpdir) / "downloads"
        db_path = Path(tmpdir) / "test.db"
        db_mgr = DatabaseManager(db_path)
        organizer = ContentOrganizer(db_mgr, base_dl)

        ch = ChannelInfo(channel_id=-1001, title="Test Channel")
        db_mgr.upsert_channel(ch)

        # Raw items representing videos scanned in chronological order
        raw_items = [
            {
                "message_id": 101,
                "message_date": "2026-11-20T10:00:00",
                "original_caption": "Subject: Reasoning | Chapter: Coding Decoding | Lecture 1",
                "original_filename": "cd_part1.mp4",
                "file_size": 50000000,
                "duration_seconds": 1800,
                "nearby_context": ""
            },
            {
                "message_id": 102,
                "message_date": "2026-11-20T11:00:00",
                "original_caption": "Subject: Reasoning | Chapter: Coding Decoding | Lecture 2",
                "original_filename": "cd_part2.mp4",
                "file_size": 60000000,
                "duration_seconds": 2100,
                "nearby_context": ""
            },
            {
                "message_id": 103,
                "message_date": "2026-11-20T12:00:00",
                "original_caption": "Subject: Mathematics | Chapter: Percentage | Part 1",
                "original_filename": "percent_1.mp4",
                "file_size": 45000000,
                "duration_seconds": 1500,
                "nearby_context": ""
            }
        ]

        records = organizer.process_and_classify_scanned_items(raw_items, channel_id=-1001)
        assert len(records) == 3

        # Check sequential numbering:
        # cd_part1 -> 01 - ...
        # cd_part2 -> 02 - ...
        cd_videos = [r for r in records if r.chapter == "Coding Decoding"]
        assert len(cd_videos) == 2
        assert cd_videos[0].resolved_filename.startswith("01 - ")
        assert cd_videos[1].resolved_filename.startswith("02 - ")
        assert cd_videos[0].sequence_index == 1
        assert cd_videos[1].sequence_index == 2

        # Check Percentage:
        pct_videos = [r for r in records if r.chapter == "Percentage"]
        assert len(pct_videos) == 1
        assert pct_videos[0].resolved_filename.startswith("01 - ")

        # Test Tree Building
        tree = organizer.build_folder_tree(-1001)
        assert "Reasoning" in tree.children
        assert "Mathematics" in tree.children
        assert "Coding Decoding" in tree.children["Reasoning"].children
        assert len(tree.children["Reasoning"].children["Coding Decoding"].videos) == 2

        # Test Renaming Chapter
        organizer.rename_chapter(-1001, "Reasoning", "Coding Decoding", "Coding and Decoding Advanced")
        updated_tree = organizer.build_folder_tree(-1001)
        assert "Coding and Decoding Advanced" in updated_tree.children["Reasoning"].children
        assert "Coding Decoding" not in updated_tree.children["Reasoning"].children

        db_mgr.close()
