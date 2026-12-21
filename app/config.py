import os
import re
from dataclasses import dataclass
from pathlib import Path


_DEFAULT_MODELS = (
    ("DeepSeek V4 Flash", "deepseek/deepseek-v4-flash"),
    ("DeepSeek V4 Pro", "deepseek/deepseek-v4-pro"),
    ("DeepSeek V3.2", "deepseek/deepseek-v3.2"),
)
_MODEL_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,159}$")


@dataclass(frozen=True)
class ModelOption:
    label: str
    id: str


def configured_models(value: str | None = None) -> tuple[ModelOption, ...]:
    configured = os.getenv("PUTER_MODEL_IDS") if value is None else value
    if configured is None:
        return tuple(ModelOption(label, model_id) for label, model_id in _DEFAULT_MODELS)

    model_ids = [item.strip() for item in configured.split(",") if item.strip()]
    if not model_ids or len(model_ids) > 25:
        raise ValueError("PUTER_MODEL_IDS must contain between 1 and 25 model IDs.")

    options: list[ModelOption] = []
    seen: set[str] = set()
    known_labels = {model_id: label for label, model_id in _DEFAULT_MODELS}
    for model_id in model_ids:
        if not _MODEL_ID_PATTERN.fullmatch(model_id):
            raise ValueError(f"Invalid Puter model ID: {model_id!r}")
        if model_id in seen:
            continue
        seen.add(model_id)
        options.append(ModelOption(known_labels.get(model_id, model_id), model_id))
    return tuple(options)


def database_path() -> Path:
    configured = os.getenv("PUTER_LAB_DATA_DIR")
    data_dir = Path(configured).expanduser() if configured else Path.home() / ".puter-ai-coding-lab"
    return data_dir / "experiments.sqlite3"


def maximum_file_size() -> int:
    value = int(os.getenv("PUTER_LAB_MAX_FILE_SIZE", str(256 * 1024)))
    if not 1024 <= value <= 256 * 1024:
        raise ValueError("PUTER_LAB_MAX_FILE_SIZE must be between 1024 and 262144.")
    return value
