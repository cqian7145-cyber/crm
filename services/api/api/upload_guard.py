"""Validate uploads before handing bytes to document parsers."""

from io import BytesIO
from pathlib import PurePosixPath
from zipfile import BadZipFile, ZipFile

from fastapi import HTTPException

LIMIT = 8 * 1024 * 1024


def validate_file(name, data, kind=None):
    if len(data) > LIMIT:
        raise HTTPException(413, "Maximum file size is 8 MiB")
    invalid = HTTPException(415, "Expected a safe PDF or XLSX file")
    if (
        not name
        or len(name) > 200
        or "/" in name
        or "\\" in name
        or any(ord(c) < 32 for c in name)
    ):
        raise invalid
    if (
        name.lower().endswith(".pdf")
        and data.startswith(b"%PDF-")
        and b"%%EOF" in data[-1024:]
    ):
        if kind and not kind.upper().startswith("PDF"):
            raise invalid
        return
    if not name.lower().endswith(".xlsx") or (
        kind and not kind.upper().startswith("EXCEL")
    ):
        raise invalid
    try:
        with ZipFile(BytesIO(data)) as archive:
            entries = archive.infolist()
            if (
                len(entries) > 512
                or sum(e.file_size for e in entries) > 32 * 1024 * 1024
            ):
                raise invalid
            if not {"[Content_Types].xml", "xl/workbook.xml"}.issubset(
                archive.namelist()
            ):
                raise invalid
            for e in entries:
                path = PurePosixPath(e.filename)
                if (
                    path.is_absolute()
                    or ".." in path.parts
                    or "\\" in e.filename
                    or ":" in e.filename
                    or e.flag_bits & 1
                    or e.filename.lower().endswith(".bin")
                    or e.filename.startswith("xl/externalLinks/")
                ):
                    raise invalid
    except BadZipFile as exc:
        raise invalid from exc
