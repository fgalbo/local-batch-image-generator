from __future__ import annotations

import base64
import csv
import json
import os
import re
import time
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Callable

from openai import OpenAI

try:
    from openai import APIConnectionError, APITimeoutError, InternalServerError, RateLimitError
except ImportError:  # pragma: no cover - defensive fallback for SDK shape changes
    APIConnectionError = APITimeoutError = InternalServerError = RateLimitError = tuple()  # type: ignore[assignment]

from .models import PromptItem, RunSettings


EventCallback = Callable[[dict[str, object]], None]
VALID_SIZES = {"1024x1024", "1024x1536", "1536x1024", "auto"}
VALID_QUALITIES = {"low", "medium", "high", "auto"}
VALID_FORMATS = {"png", "webp", "jpeg"}
VALID_BACKGROUNDS = {"transparent", "opaque", "auto"}


class CancellationRequested(Exception):
    """Raised when the user stops the batch."""


class ManifestStore:
    def __init__(self, output_folder: Path) -> None:
        self.output_folder = output_folder
        self.manifest_path = output_folder / "manifest.json"
        self.csv_path = output_folder / "generation_log.csv"
        self.data = self._load_manifest()

    def _load_manifest(self) -> dict[str, object]:
        if not self.manifest_path.exists():
            return {
                "updated_at": utc_now_iso(),
                "output_folder": str(self.output_folder.resolve()),
                "runs": [],
                "entries": [],
            }
        try:
            payload = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
        payload.setdefault("updated_at", utc_now_iso())
        payload.setdefault("output_folder", str(self.output_folder.resolve()))
        payload.setdefault("runs", [])
        payload.setdefault("entries", [])
        return payload

    def start_run(self, run_record: dict[str, object]) -> None:
        self.data["updated_at"] = utc_now_iso()
        self.data["runs"].append(run_record)
        self._save_manifest()

    def append_entry(self, entry: dict[str, object]) -> None:
        self.data["updated_at"] = utc_now_iso()
        self.data["entries"].append(entry)
        self._save_manifest()
        self._append_csv_row(entry)

    def finish_run(self, run_id: str, summary: dict[str, object]) -> None:
        runs = self.data.get("runs", [])
        for run in runs:
            if isinstance(run, dict) and run.get("run_id") == run_id:
                run.update(summary)
                break
        self.data["updated_at"] = utc_now_iso()
        self._save_manifest()

    def _save_manifest(self) -> None:
        self.output_folder.mkdir(parents=True, exist_ok=True)
        self.manifest_path.write_text(
            json.dumps(self.data, indent=2, ensure_ascii=True),
            encoding="utf-8",
        )

    def _append_csv_row(self, entry: dict[str, object]) -> None:
        write_header = not self.csv_path.exists()
        self.output_folder.mkdir(parents=True, exist_ok=True)
        with self.csv_path.open("a", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(
                handle,
                fieldnames=[
                    "timestamp",
                    "run_id",
                    "status",
                    "prompt",
                    "final_prompt",
                    "filename",
                    "category",
                    "output_path",
                    "model",
                    "size",
                    "quality",
                    "background",
                    "output_format",
                    "attempts",
                    "error",
                ],
            )
            if write_header:
                writer.writeheader()
            settings = entry.get("settings", {})
            if not isinstance(settings, dict):
                settings = {}
            writer.writerow(
                {
                    "timestamp": entry.get("timestamp", ""),
                    "run_id": entry.get("run_id", ""),
                    "status": entry.get("status", ""),
                    "prompt": entry.get("prompt", ""),
                    "final_prompt": entry.get("final_prompt", ""),
                    "filename": entry.get("filename", ""),
                    "category": entry.get("category", ""),
                    "output_path": entry.get("output_path", ""),
                    "model": settings.get("model", ""),
                    "size": settings.get("size", ""),
                    "quality": settings.get("quality", ""),
                    "background": settings.get("background", ""),
                    "output_format": settings.get("output_format", ""),
                    "attempts": entry.get("attempts", ""),
                    "error": entry.get("error", ""),
                }
            )


class ImageBatchGenerator:
    def __init__(self, settings: RunSettings, emit: EventCallback, cancel_event) -> None:
        self.settings = settings
        self.emit = emit
        self.cancel_event = cancel_event
        self.client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"), max_retries=0, timeout=180.0)
        self.output_folder = Path(settings.output_folder)
        self.manifest_store = ManifestStore(self.output_folder)

    def run(self, items: list[PromptItem]) -> None:
        run_id = f"run-{datetime.now(UTC).strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:8]}"
        started_at = utc_now_iso()
        self.emit({"type": "run_started", "total": len(items), "run_id": run_id})
        self.manifest_store.start_run(
            {
                "run_id": run_id,
                "started_at": started_at,
                "status": "running",
                "settings": self.settings.as_dict(),
                "total_items": len(items),
            }
        )

        successes = 0
        failures = 0
        failed_items: list[PromptItem] = []
        used_paths: set[str] = set()

        try:
            for index, item in enumerate(items, start=1):
                self._check_cancel()
                try:
                    plan = build_generation_plan(
                        item=item,
                        index=index,
                        settings=self.settings,
                        output_folder=self.output_folder,
                        used_paths=used_paths,
                    )
                    used_paths.add(str(plan["output_path"]))
                    self.emit(
                        {
                            "type": "item_started",
                            "index": index,
                            "total": len(items),
                            "prompt": item.prompt,
                            "filename": plan["filename"],
                        }
                    )
                    entry = self._process_item(run_id, item, index, plan)
                except CancellationRequested:
                    raise
                except Exception as exc:  # noqa: BLE001 - keep one bad item from killing the batch
                    entry = build_planning_failure_entry(
                        run_id=run_id,
                        item=item,
                        index=index,
                        settings=self.settings,
                        output_folder=self.output_folder,
                        used_paths=used_paths,
                        error=format_error(exc),
                    )
                    used_paths.add(str(entry["output_path"]))
                self.manifest_store.append_entry(entry)

                if entry["status"] == "success":
                    successes += 1
                else:
                    failures += 1
                    failed_items.append(item)

                self.emit(
                    {
                        "type": "item_completed",
                        "index": index,
                        "total": len(items),
                        "entry": entry,
                        "item": item,
                    }
                )
        except CancellationRequested:
            finished_at = utc_now_iso()
            self.manifest_store.finish_run(
                run_id,
                {
                    "finished_at": finished_at,
                    "status": "cancelled",
                    "summary": {"successes": successes, "failures": failures, "cancelled": True},
                },
            )
            self.emit(
                {
                    "type": "run_finished",
                    "run_id": run_id,
                    "cancelled": True,
                    "successes": successes,
                    "failures": failures,
                    "failed_items": failed_items,
                }
            )
            return

        finished_at = utc_now_iso()
        self.manifest_store.finish_run(
            run_id,
            {
                "finished_at": finished_at,
                "status": "completed",
                "summary": {"successes": successes, "failures": failures, "cancelled": False},
            },
        )
        self.emit(
            {
                "type": "run_finished",
                "run_id": run_id,
                "cancelled": False,
                "successes": successes,
                "failures": failures,
                "failed_items": failed_items,
            }
        )

    def _process_item(
        self,
        run_id: str,
        item: PromptItem,
        index: int,
        plan: dict[str, object],
    ) -> dict[str, object]:
        final_prompt = str(plan["final_prompt"])
        output_path = Path(str(plan["output_path"]))
        output_path.parent.mkdir(parents=True, exist_ok=True)

        attempts = 0
        last_error = ""
        while attempts <= self.settings.max_retries:
            self._check_cancel()
            attempts += 1
            try:
                image_bytes, revised_prompt = self._generate_image(plan)
                output_path.write_bytes(image_bytes)
                return {
                    "run_id": run_id,
                    "timestamp": utc_now_iso(),
                    "index": index,
                    "status": "success",
                    "filename": output_path.name,
                    "prompt": item.prompt,
                    "final_prompt": final_prompt,
                    "revised_prompt": revised_prompt,
                    "timestamp_unix": int(time.time()),
                    "category": item.category,
                    "output_path": str(output_path.resolve()),
                    "error": "",
                    "attempts": attempts,
                    "source": item.source,
                    "row_number": item.row_number,
                    "settings": {
                        "model": plan["model"],
                        "size": plan["size"],
                        "quality": plan["quality"],
                        "background": plan["background"],
                        "output_format": plan["output_format"],
                    },
                }
            except CancellationRequested:
                raise
            except Exception as exc:  # noqa: BLE001 - batch should survive item failures
                last_error = format_error(exc)
                should_retry = attempts <= self.settings.max_retries and is_transient_error(exc)
                if should_retry:
                    self.emit(
                        {
                            "type": "retrying_item",
                            "index": index,
                            "attempt": attempts,
                            "max_retries": self.settings.max_retries,
                            "prompt": item.prompt,
                            "error": last_error,
                        }
                    )
                    self._sleep_with_cancel(min(2 ** attempts, 5))
                    continue
                return {
                    "run_id": run_id,
                    "timestamp": utc_now_iso(),
                    "index": index,
                    "status": "failure",
                    "filename": output_path.name,
                    "prompt": item.prompt,
                    "final_prompt": final_prompt,
                    "revised_prompt": "",
                    "timestamp_unix": int(time.time()),
                    "category": item.category,
                    "output_path": str(output_path.resolve()),
                    "error": last_error,
                    "attempts": attempts,
                    "source": item.source,
                    "row_number": item.row_number,
                    "settings": {
                        "model": plan["model"],
                        "size": plan["size"],
                        "quality": plan["quality"],
                        "background": plan["background"],
                        "output_format": plan["output_format"],
                    },
                }

        return {
            "run_id": run_id,
            "timestamp": utc_now_iso(),
            "index": index,
            "status": "failure",
            "filename": output_path.name,
            "prompt": item.prompt,
            "final_prompt": final_prompt,
            "revised_prompt": "",
            "timestamp_unix": int(time.time()),
            "category": item.category,
            "output_path": str(output_path.resolve()),
            "error": last_error or "Unknown generation error.",
            "attempts": attempts,
            "source": item.source,
            "row_number": item.row_number,
            "settings": {
                "model": plan["model"],
                "size": plan["size"],
                "quality": plan["quality"],
                "background": plan["background"],
                "output_format": plan["output_format"],
            },
        }

    def _generate_image(self, plan: dict[str, object]) -> tuple[bytes, str]:
        request_kwargs = {
            "model": plan["model"],
            "prompt": plan["final_prompt"],
            "size": plan["size"],
            "quality": plan["quality"],
            "background": plan["background"],
            "output_format": plan["output_format"],
        }
        output_format = str(plan["output_format"])
        if output_format in {"jpeg", "webp"}:
            request_kwargs["output_compression"] = self.settings.output_compression

        result = self.client.images.generate(**request_kwargs)
        data = getattr(result, "data", None)
        if not data:
            payload = result.model_dump() if hasattr(result, "model_dump") else result.json()
            data = payload.get("data", [])
        if not data:
            raise RuntimeError("The API response did not include image data.")

        first_item = data[0]
        if hasattr(first_item, "b64_json"):
            image_base64 = first_item.b64_json
            revised_prompt = getattr(first_item, "revised_prompt", "") or ""
        else:
            image_base64 = first_item.get("b64_json")
            revised_prompt = first_item.get("revised_prompt", "")

        if not image_base64:
            raise RuntimeError("The API response did not include base64 image content.")
        return base64.b64decode(image_base64), revised_prompt

    def _sleep_with_cancel(self, seconds: float) -> None:
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            self._check_cancel()
            time.sleep(0.1)

    def _check_cancel(self) -> None:
        if self.cancel_event.is_set():
            raise CancellationRequested()


def build_generation_plan(
    item: PromptItem,
    index: int,
    settings: RunSettings,
    output_folder: Path,
    used_paths: set[str] | None = None,
) -> dict[str, object]:
    final_prompt = apply_prompt_wrappers(item.prompt, settings.prompt_prefix, settings.prompt_suffix)
    background = resolve_background(item, settings, final_prompt)
    size = normalize_size(item.size or settings.size or "1024x1024")
    quality = normalize_quality(item.quality or settings.quality or "medium")
    output_format = normalize_output_format(settings.output_format)

    if background == "transparent" and output_format == "jpeg":
        raise ValueError("Transparent background is only supported with PNG or WebP output.")

    category_dir = build_category_directory(output_folder, item.category)
    filename_base = build_base_filename(item, index, settings.filename_prefix)
    output_path = make_unique_output_path(category_dir, filename_base, output_format, used_paths or set())

    return {
        "prompt": item.prompt,
        "final_prompt": final_prompt,
        "filename": output_path.name,
        "output_path": output_path,
        "category": item.category,
        "background": background,
        "size": size,
        "quality": quality,
        "model": settings.model,
        "output_format": output_format,
    }


def build_planning_failure_entry(
    run_id: str,
    item: PromptItem,
    index: int,
    settings: RunSettings,
    output_folder: Path,
    used_paths: set[str],
    error: str,
) -> dict[str, object]:
    final_prompt = apply_prompt_wrappers(item.prompt, settings.prompt_prefix, settings.prompt_suffix)
    output_format = normalize_output_format(settings.output_format)
    category_dir = build_category_directory(output_folder, item.category)
    filename_base = build_base_filename(item, index, settings.filename_prefix)
    output_path = make_unique_output_path(category_dir, filename_base, output_format, used_paths)
    return {
        "run_id": run_id,
        "timestamp": utc_now_iso(),
        "index": index,
        "status": "failure",
        "filename": output_path.name,
        "prompt": item.prompt,
        "final_prompt": final_prompt,
        "revised_prompt": "",
        "timestamp_unix": int(time.time()),
        "category": item.category,
        "output_path": str(output_path.resolve()),
        "error": error,
        "attempts": 0,
        "source": item.source,
        "row_number": item.row_number,
        "settings": {
            "model": settings.model,
            "size": normalize_size(item.size or settings.size or "1024x1024"),
            "quality": normalize_quality(item.quality or settings.quality or "medium"),
            "background": resolve_background(item, settings, final_prompt),
            "output_format": output_format,
        },
    }


def build_preview_rows(items: list[PromptItem], settings: RunSettings) -> list[dict[str, str]]:
    placeholder_root = Path(settings.output_folder or ".")
    used_paths: set[str] = set()
    rows: list[dict[str, str]] = []
    for index, item in enumerate(items, start=1):
        plan = build_generation_plan(item, index, settings, placeholder_root, used_paths)
        used_paths.add(str(plan["output_path"]))
        rows.append(
            {
                "row": str(index),
                "prompt": item.prompt,
                "category": item.category or "-",
                "filename": str(plan["filename"]),
                "size": str(plan["size"]),
                "quality": str(plan["quality"]),
                "background": str(plan["background"]),
            }
        )
    return rows


def apply_prompt_wrappers(prompt: str, prefix: str, suffix: str) -> str:
    parts = [prefix.strip(), prompt.strip(), suffix.strip()]
    return " ".join(part for part in parts if part).strip()


def resolve_background(item: PromptItem, settings: RunSettings, final_prompt: str) -> str:
    if item.background in VALID_BACKGROUNDS:
        return item.background
    if settings.transparent_background:
        return "transparent"
    prompt_text = final_prompt.lower()
    transparent_hints = ("transparent background", "alpha background", "background removed", "clear background")
    if any(hint in prompt_text for hint in transparent_hints):
        return "transparent"
    return "opaque"


def normalize_size(value: str) -> str:
    normalized = value.strip().lower()
    return normalized if normalized in VALID_SIZES else "1024x1024"


def normalize_quality(value: str) -> str:
    normalized = value.strip().lower()
    return normalized if normalized in VALID_QUALITIES else "medium"


def normalize_output_format(value: str) -> str:
    normalized = value.strip().lower()
    return normalized if normalized in VALID_FORMATS else "png"


def build_category_directory(root: Path, category: str) -> Path:
    if not category.strip():
        return root
    parts = [sanitize_path_component(part) for part in re.split(r"[\\/]+", category) if part.strip()]
    safe_parts = [part for part in parts if part]
    if not safe_parts:
        return root
    return root.joinpath(*safe_parts)


def build_base_filename(item: PromptItem, index: int, global_prefix: str) -> str:
    if item.asset_id.strip():
        return sanitize_path_component(item.asset_id)
    if item.filename_prefix.strip():
        return sanitize_path_component(item.filename_prefix)
    if global_prefix.strip():
        return f"{sanitize_path_component(global_prefix)}-{index:03d}"
    slug = slugify(item.prompt)
    return slug or f"image-{index:03d}"


def make_unique_output_path(directory: Path, base_name: str, output_format: str, used_paths: set[str]) -> Path:
    extension = f".{output_format}"
    lowered_used_paths = {path.lower() for path in used_paths}
    candidate = directory / f"{base_name}{extension}"
    counter = 2
    while str(candidate).lower() in lowered_used_paths or candidate.exists():
        candidate = directory / f"{base_name}-{counter}{extension}"
        counter += 1
    return candidate


def sanitize_path_component(value: str) -> str:
    sanitized = re.sub(r"[^A-Za-z0-9._-]+", "_", value.strip())
    sanitized = re.sub(r"_+", "_", sanitized).strip("._-")
    return sanitized[:80] or "item"


def slugify(prompt: str) -> str:
    lowered = prompt.lower()
    lowered = re.sub(r"[^a-z0-9]+", "_", lowered)
    lowered = re.sub(r"_+", "_", lowered).strip("_")
    return lowered[:60]


def format_error(exc: Exception) -> str:
    message = str(exc).strip() or exc.__class__.__name__
    normalized = message.replace("\n", " ")
    lowered = normalized.lower()
    if "billing_hard_limit_reached" in lowered or "billing hard limit has been reached" in lowered:
        return (
            "OpenAI billing hard limit reached. Your API account cannot generate more images until you "
            "add credits or raise the allowed spend in the OpenAI billing dashboard."
        )
    if "insufficient_quota" in lowered or "exceeded your current quota" in lowered:
        return (
            "OpenAI API quota exceeded. Check your billing, credits, and usage limits in the OpenAI dashboard, "
            "then retry."
        )
    return normalized


def is_account_blocking_error_message(message: str) -> bool:
    lowered = message.lower()
    patterns = (
        "billing hard limit",
        "billing_hard_limit_reached",
        "insufficient_quota",
        "exceeded your current quota",
        "plan and billing details",
    )
    return any(pattern in lowered for pattern in patterns)


def is_transient_error(exc: Exception) -> bool:
    transient_types = tuple(t for t in (APIConnectionError, APITimeoutError, RateLimitError, InternalServerError) if isinstance(t, type))
    if transient_types and isinstance(exc, transient_types):
        return True
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int) and (status_code in {408, 409, 429} or status_code >= 500):
        return True
    return False


def utc_now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat()
