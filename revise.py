#!/usr/bin/env python3
"""Daily DSA revision: picks 1 main + 1 backup question, logs both to Notion, emails you.

State lives in the Notion database itself (no other storage):
  - tick "Solved?" on a question once you've solved it
  - tick "Topic not studied yet?" on a row if you haven't studied that topic; the topic is
    snoozed (1, 2, 4, 8 weeks on repeated flags) and comes back later automatically.
Commands:  python revise.py init <notion_parent_page_id>   (one time: creates the database)
           python revise.py [--dry]                         (daily run)
"""
import json, os, random, smtplib, sys
from collections import defaultdict
from datetime import date, datetime, timedelta
from email.mime.text import MIMEText
from zoneinfo import ZoneInfo

import requests

TZ = ZoneInfo(os.getenv("TZ_NAME", "Asia/Kolkata"))
REVISION_GAPS = [7, 30, 90, 180]   # days after 1st, 2nd, 3rd... consecutive solve
RETRY_GAP = 3                      # days after an unsolved attempt
SNOOZE_GAPS = [7, 14, 28, 56]      # days a "not studied yet" topic is hidden
AVOID_LAST_N_TOPICS = 2

# ---------------------------------------------------------------- Notion
NOTION = "https://api.notion.com/v1"
def _h():
    return {"Authorization": f"Bearer {os.environ['NOTION_TOKEN']}",
            "Notion-Version": "2022-06-28", "Content-Type": "application/json"}

def init_db(parent_page_id):
    body = {"parent": {"type": "page_id", "page_id": parent_page_id},
            "title": [{"type": "text", "text": {"content": "DSA Daily Revision"}}],
            "properties": {
                "Question": {"title": {}}, "Date": {"date": {}},
                "Topic": {"select": {}}, "Role": {"select": {}},
                "Link": {"url": {}}, "Solved?": {"checkbox": {}},
                "Topic not studied yet?": {"checkbox": {}},
                "QID": {"rich_text": {}}}}
    r = requests.post(f"{NOTION}/databases", headers=_h(), json=body); r.raise_for_status()
    print("Created. NOTION_DB_ID =", r.json()["id"])

def fetch_history(db_id):
    rows, cursor = [], None
    while True:
        body = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
        r = requests.post(f"{NOTION}/databases/{db_id}/query", headers=_h(), json=body)
        r.raise_for_status(); data = r.json()
        for p in data["results"]:
            pr = p["properties"]
            d = (pr["Date"]["date"] or {}).get("start")
            qid = "".join(t["plain_text"] for t in pr["QID"]["rich_text"])
            if not d or not qid: continue
            rows.append({"qid": qid, "date": date.fromisoformat(d[:10]),
                         "topic": (pr["Topic"]["select"] or {}).get("name", ""),
                         "role": (pr["Role"]["select"] or {}).get("name", "Main"),
                         "solved": pr["Solved?"]["checkbox"],
                         "not_studied": pr["Topic not studied yet?"]["checkbox"]})
        if not data.get("has_more"): return rows
        cursor = data["next_cursor"]

def create_row(db_id, q, role, day):
    props = {"Question": {"title": [{"text": {"content": q["title"][:200]}}]},
             "Date": {"date": {"start": day.isoformat()}},
             "Topic": {"select": {"name": q["topic"][:90].replace(",", " ")}},
             "Role": {"select": {"name": role}},
             "QID": {"rich_text": [{"text": {"content": q["id"]}}]}}
    if q["url"]: props["Link"] = {"url": q["url"]}
    r = requests.post(f"{NOTION}/pages", headers=_h(),
                      json={"parent": {"database_id": db_id}, "properties": props})
    r.raise_for_status(); return r.json()["url"]

# ---------------------------------------------------------------- selection logic
def topic_state(history, today):
    """-> (snoozed topics, topics whose snooze just ended)"""
    by = defaultdict(list)
    for r in history:
        if r["date"] < today: by[r["topic"]].append(r)
    snoozed, comeback = set(), set()
    for t, rows in by.items():
        streak, last = 0, None
        for r in sorted(rows, key=lambda x: x["date"]):
            if r["not_studied"]: streak += 1; last = r["date"]
            elif r["role"] == "Main": streak = 0   # asked again, not flagged -> studied
        if streak and today < last + timedelta(days=SNOOZE_GAPS[min(streak - 1, 3)]):
            snoozed.add(t)
        elif streak: comeback.add(t)   # snooze over, not asked again yet -> bring it back soon
    return snoozed, comeback

