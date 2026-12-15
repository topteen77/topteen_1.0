"""
Import counselor toolkit PDFs from the sample content folder into the database.

Only PDFs are uploaded. When both a short code file (SC05.pdf) and a named file
(SC05 Student Strengths....pdf) exist for the same id, the named file is used.
Metadata is taken from the master resource index when available.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from django.core.files import File
from django.core.management.base import BaseCommand, CommandError

from counselor.models import (
    CounselorToolkitCategory,
    CounselorToolkitGroup,
    CounselorToolkitResource,
    CounselorToolkitSettings,
)
from counselor.toolkit import seed_toolkit_outline

CODE_RE = re.compile(r"^(?P<pre>[A-Za-z]+)\s*-?\s*(?P<num>\d{1,3})\b")


def normalize_code(raw: str) -> str | None:
    text = (raw or "").strip().upper().replace("_", " ")
    match = CODE_RE.match(text)
    if not match:
        return None
    prefix = match.group("pre")
    # CW007 in the sample folder is CW-07 in the master index.
    number = int(match.group("num"))
    if prefix == "CW" and number == 7 and match.group("num").startswith("00"):
        number = 7
    return f"{prefix}-{number:02d}"


def parse_code_from_filename(name: str) -> str | None:
    stem = Path(name).stem
    # Prefer the leading code token.
    return normalize_code(stem)


def category_number_from_path(path: Path, root: Path) -> int | None:
    try:
        top = path.relative_to(root).parts[0]
    except ValueError:
        return None
    match = re.match(r"CATEGORY\s+(\d+)\b", top, flags=re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1))


def group_letter_from_path(path: Path, root: Path) -> str | None:
    try:
        parts = path.relative_to(root).parts
    except ValueError:
        return None
    if len(parts) < 3:
        return None
    letter = parts[1].strip().upper()
    if len(letter) == 1 and letter.isalpha():
        return letter
    return None


def choose_best_pdf(paths: list[Path]) -> Path:
    """Prefer the longer descriptive filename over a bare CODE.pdf."""

    def score(path: Path) -> tuple:
        stem = path.stem
        code = parse_code_from_filename(path.name) or ""
        bare = stem.upper().replace(" ", "").replace("-", "") == code.replace("-", "")
        return (0 if bare else 1, len(stem), -path.stat().st_size)

    return sorted(paths, key=score, reverse=True)[0]


class Command(BaseCommand):
    help = "Upload counselor toolkit PDFs from the sample content folder."

    def add_arguments(self, parser):
        parser.add_argument(
            "--source",
            default="/home/itpc6/Public/share/arvinder/counsellors toolkit/counsellor toolkit",
            help="Folder that contains CATEGORY 1..9 and the master index docx.",
        )
        parser.add_argument(
            "--index-json",
            default="/tmp/toolkit_index.json",
            help="Optional master index JSON. If missing, titles come from filenames.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Show what would be uploaded without writing.",
        )
        parser.add_argument(
            "--replace",
            action="store_true",
            help="Replace an existing PDF for the same resource code.",
        )

    def handle(self, *args, **options):
        root = Path(options["source"]).expanduser().resolve()
        if not root.is_dir():
            raise CommandError(f"Source folder not found: {root}")

        seed_toolkit_outline()
        settings = CounselorToolkitSettings.load()
        max_bytes = settings.max_upload_bytes

        meta_by_code = {}
        index_path = Path(options["index_json"]).expanduser()
        if index_path.is_file():
            for row in json.loads(index_path.read_text()):
                code = normalize_code(row.get("code") or "")
                if code:
                    meta_by_code[code] = row
        else:
            self.stdout.write(self.style.WARNING(f"No index JSON at {index_path}; using filenames."))

        categories = {c.sort_order: c for c in CounselorToolkitCategory.objects.all()}
        if len(categories) < 9:
            raise CommandError("Expected nine toolkit categories. Open admin categories once, then retry.")

        groups_by_cat = {}
        for group in CounselorToolkitGroup.objects.select_related("category").all():
            groups_by_cat.setdefault(group.category_id, []).append(group)

        pdfs = [
            p
            for p in root.rglob("*.pdf")
            if p.is_file()
            and "_originals" not in p.parts
            and not p.name.startswith(".")
            and not p.name.startswith("~")
        ]
        by_code: dict[str, list[Path]] = {}
        skipped = []
        for path in pdfs:
            code = parse_code_from_filename(path.name)
            if not code:
                skipped.append(f"no code: {path.name}")
                continue
            by_code.setdefault(code, []).append(path)

        created = updated = unchanged = failed = 0
        for code in sorted(by_code.keys()):
            path = choose_best_pdf(by_code[code])
            size = path.stat().st_size
            if size > max_bytes:
                failed += 1
                self.stderr.write(
                    f"SKIP oversized {code}: {size / 1024 / 1024:.2f} MB > {settings.max_upload_mb} MB ({path.name})"
                )
                continue
            if path.read_bytes()[:5] != b"%PDF-":
                failed += 1
                self.stderr.write(f"SKIP not a PDF header: {path}")
                continue

            cat_num = category_number_from_path(path, root)
            if not cat_num or cat_num not in categories:
                failed += 1
                self.stderr.write(f"SKIP unknown category for {path}")
                continue
            category = categories[cat_num]
            letter = group_letter_from_path(path, root)
            group = None
            if letter:
                for candidate in groups_by_cat.get(category.id, []):
                    if candidate.title.strip().upper().startswith(f"{letter}."):
                        group = candidate
                        break

            meta = meta_by_code.get(code) or {}
            title = (meta.get("title") or "").strip()
            if not title:
                stem = path.stem
                # Drop leading code from the filename title.
                title = re.sub(r"^[A-Za-z]+\s*-?\s*\d{1,3}\s*", "", stem).strip(" -_") or stem
                title = re.sub(r"\s+", " ", title)
            purpose = (meta.get("purpose") or "").strip()
            audience = (meta.get("audience") or "").strip()
            format_label = (meta.get("format") or "PDF").strip() or "PDF"
            try:
                sort_order = int(code.split("-", 1)[1])
            except Exception:
                sort_order = 0

            existing = CounselorToolkitResource.objects.filter(resource_code=code).first()
            if options["dry_run"]:
                action = "replace" if existing and options["replace"] else ("skip-existing" if existing else "create")
                self.stdout.write(
                    f"{action}\t{code}\tcat={cat_num}\tgroup={getattr(group, 'title', '-')}\t{path.name}\t{size}"
                )
                continue

            if existing and not options["replace"]:
                unchanged += 1
                continue

            if existing and options["replace"]:
                if existing.document:
                    existing.document.delete(save=False)
                target = existing
                updated += 1
            else:
                target = CounselorToolkitResource(resource_code=code)
                created += 1

            target.category = category
            target.group = group
            target.title = title[:255]
            target.purpose = purpose
            target.audience = audience[:120]
            target.format_label = format_label[:80]
            target.sort_order = sort_order
            target.is_published = True
            target.file_size = size
            target.original_filename = path.name[:255]
            with path.open("rb") as handle:
                target.document.save(path.name, File(handle), save=False)
            # Avoid model.save() re-validating an already-committed FileField as a fresh upload.
            target.save()
            CounselorToolkitResource.objects.filter(pk=target.pk).update(
                file_size=size,
                original_filename=path.name[:255],
            )
            target.file_size = size
            self.stdout.write(self.style.SUCCESS(f"saved {code} <- {path.name} ({target.file_size_label})"))

        if options["dry_run"]:
            self.stdout.write(
                self.style.WARNING(
                    f"Dry run only. Unique codes={len(by_code)} source_pdfs={len(pdfs)} skipped={len(skipped)}"
                )
            )
            return

        self.stdout.write(
            self.style.SUCCESS(
                f"Done. created={created} updated={updated} unchanged={unchanged} failed={failed} "
                f"unique_codes={len(by_code)} source_pdfs={len(pdfs)}"
            )
        )
        if skipped:
            for line in skipped[:20]:
                self.stdout.write(f"note: {line}")
