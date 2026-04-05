# Local Batch Image Generator

A small Windows desktop app for batch-running prompt lists through the OpenAI Images API.

This is for the case where you already have prompts and just want a cleaner local workflow than copying them one at a time through a browser.

It stays intentionally simple:

- local desktop app
- your own `OPENAI_API_KEY`
- output written straight to disk
- manifests and logs kept with the images
- no accounts
- no telemetry
- no hosted dashboard

Site links:

- Article: [filippogalbo.com/recombinase/signal/local-batch-image-generator-game-assets](https://www.filippogalbo.com/recombinase/signal/local-batch-image-generator-game-assets)
- Tool page: [filippogalbo.com/tools/local-batch-image-generator](https://www.filippogalbo.com/tools/local-batch-image-generator)

## What it does

The app lets you:

- paste prompts directly
- load prompt lists from `.txt`, `.csv`, or `.json`
- preview parsed prompts before generation
- choose an output folder
- run a batch locally
- retry failed items
- keep `manifest.json` and `generation_log.csv` next to the outputs

The goal is not to wrap image generation in a bigger product. It is just a practical desktop utility for organized batch output.

## Fastest Windows path

If you want the packaged version, grab the Windows ZIP from:

- the GitHub Release on this repo
- or the site download page: [Download for Windows](https://www.filippogalbo.com/downloads/local-batch-image-generator-windows.zip)

Inside the package:

- `FIRST_RUN_SETUP.bat` handles the first setup
- `LAUNCH_APP.bat` starts the app after that
- `SET_API_KEY.bat` updates the API key later if needed
- `EDIT_PROMPTS.bat` opens the default prompt file

## Manual setup

### Requirements

- Windows
- Python 3.10+
- an `OPENAI_API_KEY`

### 1. Create and activate a virtual environment

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
```

### 2. Install dependencies

```powershell
pip install -r requirements.txt
```

### 3. Set `OPENAI_API_KEY`

Current PowerShell session:

```powershell
$env:OPENAI_API_KEY="your_api_key_here"
```

Persist it in Windows user environment variables:

```powershell
[System.Environment]::SetEnvironmentVariable("OPENAI_API_KEY", "your_api_key_here", "User")
```

### 4. Run the app

```powershell
python app.py
```

## Prompt input formats

### TXT

One prompt per line.

### CSV

Supports structured columns such as:

- `prompt`
- `asset_id`
- `category`
- `filename_prefix`
- `background`
- `size`
- `quality`

### JSON

Use an array of objects with `prompt` plus optional metadata fields.

## Output behavior

The selected output folder receives:

- generated images
- `manifest.json`
- `generation_log.csv`

If `category` is present, files are grouped into category folders. If not, they are written directly to the chosen output folder.

Filename behavior:

- `asset_id` wins first if present
- then per-row `filename_prefix`
- then global filename prefix
- otherwise a slug derived from the prompt
- collisions are handled with numeric suffixes

## API key and billing truth

This repo does not include credits and it does not proxy requests through a shared service.

Image generation still uses OpenAI billing on the API key you provide. The point of this tool is just to make the local workflow around that cleaner.

## Repository layout

- `app.py` starts the desktop app
- `batch_image_generator/` contains parsing, generation, models, and UI code
- `build_shareable_release.ps1` packages the Windows share build
- `sample.txt`, `sample.csv`, and `sample.json` show expected input shapes

## License

MIT