def question_state(history, today):
    """-> {qid: due_date or None(no valid attempt yet)} and last-asked date"""
    by = defaultdict(list)
    for r in history:
        if r["date"] >= today or r["not_studied"]: continue
        if r["role"] == "Backup" and not r["solved"]: continue   # unused backup: ignore
        by[r["qid"]].append(r)
    due, last = {}, {}
    for qid, rows in by.items():
        rows.sort(key=lambda x: x["date"]); streak = 0
        for r in rows: streak = streak + 1 if r["solved"] else 0
        l = rows[-1]; last[qid] = l["date"]
        due[qid] = l["date"] + timedelta(days=REVISION_GAPS[min(streak - 1, 3)] if streak else RETRY_GAP)
    return due, last

def candidate(qs, due, last, today):
    """best question inside one topic: overdue first, then new (important first), then soonest due"""
    overdue = sorted([q for q in qs if q["id"] in due and due[q["id"]] <= today], key=lambda q: due[q["id"]])
    if overdue: return overdue[0], 3
    new = [q for q in qs if q["id"] not in due]
    if new: return sorted(new, key=lambda q: (not q["important"], not q["url"], q["num"]))[0], 1
    return min(qs, key=lambda q: due[q["id"]]), 0

def pick(questions, history, today, rng=random):
    snoozed, comeback = topic_state(history, today)
    due, last = question_state(history, today)
    topics = defaultdict(list)
    for q in questions: topics[q["topic"]].append(q)
    last_main = {}
    for r in history:
        if r["role"] == "Main" and r["date"] < today: last_main[r["topic"]] = max(r["date"], last_main.get(r["topic"], r["date"]))
    recent = [r["topic"] for r in sorted((r for r in history if r["role"] == "Main" and r["date"] < today),
                                         key=lambda r: r["date"])][-AVOID_LAST_N_TOPICS:]
    def choose(exclude):
        opts = []
        for t, qs in topics.items():
            if t in snoozed or t in exclude: continue
            q, score = candidate(qs, due, last, today)
            n_due = sum(1 for x in qs if x["id"] in due and due[x["id"]] <= today)
            idle = min((today - last_main[t]).days if t in last_main else 28, 28) / 7   # neglected topics float up
            opts.append((t, q, 1 + 2 * n_due + score + idle + (6 if t in comeback else 0)))
        if not opts: return None
        fresh = [o for o in opts if o[0] not in recent] or opts
        return rng.choices(fresh, weights=[o[2] for o in fresh])[0]
    main = choose(set())
    backup = choose({main[0]}) if main else None
    return (main and main[1]), (backup and backup[1])

# ---------------------------------------------------------------- email
def send_mail(main, backup, notion_url, today):
    def line(q): return f"{q['title']}  [{q['topic']} · {q['platform']}]\n{q['url'] or '(concept - revise it, no link)'}"
    body = (f"DSA revision for {today:%a %d %b %Y}\n\nTODAY'S QUESTION\n{line(main)}\n\n"
            f"BACKUP (if you haven't studied that topic yet)\n{line(backup) if backup else '-'}\n\n"
            f"Log + checkboxes: {notion_url}\n"
            "Not studied the topic? Tick 'Topic not studied yet?' on the Main row in Notion and do the backup.\n"
            "Tick 'Solved?' when done.")
    msg = MIMEText(body); msg["Subject"] = f"DSA today: {main['title']} ({main['topic']})"
    msg["From"] = os.environ["SMTP_USER"]; msg["To"] = os.environ.get("EMAIL_TO", os.environ["SMTP_USER"])
    with smtplib.SMTP_SSL(os.getenv("SMTP_HOST", "smtp.gmail.com"), 465) as s:
        s.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"]); s.send_message(msg)

def main():
    if len(sys.argv) > 2 and sys.argv[1] == "init": return init_db(sys.argv[2])
    dry = "--dry" in sys.argv
    today = datetime.now(TZ).date()
    questions = json.load(open(os.path.join(os.path.dirname(__file__), "questions.json"), encoding="utf-8"))
    db = os.environ["NOTION_DB_ID"]; history = fetch_history(db)
    if not os.getenv("FORCE") and any(r["date"] == today and r["role"] == "Main" for r in history):
        return print("Already sent today.")
    m, b = pick(questions, history, today)
    if not m: return print("No eligible topic (all snoozed?).")
    print("MAIN  :", m["topic"], "|", m["title"]); print("BACKUP:", b and (b["topic"] + " | " + b["title"]))
    if dry: return
    url = create_row(db, m, "Main", today)
    if b: create_row(db, b, "Backup", today)
    send_mail(m, b, url, today)

if __name__ == "__main__": main()
