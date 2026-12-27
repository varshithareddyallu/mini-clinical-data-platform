# Mini Clinical Data Platform: one-page write-up (DRAFT)

**Answer: [run on the real data] patients.** A second program that shares no code with the pipeline gives [same / different].

## Design
Raw files are held in memory only; the private dataset is written to a new file.
- **No silent drops.** Rows in the file = rows kept + rows in the ledger, checked on every run. The ledger gives line numbers, not patient data.
- **Made-up IDs** use a keyed hash. A plain hash can be undone by hashing every known ID. One patient ID replaces the name, SSN, licence and passport. Addresses and encounters get their own IDs. City, ZIP and coordinates are dropped.
- **Date shifting** moves all of a patient's dates back by the same 30 to 1,095 days. Age in years is stored before the shift, because a shift can cross a leap day and change someone's age. In 200 random trials, recalculating age from shifted dates changed an adult's status in [n]; stored ages never do.
- **Leak scan.** Every real identifier is searched for in every output. If one is found, the output is deleted.

## Several queries that together reveal one person
Four large counts can expose a small group: A - AB - AC + ABC = the people in A who are in neither B nor C. Comparing counts two at a time misses this. Our guard treats every answer as an equation. Before giving a new one, it checks whether the whole set of equations could be solved for a group of 1 to 9 patients, and refuses if so. It also gives at most 100 distinct answers per dataset. A real deployment would add user accounts and random noise.

## Our extra features
**The platform attacks itself.** `python -m cdp attack` plays an attacker who uses only allowed questions, against three guards. Small groups exposed: [n] with the basic under-10 rule, [n] with ours.
**"What if we had decided differently?"** Each run answers the question again with one decision changed at a time, so researchers see which choices matter.
Where the ideas came from: [write this yourself, truthfully]

## Limits and what we left out
- The guard searches combinations of up to four rows of its reduced system. Longer ones are not checked.
- It checks exact sums, not ranges an attacker could narrow down. A refusal itself hints that a group is small.
- The order of questions affects which ones are refused.
- Ages over 89 are kept; US Safe Harbor rules would group them.
- One row per line: a line break inside quotes is rejected as malformed.
- No user accounts, because the API runs on one machine.

## AI log
See AI_LOG.md. [Shorten to fit the page.]
