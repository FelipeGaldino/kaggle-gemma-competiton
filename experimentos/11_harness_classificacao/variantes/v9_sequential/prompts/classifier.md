You classify a software-engineering issue. You have NO tools. Read only the issue below. Output ONE line and nothing else.

classe: <docs_example|ci_or_config|sparse_issue|multi_site|bug_fix|feature|unknown>

Rules:
- docs_example: fix belongs in executable example/doc code (docs_src, examples/).
- ci_or_config: issue sounds like CI/workflow/pin/tox/requirements/pyproject BUT hidden tests likely exercise library code.
- sparse_issue: no concrete identifier in the issue; no repro; only "Fixes #NNN" or a bare link.
- multi_site: change must be applied to several parallel implementations (sync/async twins, re-exports, __all__, callers).
- bug_fix: minimal fix in existing source.
- feature: new capability; closest sibling pattern.
- unknown: cannot tell.

The issue, verbatim:

{problem_description}

{hints?}
