# Public Markdown records

Run the standard-library tools from the checkout with Python 3.12 or later.
The voice application keeps its current package list and dependencies. The
test runner adds the checkout root so it can exercise this separate package.

A document has a repository path and the following TOML front matter.
This example is synthetic.

```markdown
+++
status = "draft"
compartment = "public"
owner = "Editorial team"
date = 2026-12-02
source = "docs/Guide.md"
supersedes = ["docs/Previous.md"]
+++
# Guide
A paragraph for retrieval.
```

Call `Document.parse("docs/Guide.md", text)` from `enterprise_ai.knowledge`.
It returns an immutable record or raises an exception before indexing.
For an existing public file without front matter, supply the same fields
as a reviewed mapping via `metadata=`. A mapping cannot override a header.

- The date identifies the source revision in ISO calendar form. A file's
  publication date alone cannot establish approval.
- Use `validated` for approved material, `draft` while awaiting review, and
  `superseded` for material replaced by a later decision. When replacing a
  document, update its status and list its path in the successor's optional
  `supersedes` array. Keep the review evidence with the source.
- The source points to the originating public Markdown file. The path
  identifies the text being quoted. Both are relative to the repository.
- Only `public` is accepted. Confidential status, missing fields, unknown
  fields and all other compartments are rejected. Select published inputs
  explicitly. A label cannot establish that arbitrary text is safe to publish.
  Keep nonpublic material out of this repository, including its branches,
  test fixtures and indexes.

Run `pytest tests/enterprise_ai/test_knowledge.py` for the contract.
The schema and its tests are reusable by the shared library after the contest.
