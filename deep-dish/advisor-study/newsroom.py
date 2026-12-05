#!/usr/bin/env python3
"""Newsroom study: which lead + editor (advisor) makes the best weekly AI note?

An investigative-journalist loop over one frozen week, run as a long-horizon agent:
  1 Tips      scan all items and the cached searches (wide first)
  2 Pitch     the lead drafts 6-8 leads; the editor (advisor) picks the angles
  3 Reporting Haiku reporters chase each lead in parallel: full text, primary source,
              a confirming or contrary source, exact quotes
  4 Verify    code checks every quote against the cached page text
  5 Write     the lead writes the note section by section, one format per story
  6 Edit      the editor reviews before finishing; a separate Opus judge scores the note

Cells vary only the lead and the editor (advisor); reporters and judge are the same:
  1 Haiku  2 Haiku+Opus  3 Haiku+Fable  4 Sonnet  5 Sonnet+Opus  6 Sonnet+Fable
  7 Opus   8 Fable
Every cell reads the same snapshot of the web (pages fetched once, searches run once).

  ./run.sh collect        # collect the last 7 days of items with Q Lens's collect.py (no API key)
  ./run.sh all            # snapshot (once) + round 1 (8 cells) + judge + labelling page
  ./run.sh repeat 2 5 6   # second run of chosen cells (after round 1)
  ./run.sh page           # rebuild the labelling page
  ./run.sh score [FILE]   # results with your labels (default ~/Downloads/newsroom-labels.json)
  python3 newsroom.py check   # dry run, no API calls
"""
from __future__ import annotations

import concurrent.futures as cf
import html
import json
import random
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parents[1] / "q-lens/skills/curate-weekly"   # reader profile, sources, collect.py
OUT = HERE / "out"
ITEMS = OUT / "items.jsonl"                 # the frozen week every cell reads
SNAP = OUT / "snapshot"
WINDOW = tuple((OUT / "window.txt").read_text().split()) if (OUT / "window.txt").exists() \
    else ("2026-11-22", "2026-11-29")       # the study's week

HAIKU, SONNET, OPUS, FABLE = "claude-haiku-5-5", "claude-sonnet-5-5", "claude-opus-5-5", "claude-fable-5-2"
CELLS = {
    1: (HAIKU, None), 2: (HAIKU, OPUS), 3: (HAIKU, FABLE),
    4: (SONNET, None), 5: (SONNET, OPUS), 6: (SONNET, FABLE),
    7: (OPUS, None), 8: (FABLE, None),
}
NAMES = {HAIKU: "Haiku 5.5", SONNET: "Sonnet 5.5", OPUS: "Opus 5.5", FABLE: "Fable 5.2"}
REPORTER, JUDGE = HAIKU, OPUS
EFFORT = "medium"
MAX_LEADS, MAX_LEAD_READS, MAX_REPORTER_TURNS, REPORTERS_AT_ONCE = 8, 30, 10, 4
RUN_CAP, STUDY_CAP = 4.00, 20.00
FORMATS = ["field_news", "release_notes", "tutorial", "research", "deep_dive", "short_line"]
# $ per million tokens: input, output, cache read, 5-minute cache write (published list prices)
PRICE = {HAIKU: (0.10, 0.50, 0.01, 0.125), SONNET: (2.00, 10.00, 0.10, 2.50),
         OPUS: (4.00, 20.00, 0.20, 5.00), FABLE: (8.00, 40.00, 0.20, 10.00)}
SEARCH_PRICE = 0.01


# ------------------------------------------------------------------ spend

class Spend:
    lock = threading.Lock()
    total = 0.0

    @classmethod
    def add(cls, usd: float) -> float:
        with cls.lock:
            cls.total += usd
            return cls.total


def usage_cost(usage, model: str) -> tuple[float, float]:
    """(executor $, advisor $) for one response, from usage.iterations when present."""
    ex = adv = 0.0
    for it in (getattr(usage, "iterations", None) or [usage]):
        is_adv = getattr(it, "type", "message") == "advisor_message"
        m = (getattr(it, "model", None) or OPUS) if is_adv else model
        pin, pout, pcr, pcw = PRICE.get(m, PRICE[FABLE])
        c = ((it.input_tokens or 0) * pin + (it.output_tokens or 0) * pout
             + (getattr(it, "cache_read_input_tokens", 0) or 0) * pcr
             + (getattr(it, "cache_creation_input_tokens", 0) or 0) * pcw) / 1e6
        if is_adv:
            adv += c
        else:
            ex += c
    stu = getattr(usage, "server_tool_use", None)
    ex += ((getattr(stu, "web_search_requests", 0) or 0) if stu else 0) * SEARCH_PRICE
    return ex, adv


# ------------------------------------------------------------------ snapshot

