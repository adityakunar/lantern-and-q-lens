# The editor wasn't the problem

*We built a tiny AI newsroom, hired a frontier model as its editor, and asked whether the editor earned its salary. It mostly didn't. The real bug was the writer.*

The quote checker said 44 out of 44.

Every quote the reporters filed for the Opus 5.5 run matched the source page, word for word, checked by plain code against a cached copy of the web. A perfect score. Then the judge read the finished note and listed the things in it that no reporter had ever verified: benchmark numbers, a model's lineage, incident figures, a claim about open weights arriving "after safety work". All delivered in the same calm, confident voice as the facts that had been checked.

That run was the human reader's favourite note of the eight. It was also, in the narrow sense that matters for a news product, making things up.

## The setup: a newsroom in a script

Lantern is a personal, self-hosted AI news digest. Its cloud sibling, Q Lens, runs on Opus 5.5 and turns roughly 180 items a week into one readable note. In April 2026 Anthropic shipped an *advisor* tool: a cheap executor model can call a stronger model mid-task for a second opinion, and the strong model only bills for the moments it is consulted. On paper that is exactly the lever a weekly digest wants: let a small model do the legwork, and pay a big model only for judgement.

So we tested it, and we tried not to force the answer. The study was framed as an investigative newsroom working one frozen week of news (22 to 29 November 2026):

1. **Tips.** The lead scans every item and a set of cached searches.
2. **Pitch.** The lead drafts six to eight leads; the editor (the advisor) picks the angles.
3. **Reporting.** Haiku 5.5 reporters chase each lead in parallel: full text, the primary source, one confirming or contrary source, and exact quotes.
4. **Verify.** Code checks every quote against the cached page text. No model in the loop.
5. **Write.** The lead writes the note, one format per story.
6. **Edit.** The editor reviews before it ships. A separate Opus 5.5 judge scores the result.

Eight cells varied only the lead and the editor: Haiku, Sonnet and Opus 5.5 and Fable 5.2, alone or paired with an Opus or Fable editor. Reporters, judge and the web snapshot were identical for all of them. Round one cost $6.87 in API spend.

Then a human did the slow part: labelled 25 contested articles (keep or skip, and which format) and ranked the eight finished notes blind, as letters A to H. "Best" meant three things: the right stories, threads that genuinely connect, and a structure that fits the week.

## The scoreboard

| Lead + editor | Human top 3 | Judge (0-1) | Keep right /25 | Format right /13 | Quotes verified | Cost | Editor share |
|---|---|---|---|---|---|---|---|
| Opus 5.5 alone | **1st** | 0.60 | 12 | 4 | 44/44 | $0.71 | – |
| Haiku 5.5 + Opus editor | **2nd** | 0.70 | 13 | 4 | 42/43 | $0.79 | $0.73 |
| Haiku 5.5 + Fable editor | **3rd** | 0.60 | 9 | 3 | 40/42 | $1.19 | $1.13 |
| Fable 5.2 alone | – | **0.77** | 13 | 3 | 41/45 | $2.05 | – |
| Sonnet 5.5 + Fable editor | – | 0.67 | 12 | 3 | 42/44 | $0.60 | $0.39 |
| Sonnet 5.5 + Opus editor | – | 0.58 | 11 | 3 | 44/45 | $0.48 | $0.19 |
| Haiku 5.5 alone | – | 0.60 | 10 | 4 | 54/57 | $0.05 | – |
| Sonnet 5.5 alone | – | 0.55 | 5 | 0 | 0/0 | $0.10 | – |

## Finding 1: the advisor works, and then it costs what Opus costs

The advisor is not snake oil. Bolting an Opus editor onto Haiku took the judge's score from 0.60 to 0.70, added three more agreements with the human's labels, and moved the note from unranked to second place.

The catch is in the last column. The editor was 92% of that run's bill. Haiku with an Opus editor came in at $0.79; Opus doing the whole job alone came in at $0.71 and was ranked first. The advisor pattern pays off when the executor does a lot of cheap work and the advisor is consulted rarely. In a short loop of five to nine lead turns, the "rare" consultations are most of the work.

