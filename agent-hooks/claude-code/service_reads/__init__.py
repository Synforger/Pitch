"""Which areas a reading call to a service reads inside (see rules.py). Each part is loaded at its first use: most
calls read no service."""

from later import later_part

drive_lists, list_files, rclone_reads, rules = (
    later_part(f"{__name__}.{part}") for part in ("drive_lists", "list_files", "rclone_reads", "rules"))

__all__ = ["drive_lists", "list_files", "rclone_reads", "rules"]
