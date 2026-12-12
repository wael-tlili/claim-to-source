"""Small cross-language numeric comparison for adult CPR teaching sentences.

Not a translation engine. A curated concept and explicit quantities are required.
"""
import argparse
import html
import re
from pathlib import Path

import checker
from document_input import InputError, read_path

LANGUAGES = ('fr', 'de', 'en')
TOPICS = {
    'adult-cpr-rate': ('Adult CPR compression rate', 'compressions/min', re.compile(r'\b(rythme|frequence|frequenz|rate)\b'),
                       re.compile(r'(\d+(?:[.,]\d+)?)(?:\s*(?:-|–|to|a|et|bis|und)\s*(\d+(?:[.,]\d+)?))?\s*(?:(?:(?:chest\s+)?compressions?|thoraxkompressionen|kompressionen)\s*)?(?:per|par|pro)\s+min(?:ute)?\b')),
    'adult-cpr-depth': ('Adult CPR compression depth', 'cm', re.compile(r'\b(profondeur|drucktiefe|depth)\b'),
                        re.compile(r'(\d+(?:[.,]\d+)?)(?:\s*(?:-|–|to|a|et|bis|und)\s*(\d+(?:[.,]\d+)?))?\s*cm\b')),
}
# Explicit parallel editions of the same guideline family, not country-specific advice.
SOURCE_IDS = {
    'adult-cpr-rate': ['ERC-2021-BLS-FR-03', 'ERC-2021-BLS-DE-03', 'ERC-2021-EXECUTIVE-SUMMARY-03'],
    'adult-cpr-depth': ['ERC-2021-BLS-FR-02', 'ERC-2021-BLS-DE-02', 'ERC-2021-EXECUTIVE-SUMMARY-02'],
}
CPR = re.compile(r'\b(cpr|rcp|thorax|thoracique\w*|chest compression\w*|herzdruckmassage|thoraxkompression\w*)\b')
ADULT = re.compile(r'\b(adult\w*|erwachsen\w*)\b')
EXCLUDED = re.compile(r'\b(pediatric\w*|paediatric\w*|pediatri\w*|enfant\w*|kind\w*|neonat\w*|infant\w*|nicht|never|not|jamais|sauf|except)\b')


def points(text, pattern):
    return [float(g.replace(',', '.')) for m in pattern.finditer(checker._fold(text)) for g in m.groups() if g]


def compare(text, corpus):
    index = {r['id']: r for r in corpus}
    results = []
    for sentence in checker.split_sentences(text):
        folded = checker._fold(sentence)
        topics = [key for key, (_, _, marker, _) in TOPICS.items() if marker.search(folded)]
        if len(topics) != 1 or not (CPR.search(folded) and ADULT.search(folded)) or EXCLUDED.search(folded) or re.search(r"\b(at least|at most|au moins|au plus|mindestens|maximal)\b", folded):
            results.append((sentence, 'Outside supported scope', []))
            continue
        topic = topics[0]
        name, unit, _, pattern = TOPICS[topic]
        values = points(sentence, pattern)
        leads = []
        for lang, key in zip(LANGUAGES, SOURCE_IDS[topic]):
            source = index.get(key)
            limits = points(source['text'], pattern) if source else []
            if not source or len(limits) != 2 or len(values) not in (1, 2):
                leads.append((lang, 'Not comparable', '', source))
                continue
            lo, hi = sorted(limits)
            label = ('Possible numeric discrepancy' if any(not lo <= v <= hi for v in values)
                     else 'Within cited numerical bounds')
            leads.append((lang, label, f'Input: {" to ".join(f"{v:g}" for v in values)} {unit} · source bounds: {lo:g} to {hi:g} {unit}', source))
        results.append((sentence, name, leads))
    return results


def render(text, corpus):
    esc = html.escape
    rows = []
    for sentence, topic, leads in compare(text, corpus):
        cards = []
        for lang, label, reason, src in leads:
            citation = (f'<p>{esc(src["text"])}</p><p><a href="{esc(checker.safe_url(src["url"]))}">{esc(src["source"])}</a></p>'
                        if src else '')
            css = 'flag' if label.startswith('Possible') else 'lead'
            cards.append(f'<div class="{css}"><h3>{esc(checker.LANG_NAMES[lang])}</h3><strong>{esc(label)}</strong><p>{esc(reason)}</p>{citation}</div>')
        rows.append(f'<article><h2>{esc(topic)}</h2><p class="claim">{esc(sentence)}</p>'
                    + ('<div class="grid">'+''.join(cards)+'</div>' if leads else '<p>No automatic cross-language comparison was made.</p>')+'</article>')
    return '''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Cross-language review | Claim-to-source</title><style>
body{margin:0;background:#eef3f8;color:#182838;font:16px/1.48 system-ui,sans-serif} main{max-width:1100px;margin:auto;padding:38px 20px} header,article{background:white;border:1px solid #d6e0eb;border-radius:14px;padding:20px;margin-bottom:18px} header{background:#142745;color:white} h1,h2,h3{margin-top:0} header p{margin:.5rem 0;color:#e5edf9} .grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(235px,1fr));gap:12px} .lead,.flag{padding:14px;border-radius:8px;background:#eff6fe;color:#142745} .flag{background:#fff0eb;border:1px solid #eaa391} h3,p{margin:.3rem 0 .75rem} a{color:#095894} .claim{font-size:1.06rem;font-weight:550}
</style></head><body><main><header><h1>Cross-language review</h1><p>Compare explicit numbers in French, German and English ERC source summaries.</p><p>Prototype scope: adult CPR compression rate and depth only. It does not translate text, validate translations, or decide which guideline applies.</p></header>''' + ''.join(rows) + '<footer>Human review required. Not for patient care.</footer></main></body></html>'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('input', type=Path)
    ap.add_argument('--html', type=Path, default=Path('cross-language-report.html'))
    args = ap.parse_args()
    try:
        text = read_path(args.input)
        corpus = checker.load_corpus(Path(__file__).resolve().with_name('corpus.jsonl'))
        if args.html.suffix.lower() != '.html':
            raise InputError('Choose an output path ending in .html.')
        args.html.write_text(render(text, corpus), encoding='utf-8')
    except (InputError, OSError) as exc:
        ap.exit(2, f'Cross-language input error: {exc}\n')
    print(f'Review report: {args.html}')


if __name__ == '__main__':
    main()