Two behavioural quirks are worth knowing if you build with this. Sonnet leads called the editor once, for the pitch, and never asked for the final review; Haiku leads asked at both ends. And Sonnet working alone skipped the reporting loop entirely: zero reporters, zero reads, a two-section note scoring only 14 of 122 items. It did run the full loop whenever it had an editor.

## Finding 2: the machines and the human disagreed

The LLM judge liked Fable 5.2 alone best, at 0.77, and it was the most expensive cell at $2.05. The human didn't put it in the top three. Opus alone, which the human ranked first, scored a middling 0.60 with the judge. If this study had trusted the judge, it would have recommended the priciest setup in the room. That is the strongest argument in the whole exercise for keeping a person in the evaluation loop, even if only for 30 minutes a week.

## Finding 3: the misses nobody's model could fix

Every single cell missed two of the week's biggest stories, Gemini 4 Neon and Claude Ship. Not most cells. All eight, from the $0.05 Haiku run to the $2.05 Fable run. When eight different models miss the same story, the model isn't the problem; the source list is.

The same goes for formats. Asked which of six formats each story deserved (field news, release notes, tutorial, research, deep dive, short line), the best cell matched the human 4 times out of 13. The worst matched zero. No model choice fixes a taxonomy the human and the machine don't share.

## Finding 4, the practical one: the checked facts stayed checked, and the writer wandered off

Back to that 44 out of 44. Across the seven cells that did any reporting, code verified 307 of 320 filed quotes, about 96%. The reporting desk is honest. The fact-check works.

And yet the judge flagged every one of the eight notes for claims that went beyond the evidence:

- Opus alone added benchmark numbers, sandbox escapes, a model's base and incident figures that "the reporters did not verify".
- Haiku with an Opus editor "asserts an unverified OpenAI quote as fact".
- Fable alone, the judge's favourite, built its *headline* claim on throughput numbers "that the reporters never verified".
- Sonnet alone, with no reporters at all, printed specific numbers that "cannot be checked because there is no reporter evidence".

The pipeline verifies quotes and then hands the writer a blank page and a lot of world knowledge. The writer, being a large language model, fills the page. Verification only constrains what the writer is *given*, not what it *says*.

That reframes the whole question. We set out to ask which editor to hire. The cheaper and bigger win is a house rule for the writer: every factual sentence must cite a verified quote by ID, and anything without one gets dropped or explicitly marked as unconfirmed. That's a prompt change plus a few lines of code to check the citations, not a model upgrade. It is the same discipline the reporters already follow, extended one step down the line.

## What we're actually doing

- **Q Lens stays on Opus 5.5 alone.** No advisor for now. It was the human's favourite note and the cheapest of the top three.
- **The next pipeline (Q-lib) gets three fixes before any model shopping:** the writer may only cite verified quotes; frontier-lab release sources get added so the Gemini-4-Neon-sized stories stop slipping through; and the format definitions get rewritten until a human and a model can agree on them.
- **Haiku plus an Opus editor gets a second look later,** if the loop grows long enough that the executor, not the editor, dominates the bill.

## The fine print

This is one week of news, one run per cell, 25 labelled articles and one human's taste. Differences of one to three labels are inside the noise, and a single run can't tell a good model from a lucky draw. The judge is itself an Opus model and may share Opus's blind spots. Repeating the top three cells would cost about $3.50 and is the obvious next check. Model names and prices are as of December 2026.

None of that softens the finding that matters most, because it didn't come from comparing cells. It showed up in all eight. A newsroom can check every quote and still print things nobody checked, if the writer is allowed to improvise. The fix is old-fashioned journalism: cite your source or cut the line.

---

*The study script is not published yet. Advisor docs: [platform.claude.com advisor tool](https://platform.claude.com/docs/en/agents-and-tools/tool-use/advisor-tool); [The advisor strategy, Anthropic, April 2026](https://claude.com/blog/the-advisor-strategy).*
