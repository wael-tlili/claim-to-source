# Open Claim-to-Source Toolkit | Demo v5

A local prototype for reviewing clinical education material sentence by sentence. It retrieves passages from a small, cited guideline collection, flags possible differences, and shows source wording a reviewer can use to consider a correction. It does not decide whether a claim is clinically correct, and it never changes the input.

## Run the demo

Use Python 3.11 or newer for PDF support. Python 3.9 or newer still works for text-only use. There is no model or API key. Open a terminal in the extracted folder containing `webapp.py`. To enable PDF support, install the one direct dependency once (this install normally needs internet):

```sh
python -m pip install -r requirements.txt
```

Skip the install for text-only use. Checking text and PDFs runs offline.

```sh
python webapp.py
```

Open `http://127.0.0.1:8765`. Load an English, French, or German example, or paste plain text and click **Check pasted text**. To import a PDF, choose the file under **Import a PDF fiche** (or drop it onto the picker where the browser permits), then click **Check PDF**. The test examples are fictional and include deliberate errors. Use the language selector to override auto-detection. Opening citations in your browser requires internet access. This local server is for single-user demos; do not expose it to a network.

```sh
python checker.py examples/sample_fiche_fr.txt --html report.html --json report.json
python checker.py examples/fiche-fr-demo.pdf
python checker.py examples/sample_fiche_de.txt --lang de
python ingest.py
python -m unittest -v
```

`ingest.py` rebuilds the bundled index; there is no need to run it on first launch. On Windows, `py -3` can replace `python` if the Python launcher is installed. On systems with `python3` instead, use that command.

## Batch review

```sh
python batch.py examples --html batch-report.html --csv batch-report.csv
```

Replace `examples` with your own folder path (quote it if it has spaces). Batch checks up to 200 direct `.txt` or `.pdf` files per folder, not subfolders. Open `batch-report.html` in your browser, or open `batch-report.csv` in a spreadsheet. Counts show what the tool flagged in each fiche. Files that cannot be read are marked **Not checked** with a reason and no verdict counts. **No flags** means no issue was flagged by these rules, not that the fiche passed a clinical audit. Exports contain filenames and counts; keep sensitive filenames out of the reports.

The prototype only accepts UTF-8 text and PDFs with selectable text on every page. Limits per input: 5 MiB, 30 PDF pages, and 16,000 extracted characters. Scanned images, image-only pages, and encrypted PDFs are not supported. Columns, tables, formulas and line wrapping may extract out of reading order. Review the extracted sentences before using any flag. Use only files you trust and never enter patient information.

## Use your own references locally

Keep two separate folders: one for the fiches to review and another for source documents. Export copies from your platform before running the demo; it has no connection to your platform. On your own computer:

```sh
python webapp.py --references "path/to/reference-folder"
python checker.py examples/private_library_demo.txt --references demo-references
python batch.py "path/to/fiches-folder" --references "path/to/reference-folder"
```

The index is held in memory for that run and replaces the bundled public summaries. Restart the web app after changing sources. Files stay on your machine unless you choose to share them. HTML/JSON reports can contain private excerpts and filenames; batch exports list fiche names and counts. Do not distribute them by default. Limits: 1–100 top-level UTF-8 TXT or selectable-text PDF reference files, 2,000 text segments, and the same per-file limits as PDF import. If one reference cannot be read, indexing stops rather than silently skipping it. For a large library, start with a topic-specific export. The separate `demo-references/` folder is fictional and opt-in.

## Compare French, German, and English sources

In default public mode, paste a fiche and click **Compare FR / DE / EN sources**, or try:

```sh
python cross_language.py examples/cross_language_demo.txt
```

Open `cross-language-report.html`. This preview aligns two curated adult CPR concepts (compression rate and depth) across three ERC source collections. It compares explicit numbers for supported phrasing, with all three citations side by side. It does not translate, compare two versions of a fiche, or prove that a translation introduced an error. Even in range, a statement may omit an important qualification. Unsupported phrasing or topics are not checked. This preview uses only the bundled sources; it is disabled in the web app's private reference mode.

## Read the results

| Label | What it means |
| --- | --- |
| Source match | Close wording, with no difference flagged by the current rules. It is **not** a guarantee of agreement. |
| Possible conflict | A numeric or polarity rule flagged a difference. Check the original document, including population, conditions and scope. |
| Review | Partial match or a lead from a broader language search. |
| No match | No close match in this corpus. It does not mean no relevant guideline exists. |

For a possible conflict, the suggested correction shows the locally indexed source summary in its original language. It is a review aid, not a verbatim quote or an instruction to apply the change. The citation opens the original material.

## How language routing works

The tool uses common words to estimate the document's language, then searches the corresponding collection first. French includes HAS and a Belgian Resuscitation Council translation of ERC guidance. German includes an AWMF-registered S3 guideline and the German publication of ERC guidance. English covers AHA, ERC and SSC. Language is not the same as jurisdiction; the tool does not infer what jurisdiction applies to a reader. If there is no close match in that language, the other collections can provide review leads only. Short, mixed-language and out-of-scope input can be misidentified. There is no translation or cross-language verification.

## Scope and provenance

The local corpus contains 33 entries from eight public source documents, including dated editions. See [source register](guidelines/SOURCES.md). It is a curated sample, not a current guideline library. The retrieval uses TF-IDF over words and word pairs. A small ruleset compares some numeric values, units and polarity cues; it can miss negation, swapped operands, changed populations, wrong units and other clinically important differences. The examples and tests show the workflow, not real-world accuracy. No independent clinical validation has been performed. Review every result against official, current guidance. Do not use this tool for patient care or enter patient information.

For a fellowship build, the next steps are to test multilingual retrieval and entailment against independently reviewed examples, track guideline editions and local scope, and design an auditable correction workflow for editors. Roadmap only: larger and independently validated private indexes, a cross-language evaluation against paired human translations, and production integration that routes flags to an editor before publication. This demo does not connect to a platform or publish anything. Image and OCR input are also future work.

## License

The demo software is MIT-licensed; see [LICENSE](LICENSE). The corpus uses independently written factual summaries with citation links, not publisher passages. The MIT license does not grant rights to any linked guideline. See the source register for the terms review.