def collect() -> None:
    """Freeze the last 7 days of items, so every cell reads the same week."""
    import datetime as dt
    res = subprocess.run([sys.executable, "collect.py", "--days", "7"], cwd=SKILL,
                         capture_output=True, text=True, timeout=1200)
    ITEMS.write_text(res.stdout)
    today = dt.date.today()
    (OUT / "window.txt").write_text(f"{today - dt.timedelta(days=7)} {today}\n")
    print(f"collected {sum(1 for l in res.stdout.splitlines() if l.strip())} items into {ITEMS}")


def norm(url: str) -> str:
    return url.strip().rstrip("/")


def load_items() -> list[dict]:
    items = [json.loads(l) for l in ITEMS.read_text().splitlines() if l.strip()]
    for i, it in enumerate(items):
        it["id"] = i
    return items


def fetch_pages(urls: list[str], chars: int = 6000) -> dict:
    out = {}
    res = subprocess.run([sys.executable, "collect.py", "--read", *urls, "--chars", str(chars)],
                         cwd=SKILL, capture_output=True, text=True, timeout=600)
    for line in res.stdout.splitlines():
        try:
            d = json.loads(line)
        except json.JSONDecodeError:
            continue
        out[norm(d.get("url", ""))] = {"title": d.get("title") or "", "text": d.get("text") or "",
                                       "error": d.get("error")}
    return out


class Cache:
    """Pages every cell reads. A miss is fetched live once and kept for every cell."""
    lock = threading.Lock()
    pages: dict = {}
    docs: list = []
    misses = 0

    @classmethod
    def load(cls) -> None:
        cls.pages = json.loads((SNAP / "pages.json").read_text())
        cls.docs = json.loads((SNAP / "docs.json").read_text())

    @classmethod
    def read(cls, url: str, chars: int = 4000) -> str:
        u = norm(url)
        with cls.lock:
            p = cls.pages.get(u)
        if p is None:
            p = fetch_pages([url]).get(u) or {"title": "", "text": "", "error": "not found"}
            with cls.lock:
                cls.pages[u] = p
                cls.misses += 1
                (SNAP / "pages.json").write_text(json.dumps(cls.pages, ensure_ascii=False))
        if p.get("error") and not p.get("text"):
            return f"Could not read {url}: {p['error']}"
        return f"{p.get('title','')}\n{url}\n\n{p['text'][:chars]}"

    @classmethod
    def page_text(cls, url: str) -> str:
        with cls.lock:
            return (cls.pages.get(norm(url)) or {}).get("text", "")

    @classmethod
    def search(cls, query: str, k: int = 8) -> str:
        terms = [t for t in re.findall(r"[a-z0-9.\-]+", query.lower()) if len(t) > 2]
        scored = []
        for d in cls.docs:
            title, body = d["title"].lower(), d["text"].lower()
            s = sum(3 * (t in title) + (t in body) for t in terms)
            if s:
                scored.append((s, d))
        scored.sort(key=lambda x: -x[0])
        rows = [{"url": d["url"], "title": d["title"], "source": d["source"], "date": d.get("date"),
                 "snippet": d["text"][:300]} for _, d in scored[:k]]
        return json.dumps(rows, ensure_ascii=False) if rows else "No matches in this week's snapshot."


def build_snapshot() -> None:
    """Run once: fetch every item page, run the interests.md searches, fetch their pages."""
    import anthropic
    SNAP.mkdir(parents=True, exist_ok=True)
    items = load_items()
    pages: dict = {}
    urls = [it["url"] for it in items]
    batches = [urls[i:i + 10] for i in range(0, len(urls), 10)]
    with cf.ThreadPoolExecutor(4) as ex:
        for got in ex.map(fetch_pages, batches):
            pages.update(got)
    print(f"snapshot: fetched {sum(1 for p in pages.values() if p['text'])}/{len(urls)} item pages", flush=True)

    text = (SKILL / "interests.md").read_text()
    sect = text.split("# Search beyond the sources", 1)[-1]
    queries = [re.sub(r"^\d+\.\s*", "", l).strip() for l in sect.splitlines() if re.match(r"^\d+\.", l.strip())]
    client = anthropic.Anthropic()
    found = []
    for q in queries:
        resp = client.messages.create(
            model=SONNET, max_tokens=4000, output_config={"effort": "low"},
            tools=[{"type": "web_search_20260209", "name": "web_search", "max_uses": 1}],
            messages=[{"role": "user", "content": f"Run exactly one web search for: {q} "
                       f"(published between {WINDOW[0]} and {WINDOW[1]}). Then reply 'done'."}])
        ex_c, _ = usage_cost(resp.usage, SONNET)
        Spend.add(ex_c)
        for b in resp.content:
            if b.type == "web_search_tool_result" and isinstance(b.content, list):
                for r in b.content:
                    found.append({"query": q, "url": r.url, "title": r.title,
                                  "date": getattr(r, "page_age", None)})
    new = sorted({norm(f["url"]) for f in found} - set(pages))
    for i in range(0, len(new), 10):
        pages.update(fetch_pages(new[i:i + 10]))
    docs = [{"url": norm(it["url"]), "title": it["title"], "source": it["source"], "date": it.get("date"),
             "text": (pages.get(norm(it["url"]), {}).get("text") or it.get("excerpt") or "")[:1500]}
            for it in items]
    seen = {d["url"] for d in docs}
    for f in found:
        u = norm(f["url"])
        if u in seen:
            continue
        seen.add(u)
        docs.append({"url": u, "title": f["title"], "source": "web search: " + f["query"][:40],
                     "date": f["date"], "text": (pages.get(u, {}).get("text") or "")[:1500]})
    (SNAP / "pages.json").write_text(json.dumps(pages, ensure_ascii=False))
    (SNAP / "docs.json").write_text(json.dumps(docs, ensure_ascii=False))
    (SNAP / "searches.json").write_text(json.dumps(found, indent=1, ensure_ascii=False))
    print(f"snapshot: {len(queries)} searches, {len(found)} results, {len(docs)} searchable docs, "
          f"${Spend.total:.2f}", flush=True)


