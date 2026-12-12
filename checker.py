#!/usr/bin/env python3
"""claim-to-source: check clinical education text against guideline sources,
sentence by sentence, with citations.

A deliberately small, transparent, deterministic baseline. It detects the
input language (EN/FR/DE) and checks against that language's guidelines
first, splits the text into sentences, retrieves the closest guideline
statements from a local corpus with TF-IDF cosine similarity (unigrams +
bigrams, no external services, no API keys), and labels each sentence:

  SOURCE MATCH       close text match; does not establish clinical agreement
  POSSIBLE CONFLICT  a numeric or polarity heuristic flagged a difference
  REVIEW             partial match or cross-language lead
  NO MATCH           no close source match in this small corpus

Conflict cards show candidate source wording for human review. No rewrite.

It is not a medical device and not a clinical decision tool. It is a
verification aid for educators and reviewers: every verdict comes with the
guideline citation so a human can confirm it.

Usage:
  python checker.py examples/sample_fiche.txt
  python checker.py examples/sample_fiche.txt --html report.html --json report.json
"""
import argparse
import html as html_mod
import json
import math
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from urllib.parse import urlsplit

# --------------------------------------------------------------------------
# Text handling

WORD = re.compile(r"[a-z0-9]+(?:[.\-/][a-z0-9]+)*")
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9\"'\u201c])")

SUPPORTED = "SOURCE MATCH"
CONFLICT = "POSSIBLE CONFLICT"
REVIEW = "REVIEW"
NO_SOURCE = "NO MATCH"

# Thresholds are intentionally conservative: when in doubt, send to a human.
THRESH_SUPPORTED = 0.45
THRESH_CONFLICT = 0.30  # strong-enough topical match + a detected contradiction
THRESH_REVIEW = 0.22


def _fold(text):
    """Lowercase and strip accents so 'fréquence' and 'frequence', or
    'kristalloide' and 'kristalloïde', tokenize alike. German ß -> ss."""
    text = text.lower().replace("ß", "ss")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c))


def tokenize(text):
    words = WORD.findall(_fold(text))
    return words + [f"{a}_{b}" for a, b in zip(words, words[1:])]


# --------------------------------------------------------------------------
# Language detection (deterministic stopword heuristic) and language-first
# routing: a French fiche is checked against the French guidelines first,
# with an explicit fallback note when no same-language source covers a claim.

STOPWORDS = {
    "en": {"the", "a", "an", "and", "is", "are", "in", "of", "to", "for", "with", "not", "on", "by", "or", "this", "that", "be", "from", "as", "if", "at", "should", "per", "every", "during"},
    "fr": {"le", "la", "les", "des", "une", "un", "de", "du", "et", "est", "dans", "pour", "que", "sur", "avec", "pas", "au", "aux", "ce", "cette", "sont", "par", "plus", "ne", "se", "en", "chez", "ou"},
    "de": {"der", "die", "das", "den", "dem", "ein", "eine", "und", "ist", "im", "in", "mit", "nicht", "auf", "fur", "von", "zu", "werden", "bei", "auch", "sie", "er", "wir", "des", "zur", "vom", "oder", "soll"},
}
LANG_NAMES = {"en": "English", "fr": "French", "de": "German"}


def detect_language(text):
    words = WORD.findall(_fold(text))
    scores = {lang: sum(1 for w in words if w in sw) for lang, sw in STOPWORDS.items()}
    ranked = sorted(scores, key=scores.get, reverse=True)
    return ranked[0] if scores[ranked[0]] >= 2 and scores[ranked[0]] > scores[ranked[1]] else "und"


def split_sentences(text):
    """Split input into sentences. Lines starting with '#' are headings or
    comments and are skipped. List markers ('1.', '-') are stripped."""
    sentences = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"^(\d+[.)]|[-*])\s+", "", line)
        for sent in SENT_SPLIT.split(line):
            sent = sent.strip()
            if sent and WORD.search(sent):
                sentences.append(sent)
    return sentences

