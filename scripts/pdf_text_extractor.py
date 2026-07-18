#!/usr/bin/env python3
"""Local PDF mixed text extraction with native text, OCR fallback, and caching.

The script intentionally performs extraction only. It does not summarize,
translate, rewrite, classify, or synthesize PDF contents.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import time
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal


CACHE_SCHEMA_VERSION = "local-pdf-text-extractor-v3"
SKILL_ROOT = Path(__file__).resolve().parents[1]
LOCAL_TESSDATA_DIR = SKILL_ROOT / "tessdata"
Method = Literal["native", "ocr", "failed"]
ConfidenceFlag = Literal["good", "review", "failed"]
OCRBackend = Literal["tesseract", "paddleocr"]


def _module_available(module_name: str) -> bool:
    """Return whether a module can be imported without importing it now."""

    return importlib.util.find_spec(module_name) is not None


def _find_executable(executable: str) -> str | None:
    """Find an executable on PATH, with Windows fallbacks for Tesseract."""

    found = shutil.which(executable)
    if found:
        return found
    if os.name == "nt" and executable.lower() == "tesseract":
        candidates = [
            Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tesseract.exe",
            Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tesseract-OCR" / "tesseract.exe",
        ]
        for candidate in candidates:
            if candidate.exists():
                return str(candidate)
    return None


def _find_tessdata_dir(requested_ocr_lang: str = "eng+chi_sim") -> str | None:
    """Find a tessdata directory that contains all requested languages when possible."""

    requested = [item for item in requested_ocr_lang.split("+") if item]
    candidates = [
        LOCAL_TESSDATA_DIR,
        Path(os.environ["TESSDATA_PREFIX"]) if os.environ.get("TESSDATA_PREFIX") else None,
        Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Tesseract-OCR" / "tessdata",
        Path(os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Tesseract-OCR" / "tessdata",
    ]
    existing = [candidate for candidate in candidates if candidate and candidate.exists()]
    for candidate in existing:
        if all((candidate / f"{lang}.traineddata").exists() for lang in requested):
            return str(candidate)
    return str(existing[0]) if existing else None


def _json_default(value: Any) -> str:
    """Fallback JSON serializer for rare non-serializable values."""

    return str(value)


def clean_text(text: str) -> str:
    """Normalize common PDF extraction noise while preserving text content."""

    text = text.replace("\x00", "")
    text = text.replace("\ufeff", "")
    text = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060]", "", text)
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    text = re.sub(r" *\n *", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


@dataclass(frozen=True)
class EnvironmentReport:
    """Runtime dependency self-checks for local PDF extraction."""

    python_version: str
    python_executable: str
    modules: dict[str, bool]
    executables: dict[str, dict[str, Any]]
    tessdata_dir: str | None
    tesseract_languages: list[str]
    warnings: list[str]

    @classmethod
    def collect(cls, requested_ocr_lang: str = "eng+chi_sim") -> "EnvironmentReport":
        modules = {
            "fitz": _module_available("fitz"),
            "PIL": _module_available("PIL"),
            "pytesseract": _module_available("pytesseract"),
            "cv2": _module_available("cv2"),
            "paddleocr": _module_available("paddleocr"),
        }
        executables = {
            "tesseract": _executable_report("tesseract", ["tesseract", "--version"]),
            "pdftoppm": _executable_report("pdftoppm", ["pdftoppm", "-v"], optional=True),
            "pdfinfo": _executable_report("pdfinfo", ["pdfinfo", "-v"], optional=True),
        }
        tessdata_dir = _find_tessdata_dir(requested_ocr_lang)
        languages = _list_tesseract_languages(executables["tesseract"]["path"], tessdata_dir)
        warnings = _environment_warnings(modules, executables, languages, requested_ocr_lang)
        return cls(
            python_version=sys.version.split()[0],
            python_executable=sys.executable,
            modules=modules,
            executables=executables,
            tessdata_dir=tessdata_dir,
            tesseract_languages=languages,
            warnings=warnings,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "python_version": self.python_version,
            "python_executable": self.python_executable,
            "modules": self.modules,
            "executables": self.executables,
            "tessdata_dir": self.tessdata_dir,
            "tesseract_languages": self.tesseract_languages,
            "warnings": self.warnings,
        }


def _executable_report(
    executable: str,
    version_command: list[str],
    optional: bool = False,
) -> dict[str, Any]:
    """Collect path and version information for a system executable."""

    path = _find_executable(executable)
    report: dict[str, Any] = {
        "available": path is not None,
        "path": path,
        "optional": optional,
        "version": None,
                "error": None,
            }
    if path is None:
        return report
    try:
        command = [path, *version_command[1:]]
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
        version_text = (completed.stdout or completed.stderr).strip()
        report["version"] = version_text.splitlines()[0] if version_text else None
    except Exception as exc:  # pragma: no cover - depends on host executables.
        report["error"] = str(exc)
    return report


def _list_tesseract_languages(tesseract_path: str | None, tessdata_dir: str | None = None) -> list[str]:
    """Return installed Tesseract languages, or an empty list when unavailable."""

    if not tesseract_path:
        return []
    command = [tesseract_path]
    if tessdata_dir:
        command.extend(["--tessdata-dir", tessdata_dir])
    command.append("--list-langs")
    try:
        completed = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=10,
        )
    except Exception:
        return []
    lines = [line.strip() for line in completed.stdout.splitlines() if line.strip()]
    return [line for line in lines if not line.lower().startswith("list of available")]


def _environment_warnings(
    modules: dict[str, bool],
    executables: dict[str, dict[str, Any]],
    languages: list[str],
    requested_ocr_lang: str,
) -> list[str]:
    warnings: list[str] = []
    if not modules["fitz"]:
        warnings.append("PyMuPDF module 'fitz' is missing; PDF processing cannot run.")
    if not modules["PIL"]:
        warnings.append("Pillow module 'PIL' is missing; OCR image preprocessing cannot run.")
    if not modules["pytesseract"]:
        warnings.append("pytesseract is missing; Tesseract OCR backend cannot run.")
    if not modules["cv2"]:
        warnings.append("opencv-python module 'cv2' is missing; advanced preprocessing is unavailable.")
    if not executables["tesseract"]["available"]:
        warnings.append("Tesseract executable is missing; OCR fallback with tesseract cannot run.")

    requested_languages = [item for item in requested_ocr_lang.split("+") if item]
    missing_languages = [item for item in requested_languages if item not in languages]
    if executables["tesseract"]["available"] and missing_languages:
        warnings.append(f"Tesseract language data missing: {', '.join(missing_languages)}.")
    return warnings


class CacheManager:
    """Read and write full extraction results keyed by file fingerprint and settings."""

    def __init__(self, cache_dir: str | None = None) -> None:
        self.cache_dir = Path(cache_dir) if cache_dir else Path.cwd() / ".pdf_text_cache"

    @staticmethod
    def file_hash(pdf_path: Path) -> str:
        digest = hashlib.sha256()
        with pdf_path.open("rb") as handle:
            for chunk in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(chunk)
        return digest.hexdigest()

    def build_key(
        self,
        pdf_path: Path,
        file_hash: str,
        ocr_backend: str,
        ocr_lang: str,
        dpi: int,
        min_native_chars: int,
        force_ocr: bool,
    ) -> str:
        stat = pdf_path.stat()
        payload = {
            "schema": CACHE_SCHEMA_VERSION,
            "file_hash": file_hash,
            "file_size": stat.st_size,
            "ocr_backend": ocr_backend,
            "ocr_lang": ocr_lang,
            "dpi": dpi,
            "min_native_chars": min_native_chars,
            "force_ocr": force_ocr,
        }
        encoded = json.dumps(payload, sort_keys=True, ensure_ascii=True).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def cache_path(self, cache_key: str) -> Path:
        return self.cache_dir / f"{cache_key}.json"

    def load(self, cache_key: str) -> dict[str, Any] | None:
        path = self.cache_path(cache_key)
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as handle:
                cached = json.load(handle)
        except Exception:
            return None
        if isinstance(cached, dict) and "metadata_report" in cached and "pages" in cached:
            cached["metadata_report"]["cache_hit"] = True
            return cached
        return None

    def save(self, cache_key: str, result: dict[str, Any]) -> None:
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        path = self.cache_path(cache_key)
        tmp_path = path.with_suffix(".tmp")
        with tmp_path.open("w", encoding="utf-8") as handle:
            json.dump(result, handle, ensure_ascii=False, indent=2, default=_json_default)
        tmp_path.replace(path)


class NativeExtractor:
    """Extract embedded PDF text from a PyMuPDF page."""

    def extract(self, page: Any) -> str:
        return clean_text(page.get_text("text") or "")


class OCRExtractor:
    """Render a PDF page and extract text through a local OCR backend."""

    def __init__(self, backend: str = "tesseract", ocr_lang: str = "eng+chi_sim", dpi: int = 300) -> None:
        if backend not in {"tesseract", "paddleocr"}:
            raise ValueError("ocr_backend must be 'tesseract' or 'paddleocr'.")
        self.backend = backend
        self.ocr_lang = ocr_lang
        self.dpi = dpi
        self._paddle_reader: Any | None = None

    def extract(self, page: Any) -> str:
        image = self._render_page_to_image(page)
        if self.backend == "tesseract":
            text = self._extract_tesseract(image)
        else:
            text = self._extract_paddleocr(image)
        return clean_text(text)

    def _render_page_to_image(self, page: Any) -> Any:
        try:
            from PIL import Image, ImageOps
        except ImportError as exc:
            raise RuntimeError("Pillow is required for OCR image preprocessing.") from exc

        zoom = self.dpi / 72.0
        matrix = _fitz_module().Matrix(zoom, zoom)
        pixmap = page.get_pixmap(matrix=matrix, alpha=False)
        image = Image.frombytes("RGB", [pixmap.width, pixmap.height], pixmap.samples)
        image = ImageOps.grayscale(image)
        image = ImageOps.autocontrast(image)
        return image

    def _extract_tesseract(self, image: Any) -> str:
        tesseract_path = _find_executable("tesseract")
        if not tesseract_path:
            raise RuntimeError("Tesseract executable was not found on PATH.")
        try:
            import pytesseract
        except ImportError as exc:
            raise RuntimeError("pytesseract is required for the tesseract OCR backend.") from exc
        pytesseract.pytesseract.tesseract_cmd = tesseract_path
        config = ""
        tessdata_dir = _find_tessdata_dir(self.ocr_lang)
        if tessdata_dir:
            config = f"--tessdata-dir {tessdata_dir}"
        return pytesseract.image_to_string(image, lang=self.ocr_lang, config=config)

    def _extract_paddleocr(self, image: Any) -> str:
        if self._paddle_reader is None:
            try:
                from paddleocr import PaddleOCR
            except ImportError as exc:
                raise RuntimeError("paddleocr is not installed.") from exc
            languages = "ch" if "chi" in self.ocr_lang or "ch" in self.ocr_lang else "en"
            self._paddle_reader = PaddleOCR(use_angle_cls=True, lang=languages, show_log=False)

        try:
            import numpy as np
        except ImportError as exc:
            raise RuntimeError("numpy is required by the PaddleOCR backend.") from exc

        result = self._paddle_reader.ocr(np.array(image), cls=True)
        lines: list[str] = []
        for page_result in result or []:
            for item in page_result or []:
                try:
                    text = item[1][0]
                except Exception:
                    continue
                if text:
                    lines.append(str(text))
        return "\n".join(lines)


class QualityAssessor:
    """Heuristics for native-routing decisions and final per-page quality."""

    def __init__(self, min_native_chars: int = 50) -> None:
        self.min_native_chars = min_native_chars

    def assess_native(self, text: str) -> tuple[bool, list[str]]:
        warnings = self._warnings_for_text(text, native=True)
        is_usable = not any(
            warning.startswith(("empty_text", "short_text", "high_replacement_char_ratio", "high_control_char_ratio"))
            for warning in warnings
        )
        return is_usable, warnings

    def assess_final(self, text: str, method: Method, error: str | None = None) -> dict[str, Any]:
        if method == "failed":
            warnings = ["extraction_failed"]
            if error:
                warnings.append(error)
            return {
                "quality_score": 0.0,
                "confidence_flag": "failed",
                "quality_warnings": warnings,
            }

        warnings = self._warnings_for_text(text, native=(method == "native"))
        score = self._score_text(text, warnings)
        flag: ConfidenceFlag = "good" if score >= 0.75 and not warnings else "review"
        return {
            "quality_score": score,
            "confidence_flag": flag,
            "quality_warnings": warnings,
        }

    def _warnings_for_text(self, text: str, native: bool) -> list[str]:
        warnings: list[str] = []
        visible = self._visible_chars(text)
        if not visible:
            warnings.append("empty_text")
            return warnings
        if native and len(visible) < self.min_native_chars:
            warnings.append(f"short_text_below_{self.min_native_chars}_chars")
        if self._replacement_char_ratio(text) > 0.02:
            warnings.append("high_replacement_char_ratio")
        if self._control_char_ratio(text) > 0.02:
            warnings.append("high_control_char_ratio")
        if self._has_repeated_noise(text):
            warnings.append("suspicious_repeated_text")
        return warnings

    @staticmethod
    def _visible_chars(text: str) -> str:
        return "".join(ch for ch in text if not ch.isspace())

    @staticmethod
    def _replacement_char_ratio(text: str) -> float:
        visible = QualityAssessor._visible_chars(text)
        if not visible:
            return 0.0
        bad = visible.count("\ufffd") + visible.count("?")
        return bad / len(visible)

    @staticmethod
    def _control_char_ratio(text: str) -> float:
        visible = QualityAssessor._visible_chars(text)
        if not visible:
            return 0.0
        control = sum(1 for ch in visible if unicodedata.category(ch).startswith("C"))
        return control / len(visible)

    @staticmethod
    def _has_repeated_noise(text: str) -> bool:
        tokens = re.findall(r"\S{3,}", text)
        if len(tokens) < 20:
            return False
        counts: dict[str, int] = {}
        for token in tokens:
            counts[token] = counts.get(token, 0) + 1
        return max(counts.values(), default=0) / len(tokens) > 0.35

    @staticmethod
    def _score_text(text: str, warnings: list[str]) -> float:
        visible_len = len(QualityAssessor._visible_chars(text))
        if visible_len == 0:
            return 0.0
        score = 1.0
        if visible_len < 20:
            score -= 0.45
        elif visible_len < 80:
            score -= 0.2
        score -= 0.2 * len(warnings)
        return round(max(0.0, min(1.0, score)), 3)


class PagePipeline:
    """Run native extraction first, then route weak pages to OCR."""

    def __init__(self, ocr_backend: str, ocr_lang: str, dpi: int, min_native_chars: int, force_ocr: bool) -> None:
        self.native = NativeExtractor()
        self.ocr = OCRExtractor(backend=ocr_backend, ocr_lang=ocr_lang, dpi=dpi)
        self.assessor = QualityAssessor(min_native_chars=min_native_chars)
        self.force_ocr = force_ocr

    def process_page(self, page: Any, page_num: int) -> dict[str, Any]:
        native_warnings: list[str] = []
        if not self.force_ocr:
            try:
                native_text = self.native.extract(page)
                native_ok, native_warnings = self.assessor.assess_native(native_text)
                if native_ok:
                    return self._page_result(page_num, "native", native_text)
            except Exception as exc:
                native_warnings = [f"native_exception: {exc}"]

        try:
            ocr_text = self.ocr.extract(page)
            if not ocr_text:
                return self._failed_page(page_num, "ocr_empty_text", native_warnings)
            result = self._page_result(page_num, "ocr", ocr_text)
            result["native_quality_warnings"] = native_warnings
            return result
        except Exception as exc:
            return self._failed_page(page_num, f"ocr_exception: {exc}", native_warnings)

    def _page_result(self, page_num: int, method: Method, text: str) -> dict[str, Any]:
        quality = self.assessor.assess_final(text, method)
        return {
            "page_num": page_num,
            "method": method,
            "text": text,
            **quality,
        }

    def _failed_page(self, page_num: int, error: str, prior_warnings: list[str]) -> dict[str, Any]:
        quality = self.assessor.assess_final("", "failed", error=error)
        return {
            "page_num": page_num,
            "method": "failed",
            "text": "",
            "error": error,
            "quality_score": quality["quality_score"],
            "confidence_flag": quality["confidence_flag"],
            "quality_warnings": prior_warnings + quality["quality_warnings"],
        }


def _fitz_module() -> Any:
    try:
        import fitz
    except ImportError as exc:
        raise RuntimeError("PyMuPDF is required. Install it with: pip install PyMuPDF") from exc
    return fitz


def _error_result(
    pdf_path: Path,
    file_hash: str | None,
    started_at: float,
    environment: EnvironmentReport,
    error: str,
) -> dict[str, Any]:
    return {
        "metadata_report": {
            "source_pdf": str(pdf_path),
            "file_hash": file_hash,
            "total_pages": 0,
            "native_pages": 0,
            "ocr_pages": 0,
            "failed_pages": 0,
            "review_pages": [],
            "cache_hit": False,
            "elapsed_seconds": round(time.perf_counter() - started_at, 3),
            "environment": environment.to_dict(),
            "error": error,
        },
        "pages": [],
    }


def process_pdf_to_text(
    pdf_path: str,
    use_cache: bool = True,
    cache_dir: str | None = None,
    ocr_backend: str = "tesseract",
    ocr_lang: str = "eng+chi_sim",
    dpi: int = 300,
    min_native_chars: int = 50,
    force_ocr: bool = False,
) -> dict[str, Any]:
    """Convert one local PDF into structured page text and a metadata report."""

    started_at = time.perf_counter()
    source = Path(pdf_path).expanduser().resolve()
    environment = EnvironmentReport.collect(requested_ocr_lang=ocr_lang)

    if ocr_backend not in {"tesseract", "paddleocr"}:
        return _error_result(source, None, started_at, environment, "ocr_backend must be 'tesseract' or 'paddleocr'.")
    if dpi < 72:
        return _error_result(source, None, started_at, environment, "dpi must be at least 72.")
    if min_native_chars < 0:
        return _error_result(source, None, started_at, environment, "min_native_chars must be non-negative.")
    if not source.exists():
        return _error_result(source, None, started_at, environment, "PDF file does not exist.")
    if not source.is_file():
        return _error_result(source, None, started_at, environment, "PDF path is not a file.")

    cache = CacheManager(cache_dir=cache_dir)
    try:
        file_hash = cache.file_hash(source)
        cache_key = cache.build_key(source, file_hash, ocr_backend, ocr_lang, dpi, min_native_chars, force_ocr)
    except Exception as exc:
        return _error_result(source, None, started_at, environment, f"Failed to fingerprint PDF: {exc}")

    if use_cache:
        cached = cache.load(cache_key)
        if cached is not None:
            return cached

    try:
        fitz = _fitz_module()
        document = fitz.open(source)
    except Exception as exc:
        return _error_result(source, file_hash, started_at, environment, f"Failed to open PDF: {exc}")

    pages: list[dict[str, Any]] = []
    total_pages = 0
    try:
        total_pages = int(document.page_count)
        pipeline = PagePipeline(
            ocr_backend=ocr_backend,
            ocr_lang=ocr_lang,
            dpi=dpi,
            min_native_chars=min_native_chars,
            force_ocr=force_ocr,
        )
        for index in range(total_pages):
            try:
                page = document.load_page(index)
                pages.append(pipeline.process_page(page, index + 1))
            except Exception as exc:
                assessor = QualityAssessor(min_native_chars=min_native_chars)
                quality = assessor.assess_final("", "failed", error=f"page_exception: {exc}")
                pages.append(
                    {
                        "page_num": index + 1,
                        "method": "failed",
                        "text": "",
                        "error": f"page_exception: {exc}",
                        **quality,
                    }
                )
    finally:
        try:
            document.close()
        except Exception:
            pass

    native_pages = sum(1 for page in pages if page.get("method") == "native")
    ocr_pages = sum(1 for page in pages if page.get("method") == "ocr")
    failed_pages = sum(1 for page in pages if page.get("method") == "failed")
    review_pages = [
        int(page["page_num"])
        for page in pages
        if page.get("confidence_flag") in {"review", "failed"} or page.get("quality_warnings")
    ]

    result = {
        "metadata_report": {
            "source_pdf": str(source),
            "file_hash": file_hash,
            "cache_key": cache_key,
            "total_pages": total_pages,
            "native_pages": native_pages,
            "ocr_pages": ocr_pages,
            "failed_pages": failed_pages,
            "review_pages": review_pages,
            "cache_hit": False,
            "elapsed_seconds": round(time.perf_counter() - started_at, 3),
            "environment": environment.to_dict(),
            "settings": {
                "ocr_backend": ocr_backend,
                "ocr_lang": ocr_lang,
                "dpi": dpi,
                "min_native_chars": min_native_chars,
                "force_ocr": force_ocr,
                "cache_schema_version": CACHE_SCHEMA_VERSION,
            },
        },
        "pages": pages,
    }

    if use_cache:
        try:
            cache.save(cache_key, result)
        except Exception as exc:
            result["metadata_report"].setdefault("warnings", []).append(f"cache_save_failed: {exc}")

    return result


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Convert a local PDF to structured page text with native extraction and OCR fallback.",
    )
    parser.add_argument("pdf_path", nargs="?", help="Path to the input PDF.")
    parser.add_argument("--output", "-o", help="Write JSON result to this file. Defaults to stdout.")
    parser.add_argument("--cache-dir", help="Cache directory. Defaults to .pdf_text_cache in the current directory.")
    parser.add_argument("--no-cache", action="store_true", help="Disable cache reads and writes.")
    parser.add_argument(
        "--ocr-backend",
        choices=["tesseract", "paddleocr"],
        default="tesseract",
        help="Local OCR backend to use when native extraction is weak.",
    )
    parser.add_argument("--ocr-lang", default="eng+chi_sim", help="OCR language string, e.g. eng+chi_sim.")
    parser.add_argument("--dpi", type=int, default=300, help="Render DPI for OCR pages.")
    parser.add_argument("--min-native-chars", type=int, default=50, help="Minimum visible characters for native text.")
    parser.add_argument("--force-ocr", action="store_true", help="Use OCR for every page instead of native routing.")
    parser.add_argument("--self-check", action="store_true", help="Print dependency self-check JSON and exit.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)

    if args.self_check:
        report = EnvironmentReport.collect(requested_ocr_lang=args.ocr_lang)
        print(json.dumps(report.to_dict(), ensure_ascii=False, indent=2, default=_json_default))
        return 0

    if not args.pdf_path:
        parser.error("pdf_path is required unless --self-check is used.")

    result = process_pdf_to_text(
        pdf_path=args.pdf_path,
        use_cache=not args.no_cache,
        cache_dir=args.cache_dir,
        ocr_backend=args.ocr_backend,
        ocr_lang=args.ocr_lang,
        dpi=args.dpi,
        min_native_chars=args.min_native_chars,
        force_ocr=args.force_ocr,
    )

    payload = json.dumps(result, ensure_ascii=False, indent=2, default=_json_default)
    if args.output:
        output_path = Path(args.output).expanduser().resolve()
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(payload + "\n", encoding="utf-8")
    else:
        print(payload)

    return 1 if result["metadata_report"].get("error") else 0


if __name__ == "__main__":
    raise SystemExit(main())
