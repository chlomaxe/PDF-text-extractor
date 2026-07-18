# Local PDF Text Extractor

A local-only Codex skill for converting PDF files into page-numbered, quality-scored JSON text assets. It first extracts embedded text with PyMuPDF and sends pages with weak or missing text through local OCR.

No PDF content is uploaded by this tool. It extracts text only; it does not summarize, translate, classify, or otherwise rewrite PDF content.

## Repository layout

- `SKILL.md` — instructions for invoking the skill in Codex.
- `scripts/pdf_text_extractor.py` — command-line and Python API implementation.
- `scripts/requirements.txt` — required Python packages.
- `tests/` — dependency-light unit tests for core text and quality logic.
- `tessdata/` — bundled English, Simplified Chinese, and script-detection data for Tesseract OCR.
- `agents/openai.yaml` — skill metadata.

## Requirements

- Python 3.10 or newer.
- Tesseract OCR for OCR fallback. Native-text-only PDFs may still work without it.

Install Python dependencies:

```bash
python -m pip install -r scripts/requirements.txt
```

On Windows, install Tesseract with:

```powershell
winget install UB-Mannheim.TesseractOCR
```

## Usage

Run the environment self-check:

```bash
python scripts/pdf_text_extractor.py --self-check
```

Extract a PDF to a JSON file:

```bash
python scripts/pdf_text_extractor.py input.pdf --output result.json
```

Use mixed English and Simplified Chinese OCR (the default):

```bash
python scripts/pdf_text_extractor.py input.pdf --ocr-backend tesseract --ocr-lang eng+chi_sim
```

The JSON result contains a `metadata_report` plus one record per page. Each page records its extraction method, text, quality score, confidence flag, and any quality warnings.

## Tests

```bash
python -m unittest discover -s tests -v
```

## License and third-party data

This repository's code and documentation are licensed under the Apache License 2.0. The bundled Tesseract language data are also Apache-2.0; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