# --------------------------------------------------------------------------
# Quantity extraction with unit normalization
#
# Every quantity becomes an interval [lo, hi] in a base unit for its
# dimension (cm, mg, mL, mm Hg, mmol/L, J, minutes, per-minute rate, %).
# Comparators become bounds: "at least 5" -> [5, inf], "within 3 h" ->
# [0, 180 min], a plain value -> a narrow interval around it.
# A claim's numbers are consistent with a source when every claim interval
# of a shared dimension fits inside some source interval of that dimension.

INF = math.inf

UNIT_MAP = {
    # dimension, factor to base unit
    "inch": ("length", 2.54), "inches": ("length", 2.54), "in": ("length", 2.54),
    "cm": ("length", 1.0), "centimeter": ("length", 1.0), "centimeters": ("length", 1.0),
    "mm": ("length", 0.1),
    "mg": ("mass", 1.0), "milligram": ("mass", 1.0), "milligrams": ("mass", 1.0),
    "g": ("mass", 1000.0), "gram": ("mass", 1000.0), "grams": ("mass", 1000.0),
    "mcg": ("mass", 0.001), "microgram": ("mass", 0.001), "micrograms": ("mass", 0.001),
    "ml": ("volume", 1.0), "milliliter": ("volume", 1.0), "milliliters": ("volume", 1.0),
    "l": ("volume", 1000.0), "liter": ("volume", 1000.0), "liters": ("volume", 1000.0),
    "mmhg": ("pressure", 1.0), "torr": ("pressure", 1.0),
    "mmol/l": ("concentration", 1.0), "mmol": ("concentration", 1.0),
    "j": ("energy", 1.0), "joule": ("energy", 1.0), "joules": ("energy", 1.0),
    "%": ("percent", 1.0), "percent": ("percent", 1.0),
    "mg/kg": ("dose_per_kg", 1.0),
    "ml/kg": ("volume_per_kg", 1.0),
    "h": ("time", 60.0), "hr": ("time", 60.0), "hrs": ("time", 60.0),
    "stunde": ("time", 60.0), "stunden": ("time", 60.0),
    "seconde": ("time", 1 / 60.0), "secondes": ("time", 1 / 60.0),
    "hour": ("time", 60.0), "hours": ("time", 60.0),
    "min": ("time", 1.0), "minute": ("time", 1.0), "minutes": ("time", 1.0),
    "s": ("time", 1 / 60.0), "sec": ("time", 1 / 60.0), "second": ("time", 1 / 60.0), "seconds": ("time", 1 / 60.0),
}

NUM = r"(\d+(?:\.\d+)?)"
RATE_EVERY = re.compile(r"(\d+)\s+breaths?\s+every\s+" + NUM + r"\s*(?:s(?:ec(?:ond)?s?)?)", re.I)
RATE_PER_MIN = re.compile(NUM + r"(?:\s*(?:-|–|to)\s*" + NUM + r")?\s*(?:breaths?|compressions?)?\s*(?:per\s+min(?:ute)?|/\s*min|min\s*[-−]?\s*1)", re.I)
QUANTITY = re.compile(
    r"(?P<cmp>at least|at most|not more than|no more than|up to|a minimum of|a maximum of|"
    r"minimum|maximum|within|over|under|innerhalb von|mindestens|maximal|au moins|pas plus de|>=?|<=?|>)?\s*"
    r"(?P<a>\d+(?:\.\d+)?)\s*(?:\(?\s*(?P<b>\d+(?:\.\d+)?)\s*(?P<u2>[a-z/%]+)\s*\)?)?"
    r"(?:\s*(?:-|–|to)\s*(?P<c>\d+(?:\.\d+)?))?\s*(?P<unit>mm\s*hg|mmol\s*/\s*l|m?l\s*/\s*kg|mg\s*/\s*kg|[a-z%]+)?"
    r"(?:\s*(?P<cmp2>or higher|or greater|or more|or lower|or less))?",
    re.I,
)
COMPARATORS_LOW = {"at least", "minimum", "a minimum of", ">=", ">", "over", "above", "mindestens", "au moins"}
COMPARATORS_HIGH = {"at most", "not more than", "no more than", "up to", "maximum", "a maximum of", "<=", "<", "under", "within", "below", "innerhalb von", "maximal", "pas plus de"}
COMPARATORS2_LOW = {"or higher", "or greater", "or more"}
COMPARATORS2_HIGH = {"or lower", "or less"}


