# AI log

I used AI for: comparing the three problems, planning, writing most of the code, tests and
documents, and explaining the code to me.

## Who did what
- **AI wrote** the first version of the pipeline, the guard, the attack, the tests and the plain-English reader.
- **I wrote** `verdict()` in `cdp/units.py`, the decision at the heart of the unit detective.
- **I ran** everything on the real data. AI only tested on made-up rows, so my runs are where the real problems showed up.

## What AI got wrong, and what changed
1. **Rejected every HbA1c.** The range check compared `limits.code` with `"CODE"`. DuckDB ignores case in names, so it compared a column with itself and the answer came out as 0. The independent answer said 365 on test rows, which exposed it. Fixed by joining the limits on a differently named column.
2. **Silent data loss in loading.** The first loader used DuckDB's CSV reader. Tests showed one unclosed quote swallowed all later rows unreported, and lenient mode cut off extra columns. Replaced with a line-by-line loader.
3. **Crash on mixed line endings.** Found by the bad-input tests, fixed by the same new loader.
4. **Unrepeatable trial numbers.** The date-shift trial gave a slightly different figure each run because patients came back in no fixed order. Fixed by sorting them.
5. **Setup that only worked on the AI's machine.** `numpy` was missing from requirements.txt. Found by installing into an empty environment.
6. **Privacy guard with a hole.** The first guard compared counts two at a time. Four counts (205, 120, 100, 20) got past it and exposed 5 patients. Replaced with a check on the whole system of equations, tested against exact brute force on 40 random cases.
7. **Guard too slow.** The first versions of that check took minutes. Fixed with a faster search and a limit of 100 distinct answers.
8. **An attack that proved nothing.** The first attack only tried common diagnoses and found no leaks even with the weakest guard. It now includes rare ones.
9. **Good rows rejected.** The first run on the real data rejected 14,680 lab rows as "unknown unit". I listed the units per test: ALT, AST and alkaline phosphatase had one unit spelled two ways, eGFR had a shortened label, and globulin had a wrong label. The rule was wrong, not the data. After the fix, only 1,249 exact repeats are removed.
10. **A wrong hint about units.** It first said that values far apart mean a conversion is needed. The eGFR rows showed that is not always so: the groups may simply be different patients.
11. **A wrong shortcut.** "Blood thinner" was linked to warfarin, but clopidogrel is one too, so counts would have been too low. Removed, with a rule that a shortcut must mean exactly the same thing.
12. **Drug names not fully cleaned.** "Abuse-Deterrent ... Oxycodone" was stored as a drug called "abuse-deterrent". Found by listing every drug name in the real output.

## What I decided, changed or rejected
- Chose the unit detective and plain-English questions as my own features. Both ideas were already on my mind.
- Left out "delete a patient on request", because the count before and after would reveal that person.
- Slowed the work down. AI built the first version before involving me and gave me Windows commands for a Mac. I asked to work as a teammate, then went through each part until I could explain it. The secret key and combining counts took the longest.

## Where my ideas came from
- **Unit detective:** thousands of rows were rejected for the same reason, so I suspected our rule was wrong. As a feature, the check helps other datasets too.
- **Plain-English questions:** doctors and researchers do not know SQL or codes. I have built voice assistants before, where people just speak normally.
