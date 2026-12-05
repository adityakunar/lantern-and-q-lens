# Deep-dish: the editor wasn't the problem

*We built a tiny AI newsroom and hired a frontier model as its editor. Then we checked whether the editor earned its pay. It mostly didn't. The real bug was the writer.*

Eight AI newsrooms covered the same week of news. Each one sent out reporters, and each reporter came back with quotes. Before a word of the note was written, plain code checked every quote against a saved copy of its source page.

For the newsroom run by Opus 5.5, the quote checker said 44 out of 44. Every quote matched its page, word for word. Then the judge read the finished note. It listed claims that no reporter had ever checked: benchmark numbers, a model's lineage, incident figures, open weights promised "after safety work". They sat in the same calm voice as the checked facts.

That note was the human reader's favourite of the eight. It also printed claims nobody had checked, and some of them were wrong.

This page is for you if an agent writes something people will trust: a digest, a report, a summary. It gives you:

- what an advisor model bought us, and what it cost;
- why an LLM judge alone would have picked the wrong setup;
- which misses no model could fix;
- the cheapest quality fix we found: the writer may only cite checked quotes.

**The setup.** One frozen week of AI news (22 to 29 November 2026, 122 items). Eight setups wrote the weekly note from it. An Opus 5.5 judge scored each note, and one human ranked them blind.

**Four words you will meet.**

- **Advisor**: a tool from Anthropic. A cheaper model doing the work (the *executor*) can ask a stronger model for advice mid-task. You pay the strong model only when it is asked.
- **Lead**: the model that runs the newsroom and writes the note. In this study the lead is the executor.
- **Editor**: the advisor, when the lead has one.
- **Cell**: one lead and editor pair, run once.

## The newsroom

Lantern is a self-hosted weekly AI news digest. Its cloud sibling, Q Lens, runs on Opus 5.5. It turns about 180 items a week into one note. An advisor looked like the right lever: let a small model do the legwork, and pay a big model only for judgement. We tried not to force the answer.

Each cell ran the same six steps, like an investigative desk:

1. **Tips.** The lead scans every item and a set of saved web searches.
2. **Pitch.** The lead drafts up to eight leads. The editor picks the angles.
3. **Reporting.** Haiku 5.5 reporters chase each lead in parallel. Each one reads the full text, finds the primary source and one other source, and copies exact quotes.
4. **Verify.** Code checks every quote against the saved page text. No model takes part.
5. **Write.** The lead writes the note, one format per story.
6. **Edit.** The editor reviews the note before it ships.

The cells changed only the lead and the editor. Reporters, judge and the saved web were the same for all eight. The study cost $6.87 in API fees.

A human then did the slow part. They marked 25 disputed articles as keep or skip, and picked a format for each keeper. Then they ranked the eight notes blind, shown only as letters A to H. "Best" meant the right stories, threads that really connect, and a structure that fits the week.

| Lead + editor | Human top 3 | Judge (0-1) | Keep right /25 | Format right /13 | Quotes verified | Cost | Editor's part |
|---|---|---|---|---|---|---|---|
| Opus 5.5 alone | **1st** | 0.60 | 12 | 4 | 44/44 | $0.71 | – |
| Haiku 5.5 + Opus editor | **2nd** | 0.70 | 13 | 4 | 42/43 | $0.79 | $0.73 |
| Haiku 5.5 + Fable editor | **3rd** | 0.60 | 9 | 3 | 40/42 | $1.19 | $1.13 |
| Fable 5.2 alone | – | **0.77** | 13 | 3 | 41/45 | $2.05 | – |
| Sonnet 5.5 + Fable editor | – | 0.67 | 12 | 3 | 42/44 | $0.60 | $0.39 |
| Sonnet 5.5 + Opus editor | – | 0.58 | 11 | 3 | 44/45 | $0.48 | $0.19 |
| Haiku 5.5 alone | – | 0.60 | 10 | 4 | 54/57 | $0.05 | – |
| Sonnet 5.5 alone | – | 0.55 | 5 | 0 | 0/0 | $0.10 | – |