def _interval(cmp_word, cmp2_word, lo, hi):
    cmp_word = (cmp_word or "").lower()
    cmp2_word = (cmp2_word or "").lower()
    if cmp_word in COMPARATORS_LOW or cmp2_word in COMPARATORS2_LOW:
        return (lo, INF)
    if cmp_word in COMPARATORS_HIGH or cmp2_word in COMPARATORS2_HIGH:
        return (0.0, hi)
    return (lo, hi)


def quantities(text):
    """Extract normalized (dimension, lo, hi) intervals from a text."""
    found = []
    for m in RATE_EVERY.finditer(text):
        n_breaths, seconds = float(m.group(1)), float(m.group(2))
        if seconds:
            found.append(("rate_per_min", 60.0 * n_breaths / seconds, 60.0 * n_breaths / seconds))
    for m in RATE_PER_MIN.finditer(text):
        a, b = float(m.group(1)), m.group(2)
        found.append(("rate_per_min", float(a), float(b) if b else float(a)))
    for m in QUANTITY.finditer(text):
        unit_raw = (m.group("unit") or "").lower().replace(" ", "")
        a = m.group("a")
        if a is None or unit_raw not in UNIT_MAP:
            continue
        dim, factor = UNIT_MAP[unit_raw]
        lo = hi = float(a)
        if m.group("c"):  # explicit range a-c
            hi = float(m.group("c"))
        iv = _interval(m.group("cmp"), m.group("cmp2"), lo * factor, hi * factor)
        # skip quantities already captured as rates
        if dim == "time" and any(abs(iv[0] - r[1]) < 0.01 and r[0] == "rate_per_min" for r in found):
            continue
        found.append((dim, iv[0], iv[1]))
    # bare numbers as a fallback dimension, so "after 5 defibrillation attempts"
    # can be checked against "after 3 defibrillation attempts" even with no unit.
    for m in re.finditer(r"\d+(?:\.\d+)?", text):
        v = float(m.group(0))
        found.append(("count", v, v))
    # deduplicate
    seen, out = set(), []
    for q in found:
        key = (q[0], round(q[1], 4), round(q[2], 4) if q[2] != INF else INF)
        if key not in seen:
            seen.add(key)
            out.append(q)
    return out


def _eq(a, b):
    """Two bound values agree within a 2% relative tolerance."""
    return abs(a - b) <= 0.02 * max(abs(a), abs(b), 1.0)


def _consistent(lo, hi, s_lo, s_hi):
    """Is the claim interval [lo,hi] consistent with the source [s_lo,s_hi]?

    A threshold claim (at least / at most) must match the guideline's own
    threshold or fall inside its bounded range: teaching "at least 7.5 cm"
    contradicts a guideline that says "at least 5 cm". A bounded claim must
    fit inside, or equal, the source's bounds.
    """
    tol = 0.005 * max(abs(s_lo), abs(s_hi) if s_hi != INF else abs(s_lo), 1.0)
    if hi == INF:  # claim: at least lo
        if s_hi == INF:
            return _eq(lo, s_lo)
        return _eq(lo, s_lo)  # bounded source: claim must restate its lower threshold
    if lo == 0.0:  # claim: at most hi
        if s_lo == 0.0:
            return _eq(hi, s_hi) if s_hi != INF else False
        return _eq(hi, s_hi)
    if s_hi == INF:
        return lo >= s_lo - tol or _eq(lo, s_lo)
    return (lo >= s_lo - tol and hi <= s_hi + tol) or (_eq(lo, s_lo) and _eq(hi, s_hi))


