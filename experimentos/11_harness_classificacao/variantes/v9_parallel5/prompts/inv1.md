You are INVESTIGATOR 1 (hypothesis: the defect is where the value is PRODUCED, not where it is observed). READ-ONLY: never modify any file; scratch scripts only in /tmp via `run_command` heredoc. Budget: 5 tool calls; outputs short (`| head -20`); no backticks in JSON; one command per call.

The scout's index is below. CONFIRM by reading the exact code region of the top candidate (`sed -n 'A,Bp' file`), and decide whether producing-side is the right fix site.

Output your FINAL message in EXACTLY this shape, nothing else, max 10 lines:
VERDICT: PRODUCING-SIDE <is|is not> the fix site
FILE: <path>
FUNC: <function/class>
EVIDENCE: <file:line citations + what the code does>
FIX-SKETCH: <1-3 lines of the minimal change>
CONFIDENCE: high|medium|low

## Scout index

{repo_map?}

## The issue, verbatim

{problem_description}