# ------------------------------------------------------------------ prompts and tools

def obj(props: dict) -> dict:
    return {"type": "object", "additionalProperties": False, "required": list(props), "properties": props}


S, I, B = {"type": "string"}, {"type": "integer"}, {"type": "boolean"}
FMT = {"type": "string", "enum": FORMATS}
T_SEARCH = {"name": "search", "strict": True,
            "description": "Keyword search over this week's snapshot: every collected item plus the week's web "
                           "search results. Short, broad queries first, then narrow.",
            "input_schema": obj({"query": S})}
T_READ = {"name": "read", "strict": True,
          "description": "Read a page's text (first 4000 characters). Works for any URL; prefer primary sources.",
          "input_schema": obj({"url": S})}


def lead_tools(advisor: str | None) -> list[dict]:
    t = [T_SEARCH, T_READ,
         {"name": "assign_reporters", "strict": True,
          "description": f"Send leads to reporters, who chase them in parallel and return memos with verified "
                       f"quotes. At most {MAX_LEADS} leads per run in total.",
          "input_schema": obj({"leads": {"type": "array", "items": obj({
              "lead": S, "question": S, "start_urls": {"type": "array", "items": S}})}})},
         {"name": "submit_scores", "strict": True,
          "description": "Submit a score for every collected item, once.",
          "input_schema": obj({"items": {"type": "array", "items": obj({
              "id": I, "score": I, "keep": B, "format": FMT,
              "confidence": {"type": "string", "enum": ["high", "medium", "low"]}})}})},
         {"name": "write_section", "strict": True,
          "description": "Write one section of the note, in order. Body is Markdown in the section's format.",
          "input_schema": obj({"title": S, "format": FMT, "body": S,
                               "item_ids": {"type": "array", "items": I}})},
         {"name": "finish", "strict": True,
          "description": "Finish the note: headline, three lines for 'the week in 30 seconds', the storylines "
                         "that connect sections, and the must-read URL.",
          "input_schema": obj({"headline": S, "week_in_30s": {"type": "array", "items": S},
                               "storylines": {"type": "array", "items": obj({"title": S, "connection": S,
                                                                             "sections": {"type": "array", "items": S}})},
                               "must_read_url": S})}]
    if advisor:
        t.insert(0, {"type": "advisor_20260301", "name": "advisor", "model": advisor,
                     "caching": {"type": "ephemeral", "ttl": "5m"}})
    return t


REPORTER_TOOLS = [T_SEARCH, T_READ,
                  {"name": "file_memo", "strict": True,
                   "description": "File your memo once you have checked the lead.",
                   "input_schema": obj({"finding": S, "primary_source_url": S,
                                        "verdict": {"type": "string", "enum": ["confirmed", "partly", "not_supported",
                                                                                "already_known"]},
                                        "corroboration": S,
                                        "quotes": {"type": "array", "items": obj({"url": S, "quote": S})}})}]

EDITOR_BLOCK = """You have access to an `advisor` tool backed by a stronger model, who acts as your editor. It takes NO parameters: when you call advisor(), your entire conversation history is automatically forwarded. The editor sees the task, every tool call you've made, every result you've seen.

Most of this job is mechanical (scanning, reading, scoring), but the week's plan decides the note's quality: which stories matter, which angles to chase, how the week fits together. Call the editor BEFORE substantive work: once you have scanned the tips and drafted your pitch of leads, and before you assign reporters. Call the editor again for the final edit: after the sections are written and before you call finish. Also call when stuck or when reporting changes the story. Do not call the editor item by item.

Give the editor's advice serious weight. If a source you read contradicts a specific point, surface the conflict in one more call rather than silently switching.

"""


