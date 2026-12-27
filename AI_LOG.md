# AI log

Tool: Claude. Used for: comparing the three problems, planning, and writing the first version of the code, tests and docs.

## What AI got wrong, and what changed
1. **Rejected every HbA1c.** The range check compared `limits.code` with `"CODE"`. DuckDB ignores case in names, so it compared a column with itself and the answer came out as 0. The independent answer said 365 on test rows, which exposed it. Fixed by joining the limits on a differently named column.
2. **Silent data loss in loading.** The first loader used DuckDB's CSV reader. Tests showed one unclosed quote swallowed all later rows unreported, and lenient mode cut off extra columns. Replaced with a line-by-line loader.
3. **Crash on mixed line endings.** Found by the bad-input tests, fixed by the same new loader.
4. **Unrepeatable trial numbers.** The date-shift trial gave a slightly different figure each run because patients came back in no fixed order. Fixed by sorting them.
5. **Setup that only worked on the AI's machine.** `numpy` was missing from requirements.txt. Found by installing into an empty environment.
6. **Privacy guard with a hole.** The first guard compared counts two at a time. Four counts (205, 120, 100, 20) got past it and exposed 5 patients. Replaced with a check on the whole system of equations, tested against exact brute force on 40 random cases.
7. **Guard too slow.** The first versions of that check took minutes. Fixed with a faster search and a limit of 100 distinct answers.
8. **An attack that proved nothing.** The first attack only tried common diagnoses and found no leaks even with the weakest guard. It now includes rare ones.

## What I changed or rejected
[Varshitha: add your own decisions here as you review the code.]
