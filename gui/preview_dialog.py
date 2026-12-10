"""
Folder Structure Preview & Review Dialog.
Visualizes hierarchical organization (Subject -> Chapter -> Videos),
highlights Unclassified content, and enables folder renaming, merging, and video relocation.
"""

from typing import Optional, Dict, Any, List
from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QTreeWidget, QTreeWidgetItem, QInputDialog, QMessageBox,
    QMenu, QHeaderView, QFrame
)

from core.organizer import ContentOrganizer
from database.models import FolderNode, VideoRecord
from database.db_manager import DatabaseManager
from utils.filename_utils import format_bytes
from utils.logger import setup_logger

logger = setup_logger("preview_dialog")


class PreviewDialog(QDialog):
    """Interactive preview and review screen for folder hierarchy."""
    structure_updated = Signal()

    def __init__(self, channel_id: int, organizer: ContentOrganizer, db_manager: DatabaseManager, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Course Structure Preview & Folder Review")
        self.resize(750, 580)
        self.setModal(True)

        self.channel_id = channel_id
        self.organizer = organizer
        self.db_manager = db_manager

        self._init_ui()
        self.reload_tree()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(18, 18, 18, 18)

        # Header info
        header_layout = QHBoxLayout()
        header_title = QLabel("Folder Organization Preview")
        header_title.setStyleSheet("font-size: 16px; font-weight: 700; color: #F8FAFC;")
        header_layout.addWidget(header_title)
        header_layout.addStretch()

        self.lbl_stats = QLabel("Loading...")
        self.lbl_stats.setStyleSheet("color: #38BDF8; font-weight: 600;")
        header_layout.addWidget(self.lbl_stats)
        layout.addLayout(header_layout)

        info_lbl = QLabel(
            "Review how videos are organized into Subjects and Chapters.\n"
            "Right-click any folder to Rename or Merge. Items in 'Unclassified' can be relocated."
        )
        info_lbl.setStyleSheet("color: #94A3B8; font-size: 11px;")
        layout.addWidget(info_lbl)

        # Tree Widget
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Folder / Video Name", "Size", "Message ID", "Confidence"])
        self.tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.tree.header().setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.header().setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        self.tree.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._show_context_menu)
        layout.addWidget(self.tree)

        # Action Buttons
        btn_box = QHBoxLayout()
        self.btn_rename = QPushButton("Rename Selected")
        self.btn_rename.clicked.connect(self._on_rename_selected)
        btn_box.addWidget(self.btn_rename)

        self.btn_merge = QPushButton("Merge Chapter...")
        self.btn_merge.clicked.connect(self._on_merge_chapter)
        btn_box.addWidget(self.btn_merge)

        self.btn_move_video = QPushButton("Move Video to...")
        self.btn_move_video.clicked.connect(self._on_move_video)
        btn_box.addWidget(self.btn_move_video)

        btn_box.addStretch()

        self.btn_close = QPushButton("Close")
        self.btn_close.setProperty("class", "primary-btn")
        self.btn_close.clicked.connect(self.accept)
        btn_box.addWidget(self.btn_close)

        layout.addLayout(btn_box)

    def reload_tree(self):
        """Populates the tree widget from the organizer's current folder structure."""
        self.tree.clear()
        root_node = self.organizer.build_folder_tree(self.channel_id)

        total_subjects = len(root_node.children)
        total_chapters = 0
        total_videos = 0
        unclassified_count = 0

        for subj_name, subj_node in sorted(root_node.children.items()):
            subj_item = QTreeWidgetItem(self.tree)
            is_unclass = (subj_name.lower() == "unclassified")
            icon = "⚠️" if is_unclass else "📚"
            subj_item.setText(0, f"{icon} {subj_name} ({subj_node.video_count} videos)")
            subj_item.setData(0, Qt.ItemDataRole.UserRole, {"type": "subject", "subject": subj_name})
            if is_unclass:
                subj_item.setForeground(0, Qt.GlobalColor.yellow)

            for chap_name, chap_node in sorted(subj_node.children.items()):
                total_chapters += 1
                chap_item = QTreeWidgetItem(subj_item)
                chap_item.setText(0, f"📁 {chap_name} ({chap_node.video_count} videos)")
                chap_item.setData(0, Qt.ItemDataRole.UserRole, {
                    "type": "chapter",
                    "subject": subj_name,
                    "chapter": chap_name
                })

                # Sort videos chronologically / by sequence index
                sorted_videos = sorted(chap_node.videos, key=lambda v: (v.sequence_index, v.message_id))
                for v in sorted_videos:
                    total_videos += 1
                    if is_unclass or v.subject.lower() == "unclassified":
                        unclassified_count += 1

                    v_item = QTreeWidgetItem(chap_item)
                    v_item.setText(0, f"🎥 {v.resolved_filename}")
                    v_item.setText(1, format_bytes(v.file_size))
                    v_item.setText(2, str(v.message_id))
                    conf_pct = f"{int(v.confidence_score * 100)}%"
                    v_item.setText(3, conf_pct)
                    v_item.setData(0, Qt.ItemDataRole.UserRole, {
                        "type": "video",
                        "subject": subj_name,
                        "chapter": chap_name,
                        "video": v
                    })

        self.tree.expandAll()
        self.lbl_stats.setText(
            f"Subjects: {total_subjects} | Chapters: {total_chapters} | Videos: {total_videos} "
            f"(Unclassified: {unclassified_count})"
        )

    def _show_context_menu(self, position):
        item = self.tree.itemAt(position)
        if not item:
            return

        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return

        menu = QMenu(self)
        item_type = data.get("type")

        if item_type == "subject":
            rename_act = menu.addAction(f"Rename Subject '{data['subject']}'")
            rename_act.triggered.connect(lambda: self._prompt_rename_subject(data['subject']))

        elif item_type == "chapter":
            rename_act = menu.addAction(f"Rename Chapter '{data['chapter']}'")
            rename_act.triggered.connect(lambda: self._prompt_rename_chapter(data['subject'], data['chapter']))
            merge_act = menu.addAction(f"Merge Chapter '{data['chapter']}' into another...")
            merge_act.triggered.connect(lambda: self._prompt_merge_chapter(data['subject'], data['chapter']))

        elif item_type == "video":
            move_act = menu.addAction("Move Video to another Subject/Chapter...")
            move_act.triggered.connect(lambda: self._prompt_move_video(data["video"]))

        menu.exec(self.tree.viewport().mapToGlobal(position))

    def _on_rename_selected(self):
        item = self.tree.currentItem()
        if not item:
            QMessageBox.information(self, "Select Item", "Please select a Subject or Chapter to rename.")
            return
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if not data:
            return
        if data.get("type") == "subject":
            self._prompt_rename_subject(data["subject"])
        elif data.get("type") == "chapter":
            self._prompt_rename_chapter(data["subject"], data["chapter"])

    def _on_merge_chapter(self):
        item = self.tree.currentItem()
        if not item:
            QMessageBox.information(self, "Select Chapter", "Please select a Chapter to merge.")
            return
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data and data.get("type") == "chapter":
            self._prompt_merge_chapter(data["subject"], data["chapter"])
        else:
            QMessageBox.information(self, "Invalid Selection", "Please select a Chapter node to merge.")

    def _on_move_video(self):
        item = self.tree.currentItem()
        if not item:
            QMessageBox.information(self, "Select Video", "Please select a Video to move.")
            return
        data = item.data(0, Qt.ItemDataRole.UserRole)
        if data and data.get("type") == "video":
            self._prompt_move_video(data["video"])
        else:
            QMessageBox.information(self, "Invalid Selection", "Please select a Video item to move.")

    def _prompt_rename_subject(self, old_subj: str):
        new_name, ok = QInputDialog.getText(self, "Rename Subject", "Enter new subject name:", text=old_subj)
        if ok and new_name.strip() and new_name.strip() != old_subj:
            count = self.organizer.rename_subject(self.channel_id, old_subj, new_name.strip())
            logger.info(f"Renamed subject '{old_subj}' to '{new_name}' ({count} records updated).")
            self.reload_tree()
            self.structure_updated.emit()

    def _prompt_rename_chapter(self, subj: str, old_chap: str):
        new_name, ok = QInputDialog.getText(self, "Rename Chapter", "Enter new chapter name:", text=old_chap)
        if ok and new_name.strip() and new_name.strip() != old_chap:
            count = self.organizer.rename_chapter(self.channel_id, subj, old_chap, new_name.strip())
            logger.info(f"Renamed chapter '{old_chap}' to '{new_name}' in subject '{subj}' ({count} updated).")
            self.reload_tree()
            self.structure_updated.emit()

    def _prompt_merge_chapter(self, subj: str, old_chap: str):
        target_name, ok = QInputDialog.getText(
            self,
            "Merge Chapter",
            f"Merge all videos from '{old_chap}' into which existing or new chapter?",
            text=old_chap
        )
        if ok and target_name.strip() and target_name.strip() != old_chap:
            count = self.organizer.rename_chapter(self.channel_id, subj, old_chap, target_name.strip())
            logger.info(f"Merged chapter '{old_chap}' into '{target_name}' ({count} records).")
            self.reload_tree()
            self.structure_updated.emit()

    def _prompt_move_video(self, video: VideoRecord):
        target_subj, ok1 = QInputDialog.getText(
            self,
            "Target Subject",
            "Enter target Subject name for this video:",
            text=video.subject
        )
        if not ok1 or not target_subj.strip():
            return

        target_chap, ok2 = QInputDialog.getText(
            self,
            "Target Chapter",
            "Enter target Chapter name for this video:",
            text=video.chapter
        )
        if not ok2 or not target_chap.strip():
            return

        self.organizer.move_video(self.channel_id, video.message_id, target_subj.strip(), target_chap.strip())
        logger.info(f"Moved video {video.message_id} to {target_subj} / {target_chap}")
        self.reload_tree()
        self.structure_updated.emit()
