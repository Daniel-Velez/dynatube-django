"""Download storage budgets, including partial and postprocessed files."""
from pathlib import Path

def directory_bytes(root: Path) -> int:
    total = 0
    if not root.exists():
        return 0
    for path in root.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except (FileNotFoundError, PermissionError):
            continue
    return total
