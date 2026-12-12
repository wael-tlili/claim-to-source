"""Read supported local inputs. PDF extraction runs in a timed child process."""
import importlib.util
import subprocess
import sys
from io import BytesIO
from pathlib import Path

MAX_BYTES = 5 * 1024 * 1024
MAX_CHARS = 16_000
MAX_PAGES = 30


class InputError(ValueError):
    pass


def checked_text(text):
    if len(text) > MAX_CHARS:
        raise InputError('Text exceeds 16,000 characters. Split it into smaller files.')
    if not text.strip():
        raise InputError('No readable text. Scanned PDFs need OCR before import.')
    return text


def read_document(name, data):
    if len(data) > MAX_BYTES:
        raise InputError('File exceeds the 5 MiB limit.')
    suffix = Path(name).suffix.lower()
    if suffix == '.txt':
        try:
            return checked_text(data.decode('utf-8-sig'))
        except UnicodeDecodeError:
            raise InputError('Save the text file as UTF-8 and try again.') from None
    if suffix != '.pdf':
        raise InputError('Choose a .txt or .pdf document.')
    if not data.startswith(b'%PDF-'):
        raise InputError('This file is not a recognizable PDF.')
    if importlib.util.find_spec('pypdf') is None:
        raise InputError('PDF import needs pypdf. Run: python -m pip install -r requirements.txt')
    try:
        result = subprocess.run([sys.executable, '-I', str(Path(__file__).resolve())], input=data,
                                capture_output=True, timeout=12, check=False)
    except subprocess.TimeoutExpired:
        raise InputError('PDF extraction timed out. Try a smaller document.') from None
    if result.returncode:
        reason = result.stdout.decode('utf-8', errors='replace').strip() if result.returncode == 2 else ''
        raise InputError(reason or 'Could not extract this PDF. Try exporting it to UTF-8 text.')
    return checked_text(result.stdout.decode('utf-8'))


def read_path(path):
    with path.open('rb') as stream:
        return read_document(path.name, stream.read(MAX_BYTES + 1))


def extract_pdf(data):
    from pypdf import PdfReader
    reader = PdfReader(BytesIO(data))
    if reader.is_encrypted:
        raise InputError('Encrypted PDFs are not supported.')
    if len(reader.pages) > MAX_PAGES:
        raise InputError('PDF exceeds 30 pages. Split it into smaller files.')
    pages = []
    total = 0
    for page in reader.pages:
        text = page.extract_text() or ''
        if not text.strip():
            raise InputError('At least one PDF page has no extractable text. Use OCR or export a text-only copy first.')
        total += len(text) + 2
        if total > MAX_CHARS:
            raise InputError('Extracted text exceeds 16,000 characters. Split the PDF into smaller files.')
        pages.append(" ".join(text.split()))
    return checked_text('\n\n'.join(pages))


if __name__ == '__main__':
    try:
        sys.stdout.buffer.write(extract_pdf(sys.stdin.buffer.read(MAX_BYTES + 1)).encode('utf-8'))
    except InputError as exc:
        sys.stdout.buffer.write(str(exc).encode('utf-8'))
        sys.exit(2)
    except Exception:
        sys.exit(1)