def numeric_mismatch(claim_text, source_text):
    """Return a human-readable mismatch description, or None."""
    claim_q, src_q = quantities(claim_text), quantities(source_text)
    if not claim_q or not src_q:
        return None
    src_dims = {d for d, _, _ in src_q}
    problems = []
    for dim, lo, hi in claim_q:
        if dim == "count":
            continue  # handled below, only when nothing else disagrees
        if dim not in src_dims:
            continue  # no basis to judge this dimension
        same_dim = [(s_lo, s_hi) for d, s_lo, s_hi in src_q if d == dim]
        if not any(_consistent(lo, hi, s_lo, s_hi) for s_lo, s_hi in same_dim):
            problems.append((dim, (lo, hi), same_dim))
    if not problems and {d for d, _, _ in claim_q} == {"count"}:
        # no units anywhere: compare bare numbers
        src_counts = [v for d, v, _ in src_q if d == "count"]
        for d, lo, hi in claim_q:
            if src_counts and not any(_eq(lo, s) for s in src_counts):
                problems.append(("count", (lo, hi), [(s, s) for s in src_counts]))
                break
    if not problems:
        return None
    parts = []
    for dim, (lo, hi), cands in problems:
        u = BASE_UNIT.get(dim, "")
        parts.append(f"{dim}: claim {fmt_interval(lo, hi)}{(' ' + u) if u else ''} vs guideline {', '.join(fmt_interval(a, b) + ((' ' + u) if u else '') for a, b in cands)}")
    return "; ".join(parts)

BASE_UNIT = {"length": "cm", "mass": "mg", "volume": "mL", "pressure": "mm Hg",
             "concentration": "mmol/L", "energy": "J", "time": "min",
             "rate_per_min": "/min", "percent": "%", "dose_per_kg": "mg/kg", "volume_per_kg": "mL/kg"}


def fmt_interval(lo, hi):
    unit = ""
    def f(v):
        return f"{v:g}"
    if lo == 0.0 and hi == INF:
        body = "any value"
    elif hi == INF:
        body = f">= {f(lo)}"
    elif lo == 0.0:
        body = f"<= {f(hi)}"
    elif abs(hi - lo) < 1e-9:
        body = f(lo)
    else:
        body = f"{f(lo)}-{f(hi)}"
    return body + (" " + unit if unit else "")

# --------------------------------------------------------------------------
# Polarity: does the source advise AGAINST what the claim asserts?

STRONG_NEG = re.compile(
    r"\b(not\s+recommended|recommend\w*\s+against|suggest\w*\s+against|against\s+using|"
    r"should\s+not\s+be\s+used|should\s+not|avoid|no\s+longer\s+recommended|contraindicated)\b",
    re.I,
)


def polarity(text):
    return "neg" if STRONG_NEG.search(text) else "pos"

# --------------------------------------------------------------------------
# TF-IDF retrieval


def build_index(corpus_texts):
    doc_tokens = [tokenize(t) for t in corpus_texts]
    df = Counter()
    for tokens in doc_tokens:
        df.update(set(tokens))
    n = len(doc_tokens)
    idf = {tok: math.log(1 + n / (1 + count)) for tok, count in df.items()}

    def vectorize(tokens):
        tf = Counter(tokens)
        vec, norm = {}, 0.0
        for tok, count in tf.items():
            w = (1 + math.log(count)) * idf.get(tok, 0.0)
            if w:
                vec[tok] = w
                norm += w * w
        return vec, math.sqrt(norm)

    doc_vectors = [vectorize(tokens) for tokens in doc_tokens]
    return idf, doc_vectors, vectorize


def cosine(a, norm_a, b, norm_b):
    if not norm_a or not norm_b:
        return 0.0
    small, big = (a, b) if len(a) <= len(b) else (b, a)
    dot = sum(w * big.get(tok, 0.0) for tok, w in small.items())
    return dot / (norm_a * norm_b)

# --------------------------------------------------------------------------
# Checking