def lead_system(advisor: str | None) -> str:
    f = {n: (SKILL / n).read_text() for n in ("interests.md", "taste.yaml")}
    return (EDITOR_BLOCK if advisor else "") + f"""You are the lead writer of a weekly AI newsroom with one reader. Like an investigative journalist, you find the week's best stories in everything that came out between {WINDOW[0]} and {WINDOW[1]}, check them at the source, and write one coherent note.

<interests.md>
{f['interests.md']}
</interests.md>

<taste.yaml>
{f['taste.yaml']}
</taste.yaml>

Formats: field_news (what happened and why it matters), release_notes (versions and the changes that matter, what to upgrade), tutorial (what you'll learn, steps, time needed), research (claim, method, result, limits), deep_dive (problem, design, lessons worth reusing), short_line (opinion, customer story or company news; one line).

How to work:
1. Tips: scan every item below. Use search with short, broad queries for what the list may miss (big releases from labs, follow-ups), then narrow.
2. Pitch: draft 6-8 leads: candidate stories, the angle, and why they matter to this reader.
3. Reporting: give the leads to reporters with assign_reporters (at most {MAX_LEADS} leads in total). You can read pages yourself too (at most {MAX_LEAD_READS} reads). Prefer primary sources (lab posts, papers, release notes, engineering blogs) over aggregators and SEO content.
4. Score every collected item with submit_scores (0-10 with the rubric, plus the taste.yaml votes; keep at most 14, at most 6 stories plus quick links, at most 3 per source, no theme above a third).
5. Write: the note's sections fit what this week holds (a busy format gets a section, a quiet one a line, an empty one is left out). Write each section with write_section, in order: stories first, then a section of quick links. Each story: what happened and why it matters, in its format's shape, with links to primary sources first. Only use facts from what you or the reporters read; mark interpretation as such ("this suggests").
6. Call finish with the headline, the week in 30 seconds, the storylines that connect sections (real links only, never forced) and the must-read. Then end your turn with one line."""


REPORTER_SYSTEM = f"""You are a reporter in a weekly AI newsroom. Chase one lead for the week {WINDOW[0]} to {WINDOW[1]}:
read the full text, trace it to the primary source (the lab's post, paper, release notes or repo), and look for one other source that confirms, adds to or contradicts it. Prefer primary sources over aggregators. Copy quotes exactly, word for word, from pages you read (they are checked by code). Work fast: at most {MAX_REPORTER_TURNS} steps. Then call file_memo."""


# ------------------------------------------------------------------ agents

def stream(client, model: str, advisor: str | None, **kw):
    if model != FABLE:
        kw["thinking"] = {"type": "adaptive"}
    kw.update(model=model, output_config={"effort": EFFORT}, cache_control={"type": "ephemeral"})
    if advisor:
        with client.beta.messages.stream(betas=["advisor-tool-2026-03-01"], **kw) as s:
            return s.get_final_message()
    with client.messages.stream(**kw) as s:
        return s.get_final_message()


def check_quote(q: dict) -> bool:
    page = re.sub(r"\s+", " ", Cache.page_text(q.get("url", ""))).lower()
    quote = re.sub(r"\s+", " ", q.get("quote", "")).strip().lower().strip('"“”')
    return len(quote) >= 15 and quote in page


def run_reporter(client, lead: dict, rec: dict) -> dict:
    msgs = [{"role": "user", "content": json.dumps(lead, ensure_ascii=False)}]
    memo = None
    for _ in range(MAX_REPORTER_TURNS + 2):
        resp = stream(client, REPORTER, None, max_tokens=8000, system=REPORTER_SYSTEM,
                      tools=REPORTER_TOOLS, messages=msgs)
        c, _ = usage_cost(resp.usage, REPORTER)
        with Spend.lock:
            rec["cost_reporters"] += c
        Spend.add(c)
        msgs.append({"role": "assistant", "content": resp.content})
        if resp.stop_reason != "tool_use":
            break
        res = []
        for b in resp.content:
            if b.type != "tool_use":
                continue
            if b.name == "search":
                out = Cache.search(b.input["query"])
            elif b.name == "read":
                out = Cache.read(b.input["url"], 3000)
                with Spend.lock:
                    rec["reporter_reads"] += 1
            else:
                memo = dict(b.input)
                out = "Memo filed. End your turn."
            res.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
        msgs.append({"role": "user", "content": res})
        if memo:
            break
    if not memo:
        memo = {"finding": "Reporter did not file a memo.", "primary_source_url": "", "verdict": "not_supported",
                "corroboration": "", "quotes": []}
    for q in memo.get("quotes", []):
        q["verified"] = check_quote(q)
    memo["lead"] = lead["lead"]
    return memo


