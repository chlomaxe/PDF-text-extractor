# Repository guidance for Codex

## Purpose

This public repository contains a local-only PDF text extraction skill and its supporting OCR assets.

## Safety

- Never commit PDFs supplied by users, extraction results, caches, credentials, or environment files.
- Keep extraction local. Do not add network upload behavior.
- Run the targeted unit tests and the extractor self-check after changing extraction logic.
- Before a commit or push, inspect the staged files and diff for sensitive or generated content.
- Do not force-push, rewrite history, or change repository visibility without explicit user approval.
