---
name: local-pdf-text-extractor
description: Reliably convert local PDF files into page-numbered, quality-scored structured text assets with processing reports using local-only Python extraction, Native PDF text, OCR fallback, and caching. Use when the user needs Codex to read local PDFs, extract text from PDFs, inspect scanned PDFs, or produce JSON text assets from local PDF documents without summarizing, translating, or rewriting the content.
---

# Local PDF Text Extractor

Use this skill when a task requires reading local PDF files into structured text. The skill's only responsibility is PDF-to-text extraction. Do not summarize, translate, rewrite, synthesize, or perform literature review logic inside this skill.

## What It Produces

The bundled Python script converts a local PDF into a JSON-serializable dictionary with:

- `metadata_report`: source file, file hash, page counts, method counts, review pages, cache status, elapsed time, and environment status.
- `pages`: one object per page with `page_num`, `method`, `text`, `quality_score`, `confidence_flag`, and `quality_warnings`.

## Preferred Workflow

If this skill has an installed `.venv`, prefer its Python executable:

```powershell
.venv\Scripts\python.exe scripts\pdf_text_extractor.py --self-check
```

1. Run environment self-check before first use:

```bash
python scripts/pdf_text_extractor.py --self-check
```

2. Extract a PDF to JSON:

```bash
python scripts/pdf_text_extractor.py "input.pdf" --output "result.json"
```

3. Use default mixed Chinese/English OCR:

```bash
python scripts/pdf_text_extractor.py "input.pdf" --ocr-backend tesseract --ocr-lang eng+chi_sim
```

4. Disable cache only when validating extraction changes:

```bash
python scripts/pdf_text_extractor.py "input.pdf" --no-cache
```

5. Force OCR for every page when native PDF text is known to be corrupt:

```bash
python scripts/pdf_text_extractor.py "input.pdf" --force-ocr
```

## Python API

Load `scripts/pdf_text_extractor.py` and call:

```python
process_pdf_to_text(
    pdf_path="input.pdf",
    use_cache=True,
    ocr_backend="tesseract",
    ocr_lang="eng+chi_sim",
    dpi=300,
)
```

## Windows OCR Language Notes

On Windows, prefer the skill venv and bundled extractor script for OCR. The extractor may use the skill-bundled `tessdata` directory, so `pdf_text_extractor.py --self-check` is the authoritative language check; direct `tesseract --list-langs` may only show the system installation and can under-report languages such as `chi_sim`.
## Environment Setup

Install Python dependencies:

```bash
pip install -r scripts/requirements.txt
```

### Windows

```powershell
winget install UB-Mannheim.TesseractOCR
pip install -r scripts/requirements.txt
tesseract --list-langs
```

Install or confirm both `eng` and `chi_sim` language data. If `chi_sim` is missing, add `chi_sim.traineddata` to Tesseract's `tessdata` directory.

### macOS

```bash
brew install tesseract tesseract-lang
pip install -r scripts/requirements.txt
tesseract --list-langs
```

### Debian/Ubuntu Linux

```bash
sudo apt-get update
sudo apt-get install -y tesseract-ocr tesseract-ocr-eng tesseract-ocr-chi-sim
pip install -r scripts/requirements.txt
tesseract --list-langs
```

### Optional PaddleOCR

PaddleOCR is an optional enhanced OCR backend. It is not installed by default because it is heavier and more version-sensitive.

```bash
pip install paddleocr paddlepaddle
```

Use it explicitly:

```bash
python scripts/pdf_text_extractor.py "input.pdf" --ocr-backend paddleocr
```

## Notes

- `PyMuPDF` handles both native text extraction and page rendering; Poppler is optional and only reported in self-checks.
- The script caches full structured results in `.pdf_text_cache/` by default.
- Single-page failures must be represented in the page record and must not block processing of later pages.