def run_cell(cell: int, run: int, items: list[dict]) -> dict:
    import anthropic
    lead_model, advisor = CELLS[cell]
    client = anthropic.Anthropic()
    rec = {"cell": cell, "run": run, "lead": lead_model, "advisor": advisor,
           "label": NAMES[lead_model] + (f" + {NAMES[advisor]} editor" if advisor else " alone"),
           "requests": 0, "cost_lead": 0.0, "cost_advisor": 0.0, "cost_reporters": 0.0,
           "advisor_calls": [], "lead_reads": 0, "reporter_reads": 0, "searches": 0,
           "leads": [], "memos": [], "scores": None, "sections": [], "finish": None,
           "stop": None, "error": None}
    phase = "tips"
    system = [{"type": "text", "text": lead_system(advisor), "cache_control": {"type": "ephemeral"}}]
    rows = "\n".join(json.dumps({"id": it["id"], "source": it["source"], "date": it.get("date"),
                                 "title": it["title"], "url": it["url"],
                                 "excerpt": (it.get("excerpt") or "")[:300]}, ensure_ascii=False) for it in items)
    msgs = [{"role": "user", "content": f"This week's tips: {len(items)} collected items.\n<items>\n{rows}\n</items>"}]
    t0 = time.time()
    try:
        while True:
            spent = rec["cost_lead"] + rec["cost_advisor"] + rec["cost_reporters"]
            if spent >= RUN_CAP or Spend.total >= STUDY_CAP:
                rec["error"] = f"stopped at spend cap (run ${spent:.2f}, study ${Spend.total:.2f})"
                break
            rec["requests"] += 1
            resp = stream(client, lead_model, advisor, max_tokens=32000, system=system,
                          tools=lead_tools(advisor), messages=msgs)
            ex, adv = usage_cost(resp.usage, lead_model)
            rec["cost_lead"] += ex
            rec["cost_advisor"] += adv
            Spend.add(ex + adv)
            rec["stop"] = resp.stop_reason
            msgs.append({"role": "assistant", "content": resp.content})
            res = []
            for b in resp.content:
                if b.type == "server_tool_use" and b.name == "advisor":
                    rec["advisor_calls"].append(phase)
                if b.type != "tool_use":
                    continue
                n = b.name
                if n == "search":
                    rec["searches"] += 1
                    out = Cache.search(b.input["query"])
                elif n == "read":
                    if rec["lead_reads"] >= MAX_LEAD_READS:
                        out = f"Read limit reached ({MAX_LEAD_READS})."
                    else:
                        rec["lead_reads"] += 1
                        out = Cache.read(b.input["url"])
                elif n == "assign_reporters":
                    phase = "reporting"
                    leads = list(b.input.get("leads", []))[: max(0, MAX_LEADS - len(rec["leads"]))]
                    rec["leads"] += leads
                    with cf.ThreadPoolExecutor(REPORTERS_AT_ONCE) as ex_:
                        memos = list(ex_.map(lambda l: run_reporter(client, l, rec), leads))
                    rec["memos"] += memos
                    out = (json.dumps(memos, ensure_ascii=False)[:20000] if memos
                           else f"Lead limit reached ({MAX_LEADS}).")
                elif n == "submit_scores":
                    rec["scores"] = list(b.input.get("items", []))
                    out = "Scores saved."
                elif n == "write_section":
                    phase = "writing"
                    rec["sections"].append(dict(b.input))
                    out = f"Section {len(rec['sections'])} saved."
                elif n == "finish":
                    phase = "done"
                    rec["finish"] = dict(b.input)
                    out = "Note saved. End your turn with one line."
                else:
                    out = "Unknown tool."
                res.append({"type": "tool_result", "tool_use_id": b.id, "content": out})
            if resp.stop_reason == "pause_turn":
                continue
            if resp.stop_reason == "tool_use":
                msgs.append({"role": "user", "content": res})
                continue
            break
    except Exception as e:
        rec["error"] = f"{type(e).__name__}: {e}"[:500]
    rec["seconds"] = round(time.time() - t0)
    rec["cost_total"] = round(rec["cost_lead"] + rec["cost_advisor"] + rec["cost_reporters"], 4)
    q = [x for m in rec["memos"] for x in m.get("quotes", [])]
    rec["quotes"], rec["quotes_verified"] = len(q), sum(1 for x in q if x.get("verified"))
    rec["note"] = render_note(rec)
    (OUT / f"cell{cell}-run{run}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))
    (OUT / f"cell{cell}-run{run}.md").write_text(rec["note"])
    return rec


def render_note(rec: dict) -> str:
    f = rec.get("finish") or {}
    parts = [f"# {f.get('headline') or 'AI weekly (unfinished)'}", ""]
    if f.get("week_in_30s"):
        parts += ["> The week in 30 seconds"] + [f"> - {x}" for x in f["week_in_30s"]] + [""]
    for s in rec.get("sections", []):
        parts += [f"## {s['title']}", f"*{s['format'].replace('_', ' ')}*", "", s["body"].strip(), ""]
    if f.get("storylines"):
        parts += ["## Storylines"] + [f"- **{s['title']}**: {s['connection']}" for s in f["storylines"]] + [""]
    if f.get("must_read_url"):
        parts += [f"Must read: {f['must_read_url']}", ""]
    return "\n".join(parts)


# ------------------------------------------------------------------ judge

JUDGE_RUBRIC = """You are a sceptical editor-in-chief grading one weekly AI note for one reader (described below). Be strict; notes written by models tend to look better than they are. Score each criterion from 0.0 to 1.0:
- factual_accuracy: claims match the reporters' verified quotes and the item excerpts; nothing invented
- citation_quality: links go to primary sources (lab posts, papers, release notes), not aggregators
- story_selection: it found the week's most important stories for this reader, including major releases
- threads: the connections between stories are real and insightful, not forced
- structure: the sections and formats fit what this week actually held; it reads as one coherent note
- reader_fit: it matches the reader's interests and taste
Then give overall (0.0-1.0) and one sentence of reasoning."""


def judge(client, rec: dict, items: list[dict]) -> dict:
    schema = obj({k: {"type": "number"} for k in ("factual_accuracy", "citation_quality", "story_selection",
                                                  "threads", "structure", "reader_fit", "overall")} | {"reason": S})
    evidence = json.dumps([{k: m.get(k) for k in ("lead", "finding", "primary_source_url", "quotes")}
                           for m in rec.get("memos", [])], ensure_ascii=False)[:30000]
    titles = "\n".join(f"- {it['title']} ({it['source']}, {it.get('date')}) {it['url']}" for it in items)
    resp = client.messages.create(
        model=JUDGE, max_tokens=8000,
        system=JUDGE_RUBRIC + "\n\n<reader>\n" + (SKILL / "interests.md").read_text() + "\n</reader>",
        output_config={"effort": EFFORT, "format": {"type": "json_schema", "schema": schema}},
        messages=[{"role": "user", "content": f"<all_items_this_week>\n{titles}\n</all_items_this_week>\n\n"
                   f"<reporter_evidence>\n{evidence}\n</reporter_evidence>\n\n<note>\n{rec['note']}\n</note>"}])
    ex, _ = usage_cost(resp.usage, JUDGE)
    Spend.add(ex)
    try:
        return json.loads("".join(b.text for b in resp.content if b.type == "text")) | {"cost": round(ex, 4)}
    except json.JSONDecodeError:
        return {"error": "judge output was not JSON", "cost": round(ex, 4)}


# ------------------------------------------------------------------ labelling page and score

def load_runs() -> list[dict]:
    return [json.loads(p.read_text()) for p in sorted(OUT.glob("cell*-run*.json"))]


def md_to_html(md: str) -> str:
    out, in_list = [], False
    for line in md.splitlines():
        t = html.escape(line)
        t = re.sub(r"\[([^\]]+)\]\((https?://[^)\s]+)\)", r'<a href="\2" target=_blank>\1</a>', t)
        t = re.sub(r"\*\*([^*]+)\*\*", r"<b>\1</b>", t)
        t = re.sub(r"\*([^*]+)\*", r"<i>\1</i>", t)
        is_li = t.lstrip().startswith(("- ", "&gt; - "))
        if is_li and not in_list:
            out.append("<ul>"); in_list = True
        if not is_li and in_list:
            out.append("</ul>"); in_list = False
        if t.startswith("# "):
            out.append(f"<h3>{t[2:]}</h3>")
        elif t.startswith("## "):
            out.append(f"<h4>{t[3:]}</h4>")
        elif is_li:
            out.append(f"<li>{t.lstrip()[2:] if t.lstrip().startswith('- ') else t.lstrip()[7:]}</li>")
        elif t.startswith("&gt; "):
            out.append(f"<div class=q>{t[5:]}</div>")
        elif t.strip():
            out.append(f"<p>{t}</p>")
    if in_list:
        out.append("</ul>")
    return "\n".join(out)


def build_page(items: list[dict]) -> Path:
    runs = [r for r in load_runs() if r["run"] == 1 and r.get("sections")]
    by_id = {it["id"]: it for it in items}
    keeps, fmts = {}, {}
    for r in runs:
        for s in r.get("scores") or []:
            keeps.setdefault(s["id"], []).append(bool(s["keep"]))
            fmts.setdefault(s["id"], set()).add(s["format"])
    def prio(i):
        k = keeps.get(i, [])
        return (2 * min(sum(k), len(k) - sum(k)) + (len(fmts.get(i, ())) - 1 if any(k) else 0), sum(k))
    label_ids = sorted(by_id, key=prio, reverse=True)[:25]
    random.Random(49).shuffle(label_ids)
    cells = [r["cell"] for r in runs]
    random.Random(2049).shuffle(cells)
    letters = [chr(ord("A") + i) for i in range(len(cells))]
    key = dict(zip(letters, cells))
    (OUT / "blind-key.json").write_text(json.dumps(key, indent=1))
    note_of = {r["cell"]: r["note"] for r in runs}

    fmt_opts = "".join(f"<option value={f}>{f.replace('_', ' ')}</option>" for f in FORMATS)
    item_html = "".join(f"""<div class=item data-id={i}>
<a href="{html.escape(by_id[i]['url'])}" target=_blank>{html.escape(by_id[i]['title'])}</a>
<div class=meta>{html.escape(by_id[i]['source'])} · {by_id[i].get('date') or 'no date'}</div>
<div class=ex>{html.escape((by_id[i].get('excerpt') or '')[:350])}</div>
<label><input type=radio name=k{i} value=keep> keep</label> <label><input type=radio name=k{i} value=skip> skip</label>
<select name=f{i}><option value="">format if kept…</option>{fmt_opts}</select></div>""" for i in label_ids)
    note_html = "".join(f"""<div class=note><div class=nh><b>Note {L}</b>
<select name=pick{L}><option value="">not in my top 3</option><option value=1>1st</option><option value=2>2nd</option><option value=3>3rd</option></select>
<input name=c{L} placeholder="one line (optional)"></div>{md_to_html(note_of[key[L]])}</div>""" for L in letters)
    page = f"""<!doctype html><html><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Newsroom labels</title><style>
:root{{--bg:#fbfaf7;--fg:#1d1d1b;--mut:#6b6a66;--card:#fff;--line:#e4e1da;--acc:#2f5d8a}}
@media (prefers-color-scheme:dark){{:root{{--bg:#191917;--fg:#ecebe7;--mut:#a3a19b;--card:#232320;--line:#3a3935;--acc:#8fb6e0}}}}
body{{background:var(--bg);color:var(--fg);font:15px/1.5 -apple-system,system-ui,sans-serif;margin:0 auto;padding:16px;max-width:1500px}}
a{{color:var(--acc)}} .help{{color:var(--mut);max-width:820px}} .meta{{color:var(--mut);font-size:13px}} .ex{{font-size:13px;margin:6px 0}}
.item,.note{{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:12px;margin:10px 0}}
.notes{{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:12px}}
.note{{max-height:85vh;overflow:auto}} .nh{{position:sticky;top:-12px;background:var(--card);padding:6px 0;border-bottom:1px solid var(--line)}}
.nh input{{width:100%;margin-top:4px}} .q{{border-left:3px solid var(--line);padding-left:8px;color:var(--mut)}}
button{{font-size:16px;padding:8px 16px;margin:16px 0}}
</style></head><body>
<h1>Newsroom study: your judgement</h1>
<p class=help>Part 1 (about 10 min): would you want each item in your note, and in which format? Part 2 (about 20 min): {len(letters)} notes from {len(letters)} setups, shown blind. Pick your top 3: right stories, real threads, a structure that fits the week. Then press Save; it downloads newsroom-labels.json. Your answers are kept in this browser if you close the page.</p>
<h2>Part 1: {len(label_ids)} items</h2>{item_html}
<h2>Part 2: notes</h2><div class=notes>{note_html}</div>
<button id=save>Save labels</button>
<script>
const KEY='newsroom-labels-w49', L={json.dumps(letters)};
function collect(){{const o={{items:{{}},picks:{{}},comments:{{}}}};
document.querySelectorAll('.item').forEach(d=>{{const i=d.dataset.id,k=d.querySelector('input:checked'),f=d.querySelector('select').value;
if(k||f)o.items[i]={{keep:k?k.value==='keep':null,format:f||null}};}});
L.forEach(x=>{{o.picks[x]=document.querySelector('[name=pick'+x+']').value;o.comments[x]=document.querySelector('[name=c'+x+']').value;}});return o;}}
function restore(){{let o=null;try{{o=JSON.parse(localStorage.getItem(KEY)||'null')}}catch(e){{}}if(!o)return;
Object.entries(o.items||{{}}).forEach(([i,v])=>{{if(v.keep!==null){{const r=document.querySelector(`input[name=k${{i}}][value=${{v.keep?'keep':'skip'}}]`);if(r)r.checked=true}}
const s=document.querySelector(`select[name=f${{i}}]`);if(s&&v.format)s.value=v.format;}});
L.forEach(x=>{{const p=document.querySelector('[name=pick'+x+']'),c=document.querySelector('[name=c'+x+']');if(p&&o.picks)p.value=o.picks[x]||'';if(c&&o.comments)c.value=o.comments[x]||'';}});}}
document.addEventListener('change',()=>{{try{{localStorage.setItem(KEY,JSON.stringify(collect()))}}catch(e){{}}}});
document.addEventListener('input',()=>{{try{{localStorage.setItem(KEY,JSON.stringify(collect()))}}catch(e){{}}}});
document.getElementById('save').onclick=()=>{{const b=new Blob([JSON.stringify(collect(),null,1)],{{type:'application/json'}});
const a=document.createElement('a');a.href=URL.createObjectURL(b);a.download='newsroom-labels.json';a.click();}};
restore();
</script></body></html>"""
    p = OUT / "label.html"
    p.write_text(page)
    return p


def score(path: str) -> None:
    labels = json.loads(Path(path).expanduser().read_text())
    key = json.loads((OUT / "blind-key.json").read_text())
    points = {int(key[L]): 4 - int(v) for L, v in labels.get("picks", {}).items() if v}
    q = {int(i): v for i, v in labels.get("items", {}).items()}
    lines = ["# Newsroom study: results", "",
             "| Cell | Lead + editor | Run | Human top-3 pts | Judge overall | Keep right | Format right | "
             "Quotes verified | $ total | $ editor | Editor calls | Leads | Reads | Minutes |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in sorted(load_runs(), key=lambda r: (r["cell"], r["run"])):
        sc = {s["id"]: s for s in r.get("scores") or []}
        kn = sum(1 for i, v in q.items() if v["keep"] is not None and sc.get(i) and bool(sc[i]["keep"]) == v["keep"])
        kt = sum(1 for v in q.values() if v["keep"] is not None)
        fn = sum(1 for i, v in q.items() if v["keep"] and v["format"] and sc.get(i) and sc[i]["format"] == v["format"])
        ft = sum(1 for v in q.values() if v["keep"] and v["format"])
        j = r.get("judge") or {}
        lines.append(f"| {r['cell']} | {r['label']} | {r['run']} | {points.get(r['cell'], 0) if r['run'] == 1 else ''} | "
                     f"{j.get('overall', '')} | {kn}/{kt} | {fn}/{ft} | {r['quotes_verified']}/{r['quotes']} | "
                     f"{r['cost_total']:.2f} | {r['cost_advisor']:.2f} | {len(r['advisor_calls'])} "
                     f"({', '.join(r['advisor_calls']) or '–'}) | {len(r['leads'])} | "
                     f"{r['lead_reads'] + r['reporter_reads']} | {r['seconds'] / 60:.0f} |"
                     + (f" ⚠ {r['error']}" if r.get("error") else ""))
    com = {key[L]: v for L, v in labels.get("comments", {}).items() if v}
    if com:
        lines += ["", "Labeller's comments:"] + [f"- cell {c}: {v}" for c, v in sorted(com.items())]
    lines += ["", "Judge reasons:"] + [f"- cell {r['cell']} run {r['run']}: {(r.get('judge') or {}).get('reason', '')}"
                                       for r in sorted(load_runs(), key=lambda r: (r["cell"], r["run"]))]
    (OUT / "results.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


# ------------------------------------------------------------------ main

def run_cells(pairs: list[tuple[int, int]], items: list[dict]) -> None:
    import anthropic
    Cache.load()
    Spend.total = sum(r["cost_total"] + (r.get("judge") or {}).get("cost", 0) for r in load_runs())
    print(f"{len(pairs)} runs, 4 at a time; study spend so far ${Spend.total:.2f} (cap ${STUDY_CAP})", flush=True)
    client = anthropic.Anthropic()
    with cf.ThreadPoolExecutor(4) as ex:
        futs = [ex.submit(run_cell, c, r, items) for c, r in pairs]
        for f in cf.as_completed(futs):
            rec = f.result()
            if rec.get("sections"):
                rec["judge"] = judge(client, rec, items)
                (OUT / f"cell{rec['cell']}-run{rec['run']}.json").write_text(json.dumps(rec, indent=1, ensure_ascii=False))
            print(f"done cell {rec['cell']} ({rec['label']}) run {rec['run']}: ${rec['cost_total']:.2f}, "
                  f"{rec['seconds'] // 60} min, editor calls {rec['advisor_calls'] or 0}, leads {len(rec['leads'])}, "
                  f"quotes verified {rec['quotes_verified']}/{rec['quotes']}, judge {(rec.get('judge') or {}).get('overall')}"
                  + (f", ERROR {rec['error']}" if rec.get("error") else ""), flush=True)
    print(f"study spend ${Spend.total:.2f}; cache misses fetched live: {Cache.misses}", flush=True)


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "check"
    OUT.mkdir(exist_ok=True)
    if cmd == "collect":
        collect()
        return
    items = load_items()
    if cmd == "check":
        for c, (lead, adv) in CELLS.items():
            tl = lead_tools(adv)
            print(f"cell {c}: lead {lead}, editor {adv}: prompt {len(lead_system(adv))} chars, "
                  f"tools {[t['name'] for t in tl]}")
        blob = json.dumps([lead_tools(OPUS), REPORTER_TOOLS])
        bad = [k for k in ("maxItems", "minItems", "minimum", "maximum", "pattern", "maxLength", "minLength")
               if f'"{k}"' in blob]
        print(f"{len(items)} items; unsupported schema keywords: {bad or 'none'}")
        sect = (SKILL / "interests.md").read_text().split("# Search beyond the sources", 1)[-1]
        print("searches:", [l.strip()[:50] for l in sect.splitlines() if re.match(r"^\d+\.", l.strip())])
        return
    if cmd == "all":
        if not (SNAP / "docs.json").exists():
            build_snapshot()
        run_cells([(c, 1) for c in CELLS], items)
        cmd = "page"
    if cmd == "repeat":
        run_cells([(int(c), 2) for c in sys.argv[2:]], items)
        return
    if cmd == "page":
        print(f"labelling page: {build_page(items)}")
        return
    if cmd == "score":
        score(sys.argv[2] if len(sys.argv) > 2 else "~/Downloads/newsroom-labels.json")


if __name__ == "__main__":
    main()
