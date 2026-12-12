"""Build a private reference index in memory; no disk index or external services."""
from pathlib import Path

import checker
from document_input import InputError, read_path


def load_reference_folder(folder):
    folder = Path(folder)
    files = sorted((p for p in folder.iterdir() if p.is_file() and not p.is_symlink()
                    and p.suffix.lower() in ('.txt', '.pdf')), key=lambda p: (p.name.casefold(), p.name))
    if not (1 <= len(files) <= 100):
        raise InputError('Reference folder needs 1 to 100 .txt or .pdf files at its top level.')
    records = []
    for number, file in enumerate(files, 1):
        try:
            text = read_path(file)
        except (InputError, OSError) as exc:
            raise InputError(f'Could not index reference {file.name}: {exc}') from None
        blocks = checker.split_sentences(text)
        if not blocks:
            raise InputError(f'No checkable text in reference {file.name}.')
        lang = checker.detect_language(' '.join(blocks))
        for i, block in enumerate(blocks, 1):
            if len(block) > 1600:
                raise InputError(f'Reference {file.name} contains a very long block. Split it into shorter sentences or paragraphs.')
            records.append({'id': f'LOCAL-{number:03d}-{i:03d}', 'source': file.name,
                            'citation': f'Private reference · text segment {i}', 'text': block,
                            'url': '', 'lang': lang, 'local': True})
            if len(records) > 2000:
                raise InputError('Reference limit exceeded (2,000 text segments). Choose a narrower topic folder.')
    return records
