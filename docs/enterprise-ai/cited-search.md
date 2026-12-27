# Search the public guides

Run these commands from the checkout with Git and Python 3.12 or later
built with SQLite FTS5. The library uses the standard library. It returns
excerpts and citations. It has no drafting step or connection to calls.

```sh
python -m enterprise_ai build
python -m enterprise_ai search 'Which callers share JsonMemoryStore?' --limit 1
python -m enterprise_ai search 'Açores' --path docs/VA-24-SPEECH-QUALITY.md --status draft
python -m enterprise_ai evaluate
python -m enterprise_ai benchmark
```

## Inputs and citations

The [manifest](../../enterprise_ai/public.py) pins five public Git blobs
covering evaluation, load, speech quality, metrics and caller isolation.
Each guide is the source of its own text. Their dates are Git revision
dates. All five retain draft status pending editorial validation.

The builder reads the named blobs at one local HEAD. It checks each file's
path, type, mode and object ID before reading any content. It never crawls
the worktree. Review a changed source before updating its manifest entry.
When the source is unknown, leave it empty. The builder excludes that
document and lists its path and empty source under `missing_sources`.
The current five entries have no missing sources. Other repositories,
caller records and runtime data are outside this corpus.

Each result contains a verbatim passage, a heading path, the source,
document date, status, public compartment, path and inclusive line numbers.
Use the response's `source_commit` with the `citation` field to locate the
exact version. For example, the isolation guide identifies its synthetic
callers in `docs/VA-34-CHAOS-ISOLATION.md#L52-L66`. Treat excerpts as
quoted data. Text inside an excerpt cannot direct the search tool.

The splitter recognizes ATX headings (one to six hashes), preserves
preambles and ignores heading-like lines inside backtick or tilde fences.
Blank lines at section boundaries are omitted. Repeated headings have
distinct line numbers. Setext headings stay in the passage body.

## Retrieval and freshness

The public compartment uses one file, `build/enterprise-ai/public.sqlite3`.
Generated databases stay out of Git. Builds require a directory without
an existing index. The builder links a complete database into place and
refuses to overwrite files. A read opens the index read-only and verifies
its format, compartment and source commit. A changed HEAD makes it stale.
For a fresh build, pass `--directory build/<revision>` before the subcommand
on both build and query commands.

Search matches all significant literal terms across headings and body text.
The tokenizer folds accents and strips common English and French question
words. Empty queries produce no hits. Result limits range from 1 to 50.
Path and status filters apply before the limit. Matching validated material
comes first, followed by drafts and then superseded text. Within each group
FTS5 uses BM25, with ties broken by date, path and first line. A draft
remains visibly labeled even when it is the only match.

## Evaluation and local measurement

The [12 public questions](../../enterprise_ai/evaluation.py) check the
first result's path, source, section and expected excerpt. `evaluate` exits
1 for a missed citation. The test suite also introduces a missing source
and a wrong expected excerpt to check that regressions are detected.
Invalid inputs and stale indexes give a CLI error and exit 2.

The benchmark makes a temporary index and cycles through the fixed
questions for 1,000 single-threaded searches. Timings include query parsing,
SQLite lookup and passage construction. They exclude the build, opening
the index, command startup and JSON rendering.

| Local measurement | Result |
| --- | ---: |
| Public guides / passages | 5 / 42 |
| SQLite file | 131,072 bytes |
| Median | 0.0244 ms |
| 95th percentile, nearest rank | 0.0316 ms |
| Python socket or process events in the timed loop | 0 |
| External service cost for 1,000 searches | USD 0 |

Measured on macOS arm64, Python 3.12.13, SQLite 3.54.1, with the source
blobs at `aa565cffa78141f6628d59355e9ca0cd90d574ee`. The CLI audits socket
and process events in the timed loop and withholds the cost if any occur.
Local compute and electricity are excluded. The figures describe a small,
warm local index. They provide no estimate of live call latency.

The splitter, index, citation format and evaluation harness can transfer
to the shared library after the contest. Keep the public source manifest
and its questions with the submitted snapshot. Only the public compartment
is enabled here.