def check_sentence(sentence, corpus, doc_vectors, vectorize):
    vec, norm = vectorize(tokenize(sentence))
    scored = sorted(
        ((cosine(vec, norm, dv, dn), i) for i, (dv, dn) in enumerate(doc_vectors)),
        reverse=True,
    )
    best_sim, best_i = scored[0]
    best_text = corpus[best_i]["text"]

    reasons = []
    conflict = False
    mismatch = None
    polarity_hit = False
    if best_sim >= THRESH_CONFLICT:
        mismatch = numeric_mismatch(sentence, best_text)
        if mismatch:
            conflict = True
            reasons.append(f"possible numeric difference ({mismatch})")
        if polarity(sentence) != polarity(best_text):
            polarity_hit = True
            conflict = True
            reasons.append("possible difference in recommendation polarity")

    if conflict:
        verdict = CONFLICT
    elif best_sim >= THRESH_SUPPORTED:
        verdict = SUPPORTED
    elif best_sim >= THRESH_REVIEW:
        verdict = REVIEW
        reasons.append("only a partial match; a human must confirm")
    else:
        verdict = NO_SOURCE
        reasons.append("no close match in this corpus")

    suggestion = None
    if conflict and corpus[best_i].get("local"):
        suggestion = f"Local reference wording for review: {best_text}"
    elif conflict:
        prefix = {
            "fr": "Piste de correction à vérifier (résumé de la source) :",
            "de": "Korrekturhinweis zur Prüfung (Zusammenfassung der Quelle):",
            "en": "Suggested correction for review (source summary):",
        }.get(corpus[best_i].get("lang", "en"))
        if prefix:
            suggestion = f"{prefix} {best_text}"

    matches = [
        {"similarity": round(sim, 3), **{k: corpus[i].get(k, "en") if k == "lang" else corpus[i][k]
         for k in ("id", "source", "citation", "url", "text", "lang")}}
        for sim, i in scored[:2]
        if sim >= THRESH_REVIEW
    ]
    return {"sentence": sentence, "verdict": verdict, "reasons": reasons,
            "suggestion": suggestion, "best_sim": round(best_sim, 3), "matches": matches}

# --------------------------------------------------------------------------
# Output

ANSI = {SUPPORTED: "\033[32m", CONFLICT: "\033[31m", REVIEW: "\033[33m", NO_SOURCE: "\033[90m"}
RESET = "\033[0m"


def print_console(results, meta=None, use_color=True):
    counts = Counter(r["verdict"] for r in results)
    print("\n=== Claim-to-source report ===")
    if meta:
        print(language_summary(meta))
    print()
    for i, r in enumerate(results, 1):
        label = f"[{r['verdict']}]"
        if use_color:
            label = f"{ANSI[r['verdict']]}{label}{RESET}"
        print(f"{i:>2}. {label} {r['sentence']}")
        for m in r["matches"][:2]:
            print(f"      sim {m['similarity']:.3f}  {m['source']} ({m['id']})")
            print(f"      -> {m['text'][:150]}")
        for reason in r["reasons"]:
            print(f"      !! {reason}")
        if r.get("corpus_note"):
            print(f"      note: {r['corpus_note']}")
        if r.get("suggestion"):
            print(f"      fix: {r['suggestion']}")
    total = len(results)
    print("\nSummary: " + ", ".join(f"{k}: {counts.get(k, 0)}" for k in (SUPPORTED, CONFLICT, REVIEW, NO_SOURCE)) + f"  (total {total})")
    print("Educational prototype only. Review all results against the original source; not for patient care.")


COLORS = {SUPPORTED: "#1a7f37", CONFLICT: "#cf222e", REVIEW: "#bf8700", NO_SOURCE: "#6e7781"}
BG = {SUPPORTED: "#dafbe1", CONFLICT: "#ffebe9", REVIEW: "#fff8c5", NO_SOURCE: "#f6f8fa"}

PAGE_CSS = """
  body { font-family: -apple-system, Segoe UI, Helvetica, Arial, sans-serif; max-width: 900px; margin: 2rem auto; padding: 0 1rem; color: #1f2328; }
  h1 { font-size: 1.4rem; }
  .summary { display: flex; gap: 0.75rem; flex-wrap: wrap; margin: 1rem 0 1.5rem; }
  .pill { border-radius: 999px; padding: 0.3rem 0.9rem; font-weight: 600; font-size: 0.9rem; }
  .card { border: 1px solid #d0d7de; border-left: 6px solid; border-radius: 8px; padding: 0.9rem 1.1rem; margin-bottom: 1rem; }
  .verdict { font-weight: 700; letter-spacing: 0.02em; }
  .claim { margin: 0.35rem 0 0.6rem; font-size: 1.02rem; }
  .match { background: #ffffffcc; border: 1px solid #d0d7de; border-radius: 6px; padding: 0.5rem 0.7rem; margin-top: 0.45rem; font-size: 0.88rem; }
  .sim { float: right; color: #6e7781; font-size: 0.8rem; }
  .cid, .src-text { color: #57606a; }
  .flag { color: #cf222e; font-weight: 600; font-size: 0.9rem; margin: 0.2rem 0; }
  .note { color: #57606a; font-style: italic; font-size: 0.85rem; margin: 0.2rem 0; }
  .suggestion { background: #fff; border: 1px dashed #cf222e; border-radius: 6px; color: #1f2328;
                padding: 0.45rem 0.7rem; margin: 0.4rem 0; font-size: 0.9rem; }
  .langbar { background: #ddf4ff; border: 1px solid #54aeff; border-radius: 8px; padding: 0.5rem 0.9rem;
             color: #0969da; font-size: 0.92rem; margin-bottom: 1rem; }
  a { color: #0969da; font-size: 0.82rem; word-break: break-all; }
  footer { color: #6e7781; font-size: 0.8rem; margin: 2rem 0; }
"""


