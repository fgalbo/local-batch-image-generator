from __future__ import annotations

import csv
import json
from pathlib import Path

from .models import PromptItem


SUPPORTED_COLUMNS = {
    "prompt",
    "asset_id",
    "category",
    "filename_prefix",
    "background",
    "size",
    "quality",
}


def parse_text_prompts(text: str, source: str = "pasted text") -> list[PromptItem]:
    items: list[PromptItem] = []
    for index, raw_line in enumerate(text.splitlines(), start=1):
        prompt = raw_line.strip()
        if not prompt or prompt.startswith("#"):
            continue
        items.append(
            PromptItem(
                prompt=prompt,
                source=source,
                row_number=index,
            )
        )
    if not items:
        raise ValueError("No prompts were found in the pasted text.")
    return items


def parse_prompt_file(file_path: str | Path) -> list[PromptItem]:
    path = Path(file_path)
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return parse_text_prompts(path.read_text(encoding="utf-8"), source=path.name)
    if suffix == ".csv":
        return parse_csv_prompts(path)
    if suffix == ".json":
        return parse_json_prompts(path)
    raise ValueError(f"Unsupported file type: {path.suffix}")


def parse_csv_prompts(path: Path) -> list[PromptItem]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if not reader.fieldnames:
            raise ValueError("CSV file is missing a header row.")

        normalized_headers = {header.strip().lower(): header for header in reader.fieldnames if header}
        if "prompt" not in normalized_headers:
            raise ValueError("CSV file must include a 'prompt' column.")

        items: list[PromptItem] = []
        for row_number, row in enumerate(reader, start=2):
            normalized_row = {
                key.strip().lower(): clean_optional_value(value)
                for key, value in row.items()
                if key is not None and key.strip().lower() in SUPPORTED_COLUMNS
            }
            prompt = normalized_row.get("prompt", "")
            if not prompt:
                continue
            items.append(
                PromptItem(
                    prompt=prompt,
                    asset_id=normalized_row.get("asset_id", ""),
                    category=normalized_row.get("category", ""),
                    filename_prefix=normalized_row.get("filename_prefix", ""),
                    background=normalize_background_value(normalized_row.get("background", "")),
                    size=normalized_row.get("size", ""),
                    quality=normalize_choice_value(normalized_row.get("quality", "")),
                    source=path.name,
                    row_number=row_number,
                )
            )
    if not items:
        raise ValueError("No prompts were found in the CSV file.")
    return items


def parse_json_prompts(path: Path) -> list[PromptItem]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(payload, list):
        raise ValueError("JSON prompt files must contain an array.")

    items: list[PromptItem] = []
    for row_number, entry in enumerate(payload, start=1):
        if isinstance(entry, str):
            prompt = entry.strip()
            if not prompt:
                continue
            items.append(PromptItem(prompt=prompt, source=path.name, row_number=row_number))
            continue

        if not isinstance(entry, dict):
            raise ValueError("Each JSON item must be either a string or an object.")

        normalized = {str(key).strip().lower(): clean_optional_value(value) for key, value in entry.items()}
        prompt = normalized.get("prompt", "")
        if not prompt:
            continue
        items.append(
            PromptItem(
                prompt=prompt,
                asset_id=normalized.get("asset_id", ""),
                category=normalized.get("category", ""),
                filename_prefix=normalized.get("filename_prefix", ""),
                background=normalize_background_value(normalized.get("background", "")),
                size=normalized.get("size", ""),
                quality=normalize_choice_value(normalized.get("quality", "")),
                source=path.name,
                row_number=row_number,
            )
        )

    if not items:
        raise ValueError("No prompts were found in the JSON file.")
    return items


def clean_optional_value(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def normalize_choice_value(value: str) -> str:
    return value.strip().lower()


def normalize_background_value(value: str) -> str:
    lowered = value.strip().lower()
    if lowered in {"transparent", "opaque", "auto"}:
        return lowered
    if lowered in {"true", "yes", "1"}:
        return "transparent"
    if lowered in {"false", "no", "0"}:
        return "opaque"
    return ""
