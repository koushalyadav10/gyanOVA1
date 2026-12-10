from pathlib import Path

p_scanner = Path("core/channel_scanner.py")
text = p_scanner.read_text(encoding="utf-8")

old_scanner = """        min_id = 0
        if incremental:
            existing = self.db_manager.get_channel(channel_info.channel_id)
            if existing and existing.last_scanned_message_id > 0:
                min_id = existing.last_scanned_message_id
                logger.info(f"Incremental scan starting after message ID: {min_id}")"""

new_scanner = """        min_id = 0
        if incremental:
            if channel_info.last_scanned_message_id and channel_info.last_scanned_message_id > 0:
                min_id = channel_info.last_scanned_message_id
            else:
                existing = self.db_manager.get_channel(channel_info.channel_id)
                if existing and existing.last_scanned_message_id > 0:
                    min_id = existing.last_scanned_message_id
            logger.info(f"Incremental scan starting after message ID: {min_id}")"""

if old_scanner in text:
    p_scanner.write_text(text.replace(old_scanner, new_scanner, 1), encoding="utf-8")
    print("Updated core/channel_scanner.py successfully.")
else:
    print("Target not found in core/channel_scanner.py")

p_server = Path("web/server.py")
text_server = p_server.read_text(encoding="utf-8")

old_server = """            if ch_info.last_scanned_message_id > max_vid_id and max_vid_id > 0:
                logger.info(f"Rewinding channel last_scanned_message_id from {ch_info.last_scanned_message_id} to {max_vid_id}")
                ch_info.last_scanned_message_id = max_vid_id
                db.upsert_channel(ch_info)"""

new_server = """            if ch_info.last_scanned_message_id > max_vid_id and max_vid_id > 0:
                logger.info(f"Rewinding channel last_scanned_message_id from {ch_info.last_scanned_message_id} to {max_vid_id}")
                c.execute("UPDATE channels SET last_scanned_message_id = ? WHERE channel_id = ?", (max_vid_id, target_channel_id))
                conn.commit()
                ch_info.last_scanned_message_id = max_vid_id"""

if old_server in text_server:
    p_server.write_text(text_server.replace(old_server, new_server, 1), encoding="utf-8")
    print("Updated web/server.py successfully.")
else:
    print("Target not found in web/server.py")
