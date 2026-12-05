# DSA daily revision (email + Notion)

Every morning you get 1 question (plus 1 backup from a different topic) by email.
Both are logged in a Notion database with **Solved?** and **Topic not studied yet?** checkboxes.
Source of questions: your "Interview specific Question sheet" (`questions.json`, 382 items, 19 topics).

## How it chooses
- Topic is random, but weighted: topics with overdue questions, and topics you haven't seen for a while, are likelier. The last 2 topics are skipped.
- Inside the topic: overdue revisions first, then new questions (sheet order, "Imp" first), so you move through the sheet in order.
- Solved -> comes back after 7, then 30, 90, 180 days. Not solved -> comes back after 3 days.
- Untick/never tick "Solved?" = counted as not solved.
- Topics you never flag are treated as studied. Tick **Topic not studied yet?** on the Main row: that topic is hidden for 1, 2, 4, 8 weeks (repeat flags), then it comes back by itself. Use the backup question that day.

## One-time setup (about 10 minutes)
1. Notion: https://www.notion.so/profile/integrations -> New integration -> copy the secret (NOTION_TOKEN).
2. Create an empty Notion page (e.g. "DSA Revision"), open it -> ... menu -> Connections -> add your integration.
   Copy the page id (the 32 characters at the end of its URL).
3. On your computer: `pip install requests`, then
   `NOTION_TOKEN=secret_xxx python revise.py init <page_id>` -> prints NOTION_DB_ID.
4. Gmail: turn on 2-step verification, create an App Password (Google Account -> Security -> App passwords).
5. Push this folder to a **private** GitHub repo. Settings -> Secrets and variables -> Actions, add:
   NOTION_TOKEN, NOTION_DB_ID, SMTP_USER (your gmail), SMTP_PASSWORD (app password), EMAIL_TO (where to send).
6. Actions tab -> "Daily DSA revision" -> Run workflow to test. The time is set in `.github/workflows/daily.yml` (default 08:00 IST).

Other email provider: set SMTP_HOST as an env var in the workflow. Local dry run (no writes): `python revise.py --dry`.
Note: GitHub pauses scheduled workflows after 60 days with no repo activity; re-enable from the Actions tab if that happens.
