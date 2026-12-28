# Mini Clinical Data Platform

The answer is 66 patients. I checked it with a second program that works on the raw files in a different way, and it also gives 66.

## How it works
It is written in Python with DuckDB, and one command runs everything on any folder with the same four files.

Loading: every row is either kept or written to a log with its line number and the reason, and the totals have to match. Out of 1.89 million rows, 1,249 were removed. All of them were exact repeats.

Cleaning: timestamps become plain dates as written in the file, drug names become generic names, and each lab test gets one unit. If an end date is blank I leave it blank.

Privacy: names, addresses and ID numbers are replaced with made-up IDs. These are made with a secret key, because without one, anybody who has the real IDs could work out the made-up ones. All dates of a patient move by the same number of days. I save the age before moving the dates, since a leap year can change it. At the end the program searches its own output for 244,966 real identifiers, and it found none.

Several queries that together reveal one person: suppose 205 people have A, 120 have A and B, 100 have A and C, and 20 have all three. Each count looks safe, but 205 - 120 - 100 + 20 gives 5 people. So the program remembers every answer it gave, treats them as equations, and refuses a new answer if someone could solve for a group of 1 to 9. I tested this with an attack of 713 questions. Refusing only counts under 10 leaked 62 small groups. With this check it leaked none.

## What I added
Unit detective: my first run on the real data rejected thousands of lab rows for the same reason, so I felt our rule was wrong and not the data. It was. I made the check a feature so it can help with other datasets. It also found 12,773 globulin rows marked g/L whose values only make sense in g/dL.

Plain-English questions: doctors and researchers should not need SQL or codes like 44054006. I have built voice assistants before, where people just speak normally, and wanted the same here. If it does not understand even one word, it gives no number.

## Limits and what I left out
- The privacy check covers many combinations of answers but not all of them, and it stops after 100 different answers. A simpler check that compares two answers at a time also leaked nothing in my attack and answered more questions, but it would miss the example above.
- eGFR has two unit labels. I treated them as the same because of how the test is defined.
- I left out deleting a patient on request. If the count is 66 before and 65 after, that tells you something about the person. I also left out logins, since it runs on one computer.
- With one more day I would add asking by voice, and suggest a wider, safer question when a count is refused.

## AI log
I used AI to compare the problems, plan, write most of the code and tests, and help draft this page. I wrote the function that decides if a unit label is wrong. What AI got wrong:
- Its unit rule threw away 14,680 good lab rows. I checked the units in the real data and we fixed it.
- Its first privacy check compared only two counts at a time, so it missed the example above.
- It treated "blood thinner" as only warfarin, which would give wrong counts. Listing the real drug names showed this, and it was removed.
- It built the first version before involving me and gave me Windows commands for my Mac. I slowed it down and went through each part until I could explain it.

More detail is in AI_LOG.md.
