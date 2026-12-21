import os
from pathlib import Path


def database_path() -> Path:
    configured = os.getenv("PUTER_LAB_DATA_DIR")
    data_dir = Path(configured).expanduser() if configured else Path.home() / ".puter-ai-coding-lab"
    return data_dir / "experiments.sqlite3"


def maximum_file_size() -> int:
    value = int(os.getenv("PUTER_LAB_MAX_FILE_SIZE", str(256 * 1024)))
    if not 1024 <= value <= 256 * 1024:
        raise ValueError("PUTER_LAB_MAX_FILE_SIZE must be between 1024 and 262144.")
    return value
