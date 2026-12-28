# Mini Clinical Data Platform

**Answer: 66 patients.** A second program, written separately from the pipeline, also gives 66.

## Design
One command loads, cleans, anonymises and answers, using Python and DuckDB.

- **Nothing is dropped silently.** Every row is kept or logged with its file, line and reason, and the totals must match. Of 1.89 million rows, 1,249 were removed, all exact repeats.
- **One format.** Timestamps become dates as written, drug names become generic names, and each lab test has one unit. Blank end dates stay blank.
- **Private.** Names, addresses and ID numbers become made-up IDs from a keyed hash, because a plain hash can be undone by hashing known IDs. All of a patient's dates move by the same number of days. Ages are stored first, because a leap year can change them. Each run searches its output for 244,966 real identifiers and has found none.
- **Several queries together.** 205 people have A, 120 have A and B, 100 have A and C, 20 have all three: 205 - 120 - 100 + 20 exposes 5 people. My guard treats each answer as an equation and refuses one that would let someone solve for 1 to 9 patients. In a simulated attack of 713 questions, refusing only counts under 10 exposed 62 small groups. With my guard it was 0.

## My own features
- **Unit detective.** It compares what unit labels claim with what the values show. It found 12,773 globulin rows labelled g/L whose values only make sense as g/dL.
- **Plain-English questions.** It says back what it understood, and gives no count if any word is left over.

Where the ideas came from: [YOUR ANSWER 1]

## Limits, and what I left out
- The guard checks many combinations of answers, not all, and allows 100 different answers per dataset. A simpler guard that compares pairs also exposed 0 groups in this attack and answered more questions, but it misses the four-count case above.
- I assumed both eGFR labels mean the same unit, because the test is defined that way.
- Left out: deleting a patient on request. A count of 66 before and 65 after would reveal something about that person. Also user accounts, because it runs on one machine.
- With one more day: [YOUR ANSWER 3]

## AI log
I used Claude to compare the problems, plan, write most of the code and tests, and draft this page. I wrote the unit detective's decision function. What it got wrong:

- **It rejected 14,680 good lab rows** over unit labels. The log showed them, I checked the units on the real data, and we fixed the rule.
- **Its first privacy guard** compared counts in pairs and missed the four-count case. Replaced.
- **It linked "blood thinner" to warfarin** only, which would give wrong counts. Removed.
- [YOUR ANSWER 2]

The full log is in AI_LOG.md.
