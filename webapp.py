#!/usr/bin/env python3
"""claim-to-source web UI: a tiny local web app with optional PDF support.

  python webapp.py [--port 8765]

Open http://localhost:8765, paste an educational text, and get the same
color-coded, citation-backed verdicts the CLI produces. Nothing leaves the
machine: no network calls, no tracking, no external services.
"""
import argparse
import html as html_mod
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import checker
from document_input import InputError, MAX_BYTES, MAX_CHARS, read_document

FORM = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>claim-to-source</title>
<style>__CSS__
  textarea { width: 100%; min-height: 12rem; font: 1rem/1.5 monospace; padding: 0.8rem;
             border: 1px solid #d0d7de; border-radius: 8px; box-sizing: border-box; }
  button { margin-top: 0.8rem; padding: 0.6rem 1.4rem; font-size: 1rem; font-weight: 600;
           background: #1f883d; color: #fff; border: 0; border-radius: 8px; cursor: pointer; }
  form { display: grid; gap: .6rem; margin: 1.2rem 0; }
  form button { justify-self: start; }
  .pdf-input { border-radius: 10px; padding: 16px; border: 2px dashed #9eb5d1; background: #f2f7fd; }
  .pdf-input input { width: 100%; margin: .7rem 0 .25rem; }
  .hint { color: #6e7781; font-size: 0.85rem; }
</style></head><body>
<h1>claim-to-source</h1>
<p>Find source passages and flag possible inconsistencies in English, French, or German teaching text. Review every result against the original guideline. Not for patient care.</p>
<p>__NDOCS__ entries from __NSRC__ source documents. Try: <a href="/?example=en">English</a> · <a href="/?example=fr">French</a> · <a href="/?example=de">German</a></p>
<form method="post" action="/check">
  <label for="text">Teaching text</label>
  <textarea id="text" name="text" maxlength="16000" required>__SAMPLE__</textarea>
  <label>Source language <select name="lang"><option value="auto">Auto-detect</option><option value="en">English</option><option value="fr">French</option><option value="de">German</option></select></label>
  <button type="submit">Check pasted text</button>
  __CROSS_BUTTON__
  <p class="hint">Examples contain intentional errors. Lines starting with # are skipped.</p>
</form>
<form class="pdf-input" method="post" action="/pdf" enctype="multipart/form-data">
  <label for="pdf"><strong>Import a PDF fiche</strong></label>
  <input id="pdf" type="file" name="pdf" accept=".pdf,application/pdf" required aria-describedby="pdf-note">
  <span id="pdf-note" class="hint">Drop a file onto the picker where supported, or choose a PDF with selectable text. Up to 5 MiB and 30 pages. No OCR.</span>
  <button type="submit">Check PDF</button>
</form>
<p class="hint">__SCOPE__</p>
<p class="hint">For a folder of fiches, run <code>python batch.py path-to-folder</code> for an HTML queue and CSV export.</p>
<footer>Runs locally. Imported files are processed in memory and not sent to an external service. Opening citation links requires internet access.</footer>
</body></html>"""

RESULT_PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>claim-to-source results</title>
<style>__CSS__</style></head><body>
<h1>Claim-to-source report</h1>
<p>__INPUT__ &middot; __N__ sentences checked against __CORPUS__. <a href="/">&larr; check another text</a></p>
__LANG__
__PILLS__
__CARDS__
<footer>Review all results against the original source. Suggested wording is a source summary, not a clinical instruction, and is never applied to your text.</footer>
</body></html>"""


def make_handler(corpus, samples, private=False, allow_cross=True):
    n_docs = len(corpus)
    n_src = len({c["source"] for c in corpus})

    class Handler(BaseHTTPRequestHandler):
        timeout = 15
        def _send(self, body, status=200):
            data = body.encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Security-Policy", "default-src 'none'; style-src 'unsafe-inline'; form-action 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            route = urlsplit(self.path)
            if route.path != "/":
                self.send_error(404)
                return
            example = parse_qs(route.query).get("example", ["fr"])[0]
            sample_text = samples.get(example, samples["fr"])
            page = (FORM.replace("__CSS__", checker.PAGE_CSS)
                        .replace("__NDOCS__", str(n_docs))
                        .replace("__NSRC__", str(n_src))
                        .replace("__CROSS_BUTTON__", '<button type="submit" formaction="/cross">Compare FR / DE / EN sources</button>' if allow_cross else '')
                        .replace("__SCOPE__", 'Private reference folder only. No public fallback. Reports may display private excerpts.' if private else 'Cross-language preview compares numeric bounds for adult CPR rate and depth only.')
                        .replace("__SAMPLE__", html_mod.escape(sample_text)))
            self._send(page)

        def do_POST(self):
            if self.path not in ("/check", "/pdf", "/cross") or (self.path == "/cross" and not allow_cross):
                self.send_error(404)
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                limit = MAX_BYTES + 8192 if self.path == "/pdf" else 200_000
                if not 0 < length <= limit:
                    raise InputError("The input is empty or exceeds the upload size limit.")
                content_type = self.headers.get("Content-Type", "")
                if self.path == "/pdf":
                    if not content_type.lower().startswith("multipart/form-data;") or len(content_type) > 1024:
                        raise InputError("Choose a PDF with the file picker.")
                    wire = self.rfile.read(length)
                    msg = BytesParser(policy=policy.default).parsebytes(
                        b"Content-Type: " + content_type.encode("ascii") + b"\r\n\r\n" + wire)
                    parts = list(msg.iter_parts())
                    if len(parts) != 1 or parts[0].get_param("name", header="content-disposition") != "pdf":
                        raise InputError("Choose one PDF file.")
                    name = parts[0].get_filename() or ""
                    if Path(name).suffix.lower() != ".pdf":
                        raise InputError("Select a file ending in .pdf.")
                    text = read_document(name, parts[0].get_payload(decode=True) or b"")
                    lang, label = "auto", "PDF: " + Path(name.replace("\\", "/")).name
                else:
                    form = parse_qs(self.rfile.read(length).decode("utf-8"), max_num_fields=4)
                    text = form.get("text", [""])[0]
                    lang = form.get("lang", ["auto"])[0]
                    label = "Pasted text"
                    if lang not in ("auto", "en", "fr", "de") or len(text) > MAX_CHARS:
                        raise InputError("Invalid language or text exceeds 16,000 characters.")
                if self.path == "/cross":
                    if not checker.split_sentences(text):
                        raise InputError("No checkable sentences found.")
                    from cross_language import render
                    self._send(render(text, corpus))
                    return
                results, meta = checker.run_check(text, corpus, language=lang)
                if not results:
                    raise InputError("No checkable sentences found.")
            except ValueError as exc:
                message = str(exc) if isinstance(exc, InputError) else "Unable to read the submission."
                self._send(f"<meta charset='utf-8'><p>{html_mod.escape(message)}</p><p><a href='/'>Try again</a></p>", status=400)
                return
            page = (RESULT_PAGE.replace("__CSS__", checker.PAGE_CSS)
                               .replace("__N__", str(len(results)))
                               .replace("__CORPUS__", "your private reference folder only" if private else "the local guideline corpus")
                               .replace("__LANG__", checker.lang_banner(meta))
                               .replace("__PILLS__", checker.summary_pills(results))
                               .replace("__CARDS__", checker.render_cards(results))
                               .replace("__INPUT__", html_mod.escape(label), 1))
            self._send(page)

        def log_message(self, *args):
            pass

    return Handler


def main():
    ap = argparse.ArgumentParser(description="Local web UI for claim-to-source.")
    ap.add_argument("--port", type=int, default=8765)
    sources = ap.add_mutually_exclusive_group()
    sources.add_argument("--corpus", default=None)
    sources.add_argument("--references", type=Path, help="Load only this private reference folder.")
    args = ap.parse_args()

    root = Path(__file__).resolve().parent
    if args.references:
        from private_library import load_reference_folder
        try:
            corpus = load_reference_folder(args.references)
        except (InputError, OSError) as exc:
            ap.exit(2, f"Private library error: {exc}\n")
    else:
        corpus = checker.load_corpus(args.corpus or root / "corpus.jsonl")
    samples = {lang: (root / "examples" / name).read_text(encoding="utf-8") for lang, name in
               {"en": "sample_fiche.txt", "fr": "sample_fiche_fr.txt", "de": "sample_fiche_de.txt"}.items()}

    server = HTTPServer(("127.0.0.1", args.port), make_handler(corpus, samples, private=bool(args.references),
                                                                  allow_cross=not (args.references or args.corpus)))
    print(f"claim-to-source web UI on http://localhost:{args.port} (Ctrl+C to stop)")
    server.serve_forever()


if __name__ == "__main__":
    main()
