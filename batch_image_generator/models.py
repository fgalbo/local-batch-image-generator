from __future__ import annotations

from dataclasses import asdict, dataclass


@dataclass(slots=True)
class PromptItem:
    prompt: str
    asset_id: str = ""
    category: str = ""
    filename_prefix: str = ""
    background: str = ""
    size: str = ""
    quality: str = ""
    source: str = ""
    row_number: int = 0

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


@dataclass(slots=True)
class RunSettings:
    model: str
    size: str
    quality: str
    output_format: str
    transparent_background: bool
    filename_prefix: str
    prompt_prefix: str
    prompt_suffix: str
    output_folder: str
    max_retries: int = 2
    output_compression: int = 90

    def as_dict(self) -> dict[str, object]:
        return asdict(self)