## Finding 1: the advisor works, then costs what Opus costs

The advisor is real. An Opus editor lifted Haiku's judge score from 0.60 to 0.70. Haiku also agreed with three more of the human's labels, and its note rose from unranked to second place.

The catch is the last column. The editor was 92% of that run's bill. Haiku with an Opus editor cost $0.79. Opus alone cost $0.71 and came first.

Why? An advisor pays off when the executor does lots of cheap work and asks for advice rarely. Our leads took only five to nine turns each. In a loop that short, the rare advice is most of the work.

Two quirks are worth knowing. Sonnet leads asked the editor once, at the pitch, and never for the final review. Haiku leads asked at both ends. And Sonnet alone skipped the reporting step: no reporters, no reads, scores for only 14 of 122 items. With an editor, Sonnet ran the full loop.

## Finding 2: the judge and the human disagreed

The LLM judge liked Fable 5.2 alone best, at 0.77. It was also the dearest cell, at $2.05. The human left it out of the top three. Opus alone, the human's first pick, got a middling 0.60 from the judge.

Trust the judge alone, and you buy the most expensive setup in the room. Half an hour of human labelling changed the answer.

## Finding 3: misses no model could fix

All eight cells missed the same two big stories of the week, Gemini 4 Neon and Claude Ship. That held from the $0.05 Haiku run to the $2.05 Fable run. When eight models miss the same story, look at the source list first.

Formats tell the same tale. Each kept story needs one of six formats: field news, release notes, tutorial, research, deep dive or short line. The best cell matched the human on 4 of 13. The worst matched none. A better model cannot fix format definitions that people and models read differently.

## Finding 4: checked quotes stayed checked, and the writer wandered

Back to that 44 out of 44. Seven cells did reporting. Across them, code verified 307 of 320 quotes, about 96%. The reporting desk is honest.

Yet the judge flagged all eight notes for claims beyond the evidence:

- Opus alone added benchmark numbers, sandbox escapes and incident figures that "the reporters did not verify".
- Haiku with an Opus editor "asserts an unverified OpenAI quote as fact".
- Fable alone, the judge's favourite, rested its headline claim on speed numbers "that the reporters never verified".
- Sonnet alone printed numbers that "cannot be checked because there is no reporter evidence".

The pipeline checks the quotes. Then it hands the writer a blank page, and the writer knows a lot about the world. So it fills the page. Checking limits what the writer is given. It does nothing about what the writer says.

That changes the question. We asked which editor to hire. The cheaper win is a house rule for the writer. Every factual sentence cites a checked quote by its ID. A sentence without one is cut or marked as unconfirmed. That is a prompt change and a few lines of code that check the citations. The reporters already work this way; the rule extends it one step.

## Take these home

- **Price the advisor per run.** Look at the editor's share of the bill. In short loops it can cost as much as the strong model alone.
- **Keep a human in the evaluation.** A blind ranking of a few outputs can overturn an LLM judge's pick.
- **When every model misses a story, fix the sources.** Model shopping will not find a page you never fetch.
- **Agree on definitions before you score formats.** Low agreement across all models means the labels are the problem.
- **Make the writer cite checked quotes by ID.** Then check the citations in code. Verified inputs do not make verified outputs.

**Rerun it.** [`newsroom.py`](newsroom.py) runs the whole study, and [`run.sh`](run.sh) wraps it. `./run.sh collect` freezes the last 7 days with Q Lens's collector. `./run.sh study` runs the eight cells. `./run.sh label` opens the blind labelling page: one static HTML file that works offline and keeps your answers in the browser. `./run.sh score` turns your saved labels into the table. It reads the example reader profile in [`q-lens/skills/curate-weekly/`](../../q-lens/skills/curate-weekly/), so your week and taste will give different numbers. Our recorded table and the judge's reasons are in [results.md](results.md). Model names and prices are as of December 2026.

These numbers are one week, one run per cell, 25 labels, one human's taste and an Opus judge that may share Opus's blind spots. Gaps of one to three labels are noise. Finding 4 showed up in all eight cells.
