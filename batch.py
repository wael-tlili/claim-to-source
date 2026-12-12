#!/usr/bin/env python3
"""Review a folder of educational fiches and export a local QC queue."""
import argparse
import csv
import html
from collections import Counter
from pathlib import Path

import checker
from document_input import InputError, read_path

LABELS = [checker.SUPPORTED, checker.CONFLICT, checker.REVIEW, checker.NO_SOURCE]
FIELDS = ['file', 'language', 'status', 'sentences', 'source_match', 'possible_conflict', 'review', 'no_match', 'note']


def review_folder(folder, corpus, language='auto'):
    files = sorted((p for p in folder.iterdir() if p.is_file() and not p.is_symlink()
                    and p.suffix.lower() in ('.txt', '.pdf')), key=lambda p: (p.name.casefold(), p.name))
    if not files:
        raise InputError('No .txt or .pdf files found in this folder.')
    if len(files) > 200:
        raise InputError('Split the folder into batches of 200 documents or fewer.')
    rows = []
    for path in files:
        try:
            results, meta = checker.run_check(read_path(path), corpus, language)
            if not results:
                raise InputError('No checkable sentences were found.')
            counts = Counter(r['verdict'] for r in results)
            status = ('Flagged' if counts[checker.CONFLICT] else 'Needs review'
                      if counts[checker.REVIEW] or counts[checker.NO_SOURCE] else 'No flags')
            row = [path.name, checker.LANG_NAMES.get(meta['lang'], 'Uncertain'), status, len(results),
                   *(counts[label] for label in LABELS), '']
        except (InputError, OSError) as exc:
            row = [path.name, '', 'Not checked', None, None, None, None, None,
                   str(exc) if isinstance(exc, InputError) else 'Unable to read the file.']
        rows.append(row)
    priority = {'Flagged': 0, 'Not checked': 1, 'Needs review': 2, 'No flags': 3}
    return sorted(rows, key=lambda row: priority[row[2]])


def write_csv(rows, target):
    with target.open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(FIELDS)
        for row in rows:
            writer.writerow(["'" + x if isinstance(x, str) and (x.lstrip().startswith(('=', '+', '-', '@'))
                             or x.startswith(('\t', '\r', '\n'))) else x for x in row])


def render_html(rows):
    counts = Counter(row[2] for row in rows)
    badges = [('Documents', len(rows)), ('Flagged', counts['Flagged']),
              ('Needs review', counts['Needs review']), ('Not checked', counts['Not checked'])]
    top = ''.join(f'<div><strong>{value}</strong><span>{name}</span></div>' for name, value in badges)
    headers = ('Document', 'Language', 'Status', 'Sentences', 'Source match', 'Possible conflict', 'Review', 'No match', 'Note')
    heading = ''.join(f'<th scope="col">{h}</th>' for h in headers)
    body = ''
    for row in rows:
        css = {'Flagged':'flagged', 'Not checked':'not-checked', 'Needs review':'review', 'No flags':'quiet'}[row[2]]
        cells = ''.join(f'<td>{html.escape(str(cell)) if cell is not None else "&ndash;"}</td>' for cell in row[1:])
        body += f'<tr class="{css}"><th scope="row">{html.escape(row[0])}</th>{cells}</tr>'
    return f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>Batch review | Claim-to-source</title>
<style>
*{{box-sizing:border-box}} body{{margin:0;background:#f2f5f9;color:#162540;font:16px/1.5 system-ui,sans-serif}} main{{max-width:1200px;margin:auto;padding:42px 28px}}
header{{background:#142745;color:white;padding:28px 32px;border-radius:18px}} h1{{margin:2px 0 6px;font-size:2.2rem}} header p{{margin:2px 0;color:#cfdeee}} header small{{color:#a5c9ef;letter-spacing:.13em;font-weight:700}}
.metrics{{display:grid;grid-template-columns:repeat(auto-fit,minmax(125px,1fr));gap:12px;margin:16px 0 26px}} .metrics div{{background:white;border:1px solid #dce4ef;border-radius:12px;padding:12px 16px}} strong,span{{display:block}} .metrics strong{{font-size:1.8rem}} .metrics span{{font-size:.86rem;color:#425775}}
.table{{overflow-x:auto;background:white;border:1px solid #dce4ef;border-radius:12px}} table{{border-collapse:collapse;width:100%;text-align:left}} th,td{{padding:12px 10px;font-size:.86rem;vertical-align:top;border-bottom:1px solid #e0e8f1}} thead{{background:#e8eef6}} tbody th{{overflow-wrap:anywhere;min-width:165px}} .flagged td:nth-child(3){{color:#a32420;font-weight:700}} .not-checked td:nth-child(3){{color:#795012;font-weight:700}} footer,p.note{{color:#425775;font-size:.92rem}}
</style></head><body><main><header><small>CLAIM-TO-SOURCE · DEMO</small><h1>Batch review queue</h1><p>Sentence-level signals across teaching documents. Prioritize flags, then verify the sources.</p></header>
<section class="metrics" aria-label="Batch totals">{top}</section><div class="table"><table aria-label="Document verdict counts"><thead><tr>{heading}</tr></thead><tbody>{body}</tbody></table></div>
<p class="note"><b>No flags</b> does not mean validated. A source match reflects textual similarity, not clinical agreement. Not checked files have no verdict counts.</p><footer>Local educational prototype. No clinical accuracy score. Not for patient care.</footer></main></body></html>'''


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('folder', type=Path)
    ap.add_argument('--html', type=Path, default=Path('batch-report.html'))
    ap.add_argument('--csv', type=Path, default=Path('batch-report.csv'))
    ap.add_argument('--lang', choices=('auto','en','fr','de'), default='auto')
    ap.add_argument("--references", type=Path, help="Use a private reference folder instead of public sources.")
    args = ap.parse_args()
    if args.html.suffix.lower() != '.html' or args.csv.suffix.lower() != '.csv':
        ap.error('Choose a .html report path and a .csv export path.')
    try:
        if args.references:
            if args.folder.resolve() == args.references.resolve():
                raise InputError('Use separate folders for fiches and reference documents.')
            from private_library import load_reference_folder
            corpus = load_reference_folder(args.references)
            print('Private reference folder only; no public fallback.')
        else:
            corpus = checker.load_corpus(Path(__file__).resolve().with_name('corpus.jsonl'))
        rows = review_folder(args.folder, corpus, args.lang)
        write_csv(rows, args.csv)
        args.html.write_text(render_html(rows), encoding='utf-8')
    except (InputError, OSError) as exc:
        ap.exit(2, f'Batch error: {exc}\n')
    print(f'{len(rows)} documents: {sum(r[2] == "Flagged" for r in rows)} flagged; '
          f'{sum(r[2] == "Not checked" for r in rows)} not checked.')
    print(f'HTML: {args.html}\nCSV: {args.csv}')


if __name__ == '__main__':
    main()
