"""
Import counselor toolkit PDFs from the sample content folder into the database.

Every PDF is uploaded. Short and long filenames for the same id (for example
CE03.pdf and CE03 Career Comparison Matrix.pdf) are stored as separate rows when
their content differs. Metadata from the master resource index is applied to the
primary id row when available.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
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
    number = int(match.group("num"))
    if prefix == "CW" and number == 7 and match.group("num").startswith("00"):
        number = 7
    return f"{prefix}-{number:02d}"


def parse_base_code_from_filename(name: str) -> str | None:
    return normalize_code(Path(name).stem)


def is_bare_code_filename(path: Path, base_code: str) -> bool:
    stem = path.stem.upper().replace(" ", "").replace("-", "").replace("_", "")
    return stem == base_code.replace("-", "")


def filename_title(path: Path, base_code: str) -> str:
    stem = path.stem
    title = re.sub(r"^[A-Za-z]+\s*-?\s*\d{1,3}\s*", "", stem).strip(" -_")
    title = re.sub(r"\s+", " ", title)
    if title:
        return title
    return base_code


def slug_suffix(path: Path, base_code: str) -> str:
    title = filename_title(path, base_code)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", title).strip("-").upper()
    if not slug:
        return "ALT"
    return slug[:40]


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


def assign_unique_codes(paths_by_base: dict[str, list[Path]]) -> list[tuple[str, str, Path]]:
    """
    Return (unique_code, base_code, path) for every PDF.

    One file keeps the plain base id (preferred for the master index). Extra files
    for the same base id get a suffix so both PDFs can be stored.
    """
    assigned: list[tuple[str, str, Path]] = []
    used = set()

    def take(code: str) -> str:
        candidate = code
        n = 2
        while candidate in used:
            candidate = f"{code}-{n}"
            n += 1
        used.add(candidate)
        return candidate

    for base_code, paths in sorted(paths_by_base.items()):
        paths = sorted(paths, key=lambda p: (is_bare_code_filename(p, base_code), len(p.stem), p.name))
        # Prefer a descriptive filename for the plain base code.
        primary = sorted(
            paths,
            key=lambda p: (
                0 if not is_bare_code_filename(p, base_code) else 1,
                -len(p.stem),
                p.name,
            ),
        )[0]
        for path in paths:
            if path == primary:
                unique = take(base_code)
            elif is_bare_code_filename(path, base_code):
                unique = take(f"{base_code}-A")
            else:
                unique = take(f"{base_code}-{slug_suffix(path, base_code)}")
            assigned.append((unique, base_code, path))
    return assigned


class Command(BaseCommand):
    help = "Upload every counselor toolkit PDF from the sample content folder."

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
        by_base: dict[str, list[Path]] = defaultdict(list)
        skipped = []
        for path in pdfs:
            base = parse_base_code_from_filename(path.name)
            if not base:
                skipped.append(f"no code: {path.name}")
                continue
            by_base[base].append(path)

        assigned = assign_unique_codes(by_base)
        created = updated = unchanged = failed = 0

        for unique_code, base_code, path in assigned:
            size = path.stat().st_size
            if size > max_bytes:
                failed += 1
                self.stderr.write(
                    f"SKIP oversized {unique_code}: {size / 1024 / 1024:.2f} MB > {settings.max_upload_mb} MB ({path.name})"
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

            meta = meta_by_code.get(base_code) or {}
            # Plain base-code rows keep master-index title/purpose; variants use the filename.
            if unique_code == base_code and meta.get("title"):
                title = (meta.get("title") or "").strip()
                purpose = (meta.get("purpose") or "").strip()
                audience = (meta.get("audience") or "").strip()
                format_label = (meta.get("format") or "PDF").strip() or "PDF"
            else:
                title = filename_title(path, base_code)
                purpose = (meta.get("purpose") or "").strip()
                if unique_code != base_code:
                    purpose = (
                        f"Additional PDF for {base_code}. "
                        + (purpose if purpose else "Uploaded from the counselor toolkit content folder.")
                    ).strip()
                audience = (meta.get("audience") or "").strip()
                format_label = "PDF"

            try:
                sort_order = int(base_code.split("-", 1)[1])
            except Exception:
                sort_order = 0
            if unique_code != base_code:
                sort_order = sort_order * 100 + 1

            existing = CounselorToolkitResource.objects.filter(resource_code=unique_code).first()
            if options["dry_run"]:
                action = "replace" if existing and options["replace"] else ("skip-existing" if existing else "create")
                self.stdout.write(
                    f"{action}\t{unique_code}\tbase={base_code}\tcat={cat_num}\t"
                    f"group={getattr(group, 'title', '-')}\t{path.name}\t{size}"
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
                target = CounselorToolkitResource(resource_code=unique_code)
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
            target.save()
            CounselorToolkitResource.objects.filter(pk=target.pk).update(
                file_size=size,
                original_filename=path.name[:255],
            )
            target.file_size = size
            self.stdout.write(self.style.SUCCESS(f"saved {unique_code} <- {path.name} ({target.file_size_label})"))

        if options["dry_run"]:
            self.stdout.write(
                self.style.WARNING(
                    f"Dry run only. files={len(assigned)} source_pdfs={len(pdfs)} "
                    f"unique_base_ids={len(by_base)} skipped={len(skipped)}"
                )
            )
            return

        self.stdout.write(
            self.style.SUCCESS(
                f"Done. created={created} updated={updated} unchanged={unchanged} failed={failed} "
                f"uploaded_rows={CounselorToolkitResource.objects.count()} source_pdfs={len(pdfs)}"
            )
        )
        if skipped:
            for line in skipped[:20]:
                self.stdout.write(f"note: {line}")
