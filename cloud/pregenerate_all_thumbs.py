import sys
from pathlib import Path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from database.db_manager import DatabaseManager
from utils.thumbnail_generator import ensure_thumbnail_for_item
from utils.logger import setup_logger

logger = setup_logger("pregenerate_thumbs")

def pregenerate_all():
    db_path = ROOT_DIR / "data" / "courses.db"
    db = DatabaseManager(str(db_path))
    conn = db._get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM videos WHERE channel_id = -1004454195218 ORDER BY message_id ASC")
    rows = cursor.fetchall()
    total = len(rows)
    logger.info(f"Pre-generating thumbnails for all {total} items in database...")

    success = 0
    errors = 0
    for idx, r in enumerate(rows, 1):
        item = db._row_to_video_record(r)
        try:
            # We set force=True for Algebra or any item that needs refresh
            p = ensure_thumbnail_for_item(item.to_dict(), force=True)
            success += 1
            if idx % 50 == 0 or idx == total:
                logger.info(f"Progress: {idx}/{total} thumbnails ready ({item.resolved_filename})")
        except Exception as ex:
            errors += 1
            logger.warning(f"Error on {item.message_id} ({item.resolved_filename}): {ex}")

    logger.info(f"Finished! Total {success}/{total} thumbnails pre-generated. Errors: {errors}")

if __name__ == "__main__":
    pregenerate_all()
