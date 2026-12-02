"""Choose the ingestion pipeline for a stored file."""

from pathlib import Path

from app.core.config import Settings
from app.ingestion.corrupt import precheck
from app.ingestion.filetype import FileKind
from app.ingestion.image import ingest_image
from app.ingestion.pdf import ingest_pdf
from app.ingestion.spreadsheet import ingest_spreadsheet
from app.ingestion.types import IngestStream


def ingest(path: Path, filename: str, settings: Settings) -> IngestStream:
    """Validate the file and return its pages. Raises ProcessingError with a reason code."""
    kind = precheck(path, filename)
    match kind:
        case FileKind.PDF:
            return ingest_pdf(path, settings)
        case FileKind.JPG | FileKind.PNG | FileKind.TIFF:
            return ingest_image(path, settings)
        case FileKind.XLSX | FileKind.XLS | FileKind.CSV:
            return ingest_spreadsheet(path, kind, settings)
