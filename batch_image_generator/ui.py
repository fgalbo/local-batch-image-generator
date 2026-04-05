from __future__ import annotations

import os
import queue
import sys
import threading
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import customtkinter as ctk

from .generator import ImageBatchGenerator, build_preview_rows, is_account_blocking_error_message
from .models import PromptItem, RunSettings
from .parsing import parse_prompt_file, parse_text_prompts


ctk.set_appearance_mode("System")
ctk.set_default_color_theme("blue")

APP_ROOT = Path(sys.executable).resolve().parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
PROMPT_TEMPLATE_PATH = APP_ROOT / "prompts_to_generate.txt"


class BatchImageGeneratorApp(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        self.title("Local Batch Image Generator")
        self.geometry("1380x860")
        self.minsize(1200, 760)

        self.loaded_items: list[PromptItem] = []
        self.failed_items: list[PromptItem] = []
        self.event_queue: queue.Queue[dict[str, object]] = queue.Queue()
        self.cancel_event = threading.Event()
        self.worker_thread: threading.Thread | None = None
        self.is_generating = False
        self.current_prompt_file: Path | None = None
        self.shown_actionable_errors: set[str] = set()

        self.model_var = tk.StringVar(value="gpt-image-1.5")
        self.size_var = tk.StringVar(value="1024x1024")
        self.quality_var = tk.StringVar(value="medium")
        self.output_format_var = tk.StringVar(value="png")
        self.transparent_var = tk.BooleanVar(value=False)
        self.filename_prefix_var = tk.StringVar(value="")
        self.prompt_prefix_var = tk.StringVar(value="")
        self.prompt_suffix_var = tk.StringVar(value="")
        self.output_folder_var = tk.StringVar(value="")

        self.total_var = tk.StringVar(value="0")
        self.completed_var = tk.StringVar(value="0")
        self.failed_var = tk.StringVar(value="0")
        self.current_item_var = tk.StringVar(value="-")
        self.source_var = tk.StringVar(value="No prompts loaded")

        self._build_ui()
        self._bind_preview_refresh()
        self._ensure_prompt_template()
        self._load_prompt_template_if_available()
        self.after(100, self._process_event_queue)
        self._update_action_buttons()

    def _build_ui(self) -> None:
        self.grid_columnconfigure(0, weight=3)
        self.grid_columnconfigure(1, weight=2)
        self.grid_rowconfigure(0, weight=3)
        self.grid_rowconfigure(1, weight=2)

        left_frame = ctk.CTkFrame(self)
        left_frame.grid(row=0, column=0, rowspan=2, sticky="nsew", padx=(14, 7), pady=14)
        left_frame.grid_rowconfigure(1, weight=1)
        left_frame.grid_rowconfigure(2, weight=2)
        left_frame.grid_columnconfigure(0, weight=1)

        right_frame = ctk.CTkFrame(self)
        right_frame.grid(row=0, column=1, sticky="nsew", padx=(7, 14), pady=(14, 7))
        right_frame.grid_columnconfigure(0, weight=1)

        log_frame = ctk.CTkFrame(self)
        log_frame.grid(row=1, column=1, sticky="nsew", padx=(7, 14), pady=(7, 14))
        log_frame.grid_rowconfigure(1, weight=1)
        log_frame.grid_columnconfigure(0, weight=1)

        self._build_prompt_section(left_frame)
        self._build_preview_section(left_frame)
        self._build_quick_actions_section(right_frame)
        self._build_settings_section(right_frame)
        self._build_output_section(right_frame)
        self._build_progress_section(right_frame)
        self._build_actions_section(right_frame)
        self._build_log_section(log_frame)

    def _build_prompt_section(self, parent: ctk.CTkFrame) -> None:
        frame = ctk.CTkFrame(parent)
        frame.grid(row=0, column=0, sticky="nsew", padx=12, pady=(12, 8))
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="Prompt Input", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=12, pady=(10, 6)
        )

        self.prompt_textbox = ctk.CTkTextbox(frame, height=180)
        self.prompt_textbox.grid(row=1, column=0, columnspan=3, sticky="nsew", padx=12, pady=6)

        button_row = ctk.CTkFrame(frame, fg_color="transparent")
        button_row.grid(row=2, column=0, columnspan=3, sticky="ew", padx=12, pady=(6, 12))
        button_row.grid_columnconfigure(5, weight=1)

        ctk.CTkButton(button_row, text="Load From Text", command=self.load_from_text).grid(row=0, column=0, padx=(0, 8), pady=4)
        ctk.CTkButton(button_row, text="Upload File", command=self.load_from_file).grid(row=0, column=1, padx=8, pady=4)
        ctk.CTkButton(button_row, text="Open Default Prompt File", command=self.open_prompt_template).grid(row=0, column=2, padx=8, pady=4)
        ctk.CTkButton(button_row, text="Reload Current File", command=self.reload_current_prompt_file).grid(row=0, column=3, padx=8, pady=4)
        ctk.CTkLabel(button_row, textvariable=self.source_var).grid(row=0, column=5, sticky="e", padx=(8, 0))

    def _build_preview_section(self, parent: ctk.CTkFrame) -> None:
        frame = ctk.CTkFrame(parent)
        frame.grid(row=2, column=0, sticky="nsew", padx=12, pady=(8, 12))
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="Parsed Prompt Preview", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=12, pady=(10, 6)
        )

        tree_container = ctk.CTkFrame(frame)
        tree_container.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        tree_container.grid_rowconfigure(0, weight=1)
        tree_container.grid_columnconfigure(0, weight=1)

        columns = ("row", "prompt", "category", "filename", "size", "quality", "background")
        self.preview_tree = ttk.Treeview(tree_container, columns=columns, show="headings", height=14)
        for column, width in (
            ("row", 60),
            ("prompt", 420),
            ("category", 120),
            ("filename", 220),
            ("size", 110),
            ("quality", 90),
            ("background", 110),
        ):
            self.preview_tree.heading(column, text=column.replace("_", " ").title())
            self.preview_tree.column(column, width=width, stretch=column == "prompt")

        scrollbar = ttk.Scrollbar(tree_container, orient="vertical", command=self.preview_tree.yview)
        self.preview_tree.configure(yscrollcommand=scrollbar.set)
        self.preview_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar.grid(row=0, column=1, sticky="ns")

    def _build_quick_actions_section(self, parent: ctk.CTkFrame) -> None:
        frame = ctk.CTkFrame(parent)
        frame.grid(row=0, column=0, sticky="ew", padx=12, pady=(12, 8))
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="Quick Actions", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 10)
        )

        self.quick_generate_button = ctk.CTkButton(frame, text="Run / Generate", command=self.start_generation, height=40)
        self.quick_generate_button.grid(row=1, column=0, sticky="ew", padx=(12, 6), pady=(0, 12))
        self.quick_stop_button = ctk.CTkButton(frame, text="Stop", command=self.stop_generation, height=40)
        self.quick_stop_button.grid(row=1, column=1, sticky="ew", padx=(6, 12), pady=(0, 12))

    def _build_settings_section(self, parent: ctk.CTkFrame) -> None:
        frame = ctk.CTkFrame(parent)
        frame.grid(row=1, column=0, sticky="ew", padx=12, pady=8)
        frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="Settings", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 10)
        )

        self._add_option_row(frame, 1, "Model", self.model_var, ["gpt-image-1.5", "gpt-image-1", "gpt-image-1-mini"])
        self._add_option_row(frame, 2, "Size", self.size_var, ["1024x1024", "1536x1024", "1024x1536"])
        self._add_option_row(frame, 3, "Quality", self.quality_var, ["low", "medium", "high"])
        self._add_option_row(frame, 4, "Format", self.output_format_var, ["png", "webp", "jpeg"])

        ctk.CTkLabel(frame, text="Transparent").grid(row=5, column=0, sticky="w", padx=12, pady=8)
        ctk.CTkCheckBox(
            frame,
            text="Use transparent background when possible",
            variable=self.transparent_var,
            onvalue=True,
            offvalue=False,
        ).grid(row=5, column=1, sticky="w", padx=12, pady=8)

        self._add_entry_row(frame, 6, "Filename Prefix", self.filename_prefix_var, "enemy")
        self._add_entry_row(frame, 7, "Prompt Prefix", self.prompt_prefix_var, "pixel art game asset, isolated")
        self._add_entry_row(frame, 8, "Prompt Suffix", self.prompt_suffix_var, "clean silhouette, consistent style")

    def _build_output_section(self, parent: ctk.CTkFrame) -> None:
        frame = ctk.CTkFrame(parent)
        frame.grid(row=2, column=0, sticky="ew", padx=12, pady=8)
        frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="Output Folder", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=0, columnspan=3, sticky="w", padx=12, pady=(10, 10)
        )
        ctk.CTkLabel(frame, text="Folder").grid(row=1, column=0, sticky="w", padx=12, pady=(0, 10))
        ctk.CTkEntry(frame, textvariable=self.output_folder_var).grid(row=1, column=1, sticky="ew", padx=12, pady=(0, 10))
        ctk.CTkButton(frame, text="Browse", width=90, command=self.choose_output_folder).grid(row=1, column=2, padx=(0, 12), pady=(0, 10))
        ctk.CTkButton(frame, text="Open Folder", width=90, command=self.open_output_folder).grid(row=2, column=2, padx=(0, 12), pady=(0, 12))

    def _build_progress_section(self, parent: ctk.CTkFrame) -> None:
        frame = ctk.CTkFrame(parent)
        frame.grid(row=3, column=0, sticky="ew", padx=12, pady=8)
        frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="Progress", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 10)
        )
        for row_index, (label, variable) in enumerate(
            (
                ("Total", self.total_var),
                ("Completed", self.completed_var),
                ("Failed", self.failed_var),
                ("Current", self.current_item_var),
            ),
            start=1,
        ):
            ctk.CTkLabel(frame, text=label).grid(row=row_index, column=0, sticky="w", padx=12, pady=6)
            ctk.CTkLabel(frame, textvariable=variable, anchor="w").grid(row=row_index, column=1, sticky="ew", padx=12, pady=6)

        self.progress_bar = ctk.CTkProgressBar(frame)
        self.progress_bar.grid(row=5, column=0, columnspan=2, sticky="ew", padx=12, pady=(8, 12))
        self.progress_bar.set(0)

    def _build_actions_section(self, parent: ctk.CTkFrame) -> None:
        frame = ctk.CTkFrame(parent)
        frame.grid(row=4, column=0, sticky="ew", padx=12, pady=(8, 12))
        frame.grid_columnconfigure(0, weight=1)
        frame.grid_columnconfigure(1, weight=1)

        ctk.CTkLabel(frame, text="Actions", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=0, columnspan=2, sticky="w", padx=12, pady=(10, 10)
        )

        self.generate_button = ctk.CTkButton(frame, text="Run / Generate", command=self.start_generation)
        self.generate_button.grid(row=1, column=0, sticky="ew", padx=(12, 6), pady=(0, 8))
        self.retry_button = ctk.CTkButton(frame, text="Retry Failed", command=self.retry_failed)
        self.retry_button.grid(row=1, column=1, sticky="ew", padx=(6, 12), pady=(0, 8))
        self.stop_button = ctk.CTkButton(frame, text="Stop", command=self.stop_generation)
        self.stop_button.grid(row=2, column=0, sticky="ew", padx=(12, 6), pady=(0, 12))
        self.clear_button = ctk.CTkButton(frame, text="Clear", command=self.clear_ui)
        self.clear_button.grid(row=2, column=1, sticky="ew", padx=(6, 12), pady=(0, 12))

    def _build_log_section(self, parent: ctk.CTkFrame) -> None:
        ctk.CTkLabel(parent, text="Log / History", font=ctk.CTkFont(size=18, weight="bold")).grid(
            row=0, column=0, sticky="w", padx=12, pady=(10, 6)
        )
        self.log_textbox = ctk.CTkTextbox(parent)
        self.log_textbox.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self.log_textbox.configure(state="disabled")

    def _add_option_row(self, parent: ctk.CTkFrame, row: int, label: str, variable: tk.StringVar, values: list[str]) -> None:
        ctk.CTkLabel(parent, text=label).grid(row=row, column=0, sticky="w", padx=12, pady=8)
        ctk.CTkOptionMenu(parent, variable=variable, values=values).grid(row=row, column=1, sticky="ew", padx=12, pady=8)

    def _add_entry_row(self, parent: ctk.CTkFrame, row: int, label: str, variable: tk.StringVar, placeholder: str) -> None:
        ctk.CTkLabel(parent, text=label).grid(row=row, column=0, sticky="w", padx=12, pady=8)
        entry = ctk.CTkEntry(parent, textvariable=variable, placeholder_text=placeholder)
        entry.grid(row=row, column=1, sticky="ew", padx=12, pady=8)

    def _bind_preview_refresh(self) -> None:
        for variable in (
            self.model_var,
            self.size_var,
            self.quality_var,
            self.output_format_var,
            self.filename_prefix_var,
            self.prompt_prefix_var,
            self.prompt_suffix_var,
            self.output_folder_var,
        ):
            variable.trace_add("write", lambda *_: self.refresh_preview())
        self.transparent_var.trace_add("write", lambda *_: self.refresh_preview())

    def load_from_text(self) -> None:
        text = self.prompt_textbox.get("1.0", "end").strip()
        try:
            self.loaded_items = parse_text_prompts(text)
        except ValueError as exc:
            messagebox.showerror("No prompts found", str(exc))
            return
        self.current_prompt_file = None
        self.source_var.set(f"Loaded {len(self.loaded_items)} prompt(s) from text box")
        self.failed_items = []
        self._reset_progress_counts()
        self.refresh_preview()
        self.log(f"Loaded {len(self.loaded_items)} prompt(s) from pasted text.")
        self._update_action_buttons()

    def load_from_file(self) -> None:
        path = filedialog.askopenfilename(
            title="Choose a prompt file",
            filetypes=[
                ("Prompt files", "*.txt *.csv *.json"),
                ("Text files", "*.txt"),
                ("CSV files", "*.csv"),
                ("JSON files", "*.json"),
            ],
        )
        if not path:
            return
        self._load_from_file_path(Path(path), log_action=True)

    def choose_output_folder(self) -> None:
        folder = filedialog.askdirectory(title="Choose output folder")
        if not folder:
            return
        self.output_folder_var.set(folder)
        self.log(f"Output folder set to: {folder}")

    def open_prompt_template(self) -> None:
        self._ensure_prompt_template()
        os.startfile(PROMPT_TEMPLATE_PATH)  # type: ignore[attr-defined]
        self.log(f"Opened prompt file: {PROMPT_TEMPLATE_PATH}")

    def reload_current_prompt_file(self) -> None:
        target = self.current_prompt_file or PROMPT_TEMPLATE_PATH
        self._ensure_prompt_template()
        self._load_from_file_path(target, log_action=True, reloading=True)

    def open_output_folder(self) -> None:
        folder = self.output_folder_var.get().strip()
        if not folder:
            messagebox.showinfo("No folder selected", "Choose an output folder first.")
            return
        path = Path(folder)
        path.mkdir(parents=True, exist_ok=True)
        os.startfile(path)  # type: ignore[attr-defined]

    def collect_settings(self) -> RunSettings:
        return RunSettings(
            model=self.model_var.get().strip(),
            size=self.size_var.get().strip(),
            quality=self.quality_var.get().strip(),
            output_format=self.output_format_var.get().strip(),
            transparent_background=self.transparent_var.get(),
            filename_prefix=self.filename_prefix_var.get().strip(),
            prompt_prefix=self.prompt_prefix_var.get().strip(),
            prompt_suffix=self.prompt_suffix_var.get().strip(),
            output_folder=self.output_folder_var.get().strip(),
        )

    def refresh_preview(self) -> None:
        for row_id in self.preview_tree.get_children():
            self.preview_tree.delete(row_id)
        if not self.loaded_items:
            return
        try:
            rows = build_preview_rows(self.loaded_items, self.collect_settings())
        except Exception as exc:  # noqa: BLE001 - keep UI responsive even with invalid settings
            self.log(f"Preview warning: {exc}")
            return
        for row in rows:
            self.preview_tree.insert(
                "",
                "end",
                values=(
                    row["row"],
                    row["prompt"],
                    row["category"],
                    row["filename"],
                    row["size"],
                    row["quality"],
                    row["background"],
                ),
            )
        self.total_var.set(str(len(self.loaded_items)))

    def start_generation(self) -> None:
        if self.is_generating:
            return
        if not self.loaded_items:
            messagebox.showerror("No prompts loaded", "Load prompts from text or a file before generating.")
            return
        if not os.environ.get("OPENAI_API_KEY"):
            messagebox.showerror(
                "Missing OPENAI_API_KEY",
                "Set OPENAI_API_KEY in your environment before running the app.",
            )
            return

        settings = self.collect_settings()
        if not settings.output_folder:
            messagebox.showerror("Missing output folder", "Choose an output folder before generating.")
            return
        if settings.output_format == "jpeg" and settings.transparent_background:
            messagebox.showerror(
                "Invalid format/background combination",
                "Transparent background is only supported with PNG or WebP output.",
            )
            return

        self.cancel_event = threading.Event()
        self.failed_items = []
        self.is_generating = True
        self._reset_progress_counts()
        self.total_var.set(str(len(self.loaded_items)))
        self.progress_bar.set(0)
        self.current_item_var.set("-")
        self.log(f"Starting batch for {len(self.loaded_items)} prompt(s).")
        self._update_action_buttons()

        generator = ImageBatchGenerator(settings=settings, emit=self.event_queue.put, cancel_event=self.cancel_event)
        self.worker_thread = threading.Thread(target=generator.run, args=(list(self.loaded_items),), daemon=True)
        self.worker_thread.start()

    def retry_failed(self) -> None:
        if self.is_generating:
            return
        if not self.failed_items:
            messagebox.showinfo("Nothing to retry", "There are no failed prompts from the last batch.")
            return
        self.loaded_items = list(self.failed_items)
        self.source_var.set(f"Retrying {len(self.loaded_items)} failed prompt(s)")
        self.refresh_preview()
        self.log(f"Retrying {len(self.loaded_items)} failed prompt(s).")
        self.start_generation()

    def stop_generation(self) -> None:
        if not self.is_generating:
            return
        self.cancel_event.set()
        self.log("Stop requested. The current request may finish before the batch stops.")

    def clear_ui(self) -> None:
        if self.is_generating:
            messagebox.showinfo("Batch running", "Stop the current batch before clearing the UI.")
            return
        self.loaded_items = []
        self.failed_items = []
        self.prompt_textbox.delete("1.0", "end")
        self.source_var.set("No prompts loaded")
        self._reset_progress_counts()
        self.progress_bar.set(0)
        self.current_item_var.set("-")
        for row_id in self.preview_tree.get_children():
            self.preview_tree.delete(row_id)
        self._set_log_text("")
        self._update_action_buttons()

    def _process_event_queue(self) -> None:
        try:
            while True:
                event = self.event_queue.get_nowait()
                self._handle_event(event)
        except queue.Empty:
            pass
        self.after(100, self._process_event_queue)

    def _handle_event(self, event: dict[str, object]) -> None:
        event_type = event.get("type")
        if event_type == "run_started":
            total = int(event.get("total", 0))
            self.total_var.set(str(total))
            self.completed_var.set("0")
            self.failed_var.set("0")
            self.progress_bar.set(0)
        elif event_type == "item_started":
            prompt = str(event.get("prompt", ""))
            filename = str(event.get("filename", ""))
            self.current_item_var.set(filename or prompt[:80])
            self.log(f"Generating: {prompt}")
        elif event_type == "retrying_item":
            prompt = str(event.get("prompt", ""))
            attempt = int(event.get("attempt", 0))
            self.log(f"Retrying prompt (attempt {attempt + 1}): {prompt}")
        elif event_type == "item_completed":
            entry = event.get("entry", {})
            if not isinstance(entry, dict):
                return
            completed = int(self.completed_var.get()) + 1
            failed = int(self.failed_var.get())
            if entry.get("status") == "failure":
                failed += 1
                item = event.get("item")
                if isinstance(item, PromptItem):
                    self.failed_items.append(item)
            self.completed_var.set(str(completed))
            self.failed_var.set(str(failed))
            total = max(int(self.total_var.get()), 1)
            self.progress_bar.set(completed / total)
            status = str(entry.get("status", "")).upper()
            prompt = str(entry.get("prompt", ""))
            filename = str(entry.get("filename", ""))
            error = str(entry.get("error", ""))
            if status == "SUCCESS":
                self.log(f"Saved {filename} for prompt: {prompt}")
            else:
                self.log(f"Failed {filename} for prompt: {prompt} | {error}")
                self._maybe_show_actionable_error(error)
        elif event_type == "run_finished":
            cancelled = bool(event.get("cancelled", False))
            successes = int(event.get("successes", 0))
            failures = int(event.get("failures", 0))
            self.is_generating = False
            self.worker_thread = None
            self.current_item_var.set("Stopped" if cancelled else "Done")
            if cancelled:
                self.log(f"Batch stopped. Successes: {successes}. Failures: {failures}.")
            else:
                self.log(f"Batch finished. Successes: {successes}. Failures: {failures}.")
            self._update_action_buttons()

    def _reset_progress_counts(self) -> None:
        self.total_var.set(str(len(self.loaded_items)))
        self.completed_var.set("0")
        self.failed_var.set("0")
        self.current_item_var.set("-")

    def _update_action_buttons(self) -> None:
        if self.is_generating:
            self.generate_button.configure(state="disabled")
            self.quick_generate_button.configure(state="disabled")
            self.retry_button.configure(state="disabled")
            self.stop_button.configure(state="normal")
            self.quick_stop_button.configure(state="normal")
            self.clear_button.configure(state="disabled")
        else:
            state = "normal" if self.loaded_items else "disabled"
            self.generate_button.configure(state=state)
            self.quick_generate_button.configure(state=state)
            self.retry_button.configure(state="normal" if self.failed_items else "disabled")
            self.stop_button.configure(state="disabled")
            self.quick_stop_button.configure(state="disabled")
            self.clear_button.configure(state="normal")

    def log(self, message: str) -> None:
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.log_textbox.configure(state="normal")
        self.log_textbox.insert("end", f"[{timestamp}] {message}\n")
        self.log_textbox.see("end")
        self.log_textbox.configure(state="disabled")

    def _set_log_text(self, value: str) -> None:
        self.log_textbox.configure(state="normal")
        self.log_textbox.delete("1.0", "end")
        self.log_textbox.insert("1.0", value)
        self.log_textbox.configure(state="disabled")

    def _maybe_show_actionable_error(self, error: str) -> None:
        if not error or error in self.shown_actionable_errors:
            return
        if not is_account_blocking_error_message(error):
            return
        self.shown_actionable_errors.add(error)
        if self.is_generating:
            self.cancel_event.set()
        messagebox.showerror(
            "OpenAI Billing / Quota Error",
            error
            + "\n\nThis is coming from your OpenAI account billing or quota settings, not from the GUI. "
            + "The current batch will stop now. After you fix billing, use Retry Failed.",
        )

    def _ensure_prompt_template(self) -> None:
        if PROMPT_TEMPLATE_PATH.exists():
            return
        PROMPT_TEMPLATE_PATH.write_text(
            "\n".join(
                [
                    "# Put one prompt per line.",
                    "# Save this file, then click Reload Current File in the app.",
                    "# If you want your structured JSON list, use Upload File and choose immune_roguelike_asset_prompts.json.",
                ]
            )
            + "\n",
            encoding="utf-8",
        )

    def _load_prompt_template_if_available(self) -> None:
        self.current_prompt_file = PROMPT_TEMPLATE_PATH
        self._load_from_file_path(PROMPT_TEMPLATE_PATH, log_action=False)

    def _load_from_file_path(self, path: Path, log_action: bool, reloading: bool = False) -> None:
        try:
            loaded_items = parse_prompt_file(path)
        except ValueError as exc:
            self.loaded_items = []
            self.current_prompt_file = path
            self.source_var.set(f"{path.name} is empty or invalid")
            if path.suffix.lower() == ".txt" and path.exists():
                self.prompt_textbox.delete("1.0", "end")
                self.prompt_textbox.insert("1.0", path.read_text(encoding="utf-8"))
            self.refresh_preview()
            self._update_action_buttons()
            if log_action:
                self.log(f"Could not load prompt file {path}: {exc}")
            return

        self.loaded_items = loaded_items
        self.current_prompt_file = path
        if path.suffix.lower() == ".txt":
            self.prompt_textbox.delete("1.0", "end")
            self.prompt_textbox.insert("1.0", path.read_text(encoding="utf-8"))
        self.failed_items = []
        self.source_var.set(f"Loaded {len(self.loaded_items)} prompt(s) from {path.name}")
        self._reset_progress_counts()
        self.refresh_preview()
        self._update_action_buttons()
        if log_action:
            action = "Reloaded" if reloading else "Loaded"
            self.log(f"{action} {len(self.loaded_items)} prompt(s) from file: {path}")


def main() -> None:
    app = BatchImageGeneratorApp()
    app.mainloop()