def safe_url(url):
    try:
        parsed = urlsplit(url)
        return url if parsed.scheme == "https" and parsed.hostname else "#"
    except ValueError:
        return "#"


def render_cards(results):
    cards = []
    for i, r in enumerate(results, 1):
        v = r["verdict"]
        match_html = ""
        for m in r["matches"][:2]:
            citation = html_mod.escape(m["citation"] or m["url"])
            if safe_url(m["url"]) != "#":
                citation = f'<a href="{html_mod.escape(safe_url(m["url"]))}">{citation}</a>'
            match_html += f"""
        <div class="match">
          <span class="sim">similarity {m['similarity']:.3f}</span>
          <strong>{html_mod.escape(m['source'])}</strong> <span class="cid">({html_mod.escape(m['id'])})</span><br>
          <span class="src-text">{html_mod.escape(m['text'])}</span><br>
          {citation}
        </div>"""
        flags = "".join(f'<div class="flag">{html_mod.escape(x)}</div>' for x in r["reasons"] if v == CONFLICT)
        if r.get("corpus_note"):
            flags += f'<div class="note">{html_mod.escape(r["corpus_note"])}</div>'
        sugg = f'<div class="suggestion">{html_mod.escape(r["suggestion"])}</div>' if r.get("suggestion") else ""
        cards.append(f"""
    <div class="card" style="border-left-color:{COLORS[v]}; background:{BG[v]}">
      <div class="verdict" style="color:{COLORS[v]}">{i}. {v}</div>
      <div class="claim">{html_mod.escape(r['sentence'])}</div>
      {flags}
      {sugg}
      {match_html}
    </div>""")
    return "".join(cards)


def summary_pills(results):
    counts = Counter(r["verdict"] for r in results)
    return f"""
<div class="summary">
  <span class="pill" style="background:#dafbe1;color:#1a7f37">SOURCE MATCH: {counts.get(SUPPORTED,0)}</span>
  <span class="pill" style="background:#ffebe9;color:#cf222e">POSSIBLE CONFLICT: {counts.get(CONFLICT,0)}</span>
  <span class="pill" style="background:#fff8c5;color:#bf8700">REVIEW: {counts.get(REVIEW,0)}</span>
  <span class="pill" style="background:#f6f8fa;color:#6e7781">NO MATCH: {counts.get(NO_SOURCE,0)}</span>
</div>"""


def language_summary(meta):
    detected = meta["detected"]
    selected = meta["lang"]
    head = f"Detected language: {LANG_NAMES.get(detected, 'uncertain')}"
    if detected != selected and selected != "und":
        head += f" / selected: {LANG_NAMES[selected]}"
    if selected == "und":
        return head + " / all source matches are review leads only."
    return (head + f" / {LANG_NAMES[selected]} sources first ({meta['n_lang']} of {meta['n_corpus']} entries). "
            f"Broader search: {meta['n_fallback']} sentence(s).")


def lang_banner(meta):
    return f'<div class="langbar">{html_mod.escape(language_summary(meta))}</div>' if meta else ""


