# External templates, set 2 (test set only)

Third-party invoice templates used **only** by the second external-template test set
(`configs/external2.yaml`, set name `test_external2`, data in `data/external2/`). They are
different from the ones in `templates_external/` so that set 2 is an independent check. The
training renderers never read this directory
(`tests/test_handmade_fill.py::test_training_renderers_never_read_external_templates`).

The structure and the rules are the same as in `templates_external/README.md`: one directory per
template with exactly one `template.html | template.docx | template.xlsx`, a `SOURCE.md` (origin
URL, commit, license, what was changed), and the assets the HTML references. Adapting a template,
the context for the Jinja tags and the license handling are described there.

Repositories downloaded to find templates go to `.cache/external2_downloads/<owner>__<repo>/`
(git-ignored) and are treated as untrusted data: nothing from them is run.

## Candidates and selection log
