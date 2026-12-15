"""Giữ dữ liệu vừa đủ: ảnh chụp người lạ / nghi giả mạo là dữ liệu cá nhân, quá hạn thì xóa."""
import logging
import time

from ..core.config import SNAPSHOT_DIR, settings

log = logging.getLogger("retention")


def purge_old_snapshots() -> int:
    """Xóa ảnh cũ hơn snapshot_retention_days ngày (0 = giữ mãi). Trả số ảnh đã xóa."""
    days = settings.snapshot_retention_days
    if days <= 0:
        return 0
    cutoff = time.time() - days * 86400
    removed = 0
    for f in SNAPSHOT_DIR.glob("*.jpg"):
        try:
            if f.stat().st_mtime < cutoff:
                f.unlink()
                removed += 1
        except OSError:
            log.warning("Không xóa được %s", f.name)
    if removed:
        log.info("Đã xóa %d ảnh chụp quá %d ngày", removed, days)
    return removed