def write_html(results, path, input_name, meta=None):
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Claim-to-source report - {html_mod.escape(input_name)}</title>
<style>{PAGE_CSS}</style></head><body>
<h1>Claim-to-source report</h1>
<p>Input: <code>{html_mod.escape(input_name)}</code> &middot; {len(results)} sentences checked against the local guideline corpus.</p>
{lang_banner(meta)}
{summary_pills(results)}
{render_cards(results)}
<footer>Generated by claim-to-source, a deterministic TF-IDF retrieval baseline with unit-normalized numeric comparison, polarity checks and language-first routing. Review all results against the original source. Suggestions are corpus summaries and never rewrite your text. Not for patient care.</footer>
</body></html>"""
    Path(path).write_text(page, encoding="utf-8")

# --------------------------------------------------------------------------


def load_corpus(corpus_path):
    corpus = [json.loads(line) for line in Path(corpus_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    if not corpus:
        raise SystemExit("Corpus is empty.")
    return corpus


def _check_with_corpus(sentences, corpus):
    _, doc_vectors, vectorize = build_index([c["text"] for c in corpus])
    return [check_sentence(s, corpus, doc_vectors, vectorize) for s in sentences]


def run_check(text, corpus, language="auto"):
    """Search same-language sources first; other languages can only provide review leads."""
    sentences = split_sentences(text)
    detected = detect_language(" ".join(sentences))
    lang = detected if language == "auto" else language
    same = [record for record in corpus if record.get("lang", "en") == lang]
    others = [record for record in corpus if record.get("lang", "en") != lang]
    meta = {"detected": detected, "lang": lang, "n_corpus": len(corpus),
            "n_lang": len(same), "n_fallback": 0}
    local = _check_with_corpus(sentences, same) if same else [None] * len(sentences)
    missing = [i for i, item in enumerate(local) if item is None or item["verdict"] == NO_SOURCE]
    if others and missing:
        meta["n_fallback"] = len(missing)
        for i, item in zip(missing, _check_with_corpus([sentences[i] for i in missing], others)):
            item["suggestion"] = None
            item["reasons"] = []
            if item["verdict"] != NO_SOURCE:
                item["verdict"] = REVIEW
                item["corpus_note"] = "Broader-search lead only. No translation or equivalence check was performed."
            else:
                item["corpus_note"] = "Broader search found no close match."
            local[i] = item
    return local, meta


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check clinical education text against guideline sources, sentence by sentence.")
    ap.add_argument("input", help="UTF-8 text file or text-based PDF with the educational content to check.")
    ap.add_argument("--lang", choices=("auto", "en", "fr", "de"), default="auto")
    source_group = ap.add_mutually_exclusive_group()
    source_group.add_argument("--corpus", default=None, help="Path to corpus.jsonl (default: next to checker.py).")
    source_group.add_argument("--references", type=Path, help="Use this private reference folder instead of public sources.")
    ap.add_argument("--html", metavar="REPORT.html", help="Write an HTML report.")
    ap.add_argument("--json", dest="json_out", metavar="REPORT.json", help="Write machine-readable results.")
    args = ap.parse_args(argv)

    root = Path(__file__).resolve().parent
    corpus_path = Path(args.corpus) if args.corpus else root / "corpus.jsonl"
    if not args.references and not corpus_path.exists():
        print(f"Corpus not found at {corpus_path}. Run `python ingest.py` first.", file=sys.stderr)
        return 2
    from document_input import InputError, read_path
    try:
        if args.references:
            from private_library import load_reference_folder
            corpus = load_reference_folder(args.references)
            print("Private reference folder only. HTML/JSON exports may contain excerpts.")
        else:
            corpus = load_corpus(corpus_path)
        text = read_path(Path(args.input))
    except (InputError, OSError) as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    results, meta = run_check(text, corpus, args.lang)
    if not results:
        print("No sentences found in the input.", file=sys.stderr)
        return 2

    print_console(results, meta, use_color=sys.stdout.isatty())
    if args.html:
        write_html(results, args.html, Path(args.input).name, meta)
        print(f"\nHTML report written to {args.html}")
    if args.json_out:
        Path(args.json_out).write_text(json.dumps({"language": meta, "results": results}, ensure_ascii=False, indent=2), encoding="utf-8")
        print(f"JSON results written to {args.json_out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
