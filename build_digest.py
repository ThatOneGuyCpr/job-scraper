"""
DIGEST BUILDER: turns job_results.json plus Claude's scores into the morning's files.

The scheduled task downloads this next to job_results.json and runs:

    python3 build_digest.py show FILE   prints today's jobs to score. FILE holds the
                                        page's recent days, so repeats can be skipped
    python3 build_digest.py build       reads scores.json, writes the two files below
    python3 build_digest.py problem "What went wrong"

    day.json                      the day's record for the Job list page
    job_digest_YYYY-MM-DD.html    the attachment

Claude only decides scores and reasons. Links, sources and layout come from the
collected data, so a link can't be mistyped and both files always agree.
"""
import hashlib, html, json, re, sys
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

TOP = 15            # the most jobs one day may add to the page and the attachment
LABELS = [(9, "#1a7a1a", "#e8f4e8", "Excellent match"), (7, "#2a6099", "#e9eff7", "Strong match"),
          (5, "#8a6200", "#faf1de", "Worth a look"), (0, "#8b8794", "#f1f0f3", "Long shot")]
FIXABLE = ("title", "employer", "location", "deadline")


def now():
    return datetime.now(timezone.utc)


def today():
    return now().astimezone(ZoneInfo("America/New_York")).date().isoformat()


def short_id(text):
    return hashlib.sha1(text.encode()).hexdigest()[:12]


# ---- repeats -------------------------------------------------------------
# The same opening often arrives twice: from LinkedIn and a job board, or from
# Study Hall and then the employer. The scraper can't catch those, because it
# never sees newsletter listings or the employer names corrected during scoring.
# The page holds both, so today's jobs are compared with what's already there.

FILLER = set("the a an of and for in at to inc llc co company corp corporation group usa us".split())


def words(text):
    text = re.sub(r"\([^)]*\)|\b20\d\d\b", " ", (text or "").lower().replace("&", " and "))
    return {w[:-1] if len(w) > 4 and w.endswith("s") and not w.endswith("ss") else w
            for w in re.findall(r"[a-z0-9]+", text)} - FILLER


VAGUE = words("remote united states hybrid on site new city location not given metropolitan area county office "
              "florida maryland virginia california texas district columbia or anywhere")


def places(text):
    """The cities in a location. States are left out: Miami and Winter Park are both in Florida."""
    text = re.sub(r"\bd\.c\.|\bdc\b", "washington", (text or "").lower())
    text = re.sub(r"\bnyc\b|\bn\.y\.c\.|brooklyn|manhattan|queens", "york", text)
    return {w for w in words(text) if len(w) > 2} - VAGUE


def same_place(a, b):
    """False only when both name a city and none of them match."""
    a, b = places(a), places(b)
    return not a or not b or bool(a & b)


def compare(a, b):
    """"same", "maybe" or "" for two listings."""
    ta, tb, ea, eb = words(a["title"]), words(b["title"]), words(a["employer"]), words(b["employer"])
    if not ta or not tb:
        return ""
    if ea and eb and ta == tb and (ea <= eb or eb <= ea):
        return "same" if same_place(a["location"], b["location"]) else "maybe"
    if not (ea and eb):                         # one of them has no employer listed
        return "maybe" if ta == tb and len(ta) >= 3 else ""
    xa, xb = ta | ea, tb | eb                   # "Staff Editor, Intelligencer" at Vox Media
    small, big = sorted((xa, xb), key=len)      # and "Staff Editor" at Intelligencer
    return "maybe" if len(small) >= 3 and small <= big and same_place(a["location"], b["location"]) else ""


def find_repeat(job, others):
    maybe = None
    for o in others:
        if o["id"] == job["id"]:
            return "same", o
        verdict = compare(job, o)
        if verdict == "same":
            return "same", o
        if verdict and not maybe:
            maybe = o
    return ("maybe", maybe) if maybe else ("", None)


def read_page(path):
    """The page's earlier days, from the file the database tool saved."""
    out = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                row = json.JSONDecoder().raw_decode(line[line.index("{"):])[0]
            except ValueError:
                continue
            day = row.get("data", row)
            if day.get("date") and day["date"] != today():
                out += [{**{k: j.get(k) or "" for k in ("id", "title", "employer", "location")},
                         "date": day["date"]} for j in day.get("jobs", [])]
    return sorted(out, key=lambda j: j["date"], reverse=True)


def on_page():
    try:
        with open("page.json", encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def load():
    """Today's jobs, newsletters and alerts. Exits with a plain reason if there's nothing usable."""
    try:
        with open("job_results.json", encoding="utf-8") as f:
            data = json.load(f)
        made = datetime.fromisoformat(data["generated"])
    except (OSError, ValueError, KeyError) as e:
        sys.exit(f"STOP: job_results.json could not be read ({type(e).__name__}). The download may have failed.")
    if made.tzinfo is None:
        made = made.replace(tzinfo=timezone.utc)
    alerts, hours = [str(a) for a in data.get("alerts", [])], (now() - made).total_seconds() / 3600
    if hours > 48:
        sys.exit(f"STOP: the job collection hasn't run for {hours:.0f} hours, so there is nothing new. Something is broken on GitHub.")
    if hours > 36:
        alerts.insert(0, f"Job collection is a day behind. It last ran {hours:.0f} hours ago.")
    jobs = [j for j in data.get("jobs", []) if j.get("digest_date") == today()]
    news = [n for n in data.get("newsletters", []) if n.get("digest_date") == today()]
    for j in jobs:
        j.setdefault("id", short_id(j["link"]))
    if not jobs and not news:
        sys.exit("STOP: the collection ran but found no jobs or newsletters for today. " + " ".join(alerts))
    return jobs, news, alerts, data["generated"]


def show(path=None):
    jobs, news, alerts, made = load()
    try:
        page = read_page(path) if path else []
    except OSError:
        page = []
    with open("page.json", "w", encoding="utf-8") as f:
        json.dump(page, f)
    if not page:
        print("WARNING: no page history was read, so repeats from earlier days can't be caught.")
    print(f"DATE {today()} | collected {made} | {len(jobs)} jobs | {len(news)} newsletters")
    for a in alerts:
        print("ALERT:", a)
    for j in jobs:
        verdict, old = find_repeat({k: j.get(k) or "" for k in ("id", "title", "employer", "location")}, page)
        if verdict == "same":
            print(f"SKIPPED, already on the page {old['date']}: {j['title']} | {j.get('employer') or ''}")
            continue
        print(f"\n[{j['id']}] {j['title']} | {j.get('employer') or 'employer unknown'} | "
              f"{j.get('location') or 'location unknown'} | {j['source']}\n  {j.get('description') or 'No description.'}")
        if verdict:
            print(f"  POSSIBLE REPEAT of {old['date']}: {old['title']} | {old['employer']} | {old['location']}")
    for n in news:
        print(f"\nNEWSLETTER {n['source']}: {n.get('subject', '')}\n{n.get('body', '')}")


def merge(jobs, picks, page=()):
    """Collected jobs plus Claude's scores. Refuses to guess when something is missing."""
    everyone = {j["id"] for j in jobs}
    jobs = [j for j in jobs if find_repeat({k: j.get(k) or "" for k in ("id", "title", "employer", "location")},
                                           page)[0] != "same" or j["id"] in picks.get("scores", {})]
    scores, drop, out = picks.get("scores", {}), set(picks.get("drop", [])), []
    known = {j["id"] for j in jobs}
    stray = (set(scores) | drop) - everyone
    if stray:
        sys.exit(f"FIX scores.json: these ids aren't in today's jobs: {', '.join(sorted(stray))}")
    missing = known - set(scores) - drop
    if missing:
        sys.exit(f"FIX scores.json: no score for {', '.join(sorted(missing))}")
    for j in jobs:
        if j["id"] in drop:
            continue
        s = scores[j["id"]]
        row = {k: j.get(k) or "" for k in ("id", "title", "employer", "location", "source", "link")}
        row.update({"deadline": "", **{k: s[k] for k in FIXABLE if s.get(k)}})
        out.append((row, s))
    for x in picks.get("extra", []):
        row = {k: x.get(k) or "" for k in ("title", "employer", "location", "source", "deadline")}
        row.update(link="", id=short_id("|".join(re.sub(r"[^a-z0-9]+", " ", row[k].lower()).strip()
                                                  for k in ("source", "title", "employer"))))
        out.append((row, x))
    for row, s in out:
        n = s.get("score")
        if not isinstance(n, int) or isinstance(n, bool) or not 1 <= n <= 10 or not s.get("reason"):
            sys.exit(f"FIX scores.json: {row['title']} needs a whole-number score from 1 to 10 and a reason")
        if row["deadline"] and not re.fullmatch(r"\d{4}-\d\d-\d\d", row["deadline"]):
            sys.exit(f"FIX scores.json: the deadline for {row['title']} must look like 2027-01-05")
        row.update(score=n, reason=s["reason"])
    # Best first, and a copy with a link beats a newsletter's copy of the same job
    kept, unsure = [], []
    for row, s in sorted(out, key=lambda x: (-x[0]["score"], not x[0]["link"])):
        for where in (page, kept):
            verdict, old = find_repeat(row, where)
            if verdict == "same" or (verdict and not s.get("new")):
                break
        if verdict == "same":
            print(f"Left out, already listed: {row['title']} | {row['employer']}")
        elif verdict and not s.get("new"):
            unsure.append(f"{row['title']} at {row['employer']} looks like {old['title']} at {old['employer']}")
        else:
            kept.append(row)
    if unsure:
        sys.exit("FIX scores.json: possible repeats. Drop each one, or add \"new\": true if it's truly a "
                 "different opening:\n  " + "\n  ".join(unsure))
    return kept


def best(rows, limit=TOP):
    """The top jobs. When several tie for the last places, favor sources with fewer in."""
    out, rest = [], sorted(rows, key=lambda r: -r["score"])
    while rest and len(out) < limit:
        tied = [r for r in rest if r["score"] == rest[0]["score"]]
        have = lambda r: sum(o["source"] == r["source"] for o in out)
        pick = min(tied, key=have)
        out.append(pick)
        rest.remove(pick)
    return out


def source_name(s):
    return "Company hiring page" if s == "Employer feeds" else s


def block(j):
    e = lambda v: html.escape(str(v), quote=True)
    color, bg, label = next(x[1:] for x in LABELS if j["score"] >= x[0])
    ok = j["link"].startswith(("https://", "http://"))
    title = (f'<a class="title" href="{e(j["link"])}" target="_blank" rel="noopener">{e(j["title"])}</a>' if ok
             else f'<span class="title">{e(j["title"])}</span>')
    d = j["deadline"] and datetime.fromisoformat(j["deadline"])
    return "\n".join(x for x in (
        '<div class="job">', f'<div class="score" style="color:{color}"><div class="num">{j["score"]}</div><div class="out">/ 10</div></div>',
        '<div class="body">', title + (f'<span class="employer"> &middot; {e(j["employer"])}</span>' if j["employer"] else ""),
        f'<span class="where">{e(j["location"])}</span>',
        f'<div class="tags"><span class="tag" style="background:{bg};color:{color}">{label}</span>'
        + (f'<span class="tag tag-deadline">Closes {d:%B} {d.day}</span>' if d else "") + "</div>",
        f'<p class="why">{e(j["reason"])}</p>',
        f'<div class="meta">via {e(source_name(j["source"]))} <span class="dot">&middot;</span> '
        + (f'<a href="{e(j["link"])}" target="_blank" rel="noopener">Open posting &rarr;</a></div><div class="rawurl">{e(j["link"])}</div>'
           if ok else f'See the {e(j["source"])} email</div>'), "</div></div>") if x)


def write_day(date, made, alerts, jobs):
    with open("day.json", "w", encoding="utf-8") as f:
        json.dump({"date": date, "generated": made, "alerts": alerts, "jobs": jobs}, f, indent=1)


def build():
    jobs, _, alerts, made = load()
    try:
        with open("scores.json", encoding="utf-8") as f:
            scored = merge(jobs, json.load(f), on_page())
    except (OSError, ValueError) as e:
        sys.exit(f"FIX scores.json: {e}")
    if not on_page():
        alerts.append("Today's list wasn't checked against earlier days, so some jobs may be repeats.")
    day, top = today(), best(scored)
    write_day(day, made, alerts, top)
    when = datetime.fromisoformat(day)
    page = TEMPLATE
    for k, v in (("{{DATE}}", f"{when:%A, %B} {when.day}, {when.year}"), ("{{COUNT}}", str(len(top))),
                 ("{{SOURCES}}", html.escape(", ".join(dict.fromkeys(source_name(j["source"]) for j in top)))),
                 ("{{JOBS}}", "\n".join(map(block, top)) or '<p class="empty">No new listings cleared the filters today.</p>')):
        page = page.replace(k, v)
    with open(f"job_digest_{day}.html", "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Wrote day.json and job_digest_{day}.html with the best {len(top)} of {len(scored)} new jobs.")
    for a in alerts:
        print("ALERT:", a)


TEMPLATE = '''<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Job Digest</title><style>
*{box-sizing:border-box}
body{margin:0;padding:24px 16px;background:#f6f5f8;font-family:Georgia,'Iowan Old Style',serif;color:#1a1a2e;line-height:1.5}
.wrap{max-width:680px;margin:0 auto}
.masthead{background:#1a1a2e;color:#fff;padding:26px 28px;border-radius:10px 10px 0 0}
.masthead h1{margin:0;font-size:23px;letter-spacing:-.2px}
.masthead p{margin:7px 0 0;opacity:.78;font-size:13px;font-family:-apple-system,BlinkMacSystemFont,'Segoe UI',sans-serif}
.sheet{background:#fff;padding:4px 28px 28px;border-radius:0 0 10px 10px}
.opennote{font-size:12px;color:#6d6878;background:#f6f5f8;border-left:3px solid #c9c5d2;padding:9px 13px;margin:18px 0 4px;border-radius:0 5px 5px 0;font-family:-apple-system,BlinkMacSystemFont,sans-serif}
.job{padding:20px 0;border-bottom:1px solid #eceaf1;display:flex;gap:18px}
.job:last-child{border-bottom:none}
.score{flex:0 0 54px;text-align:center;padding-top:2px}
.score .num{font-size:27px;font-weight:700;line-height:1}
.score .out{font-size:9px;letter-spacing:.8px;text-transform:uppercase;font-family:-apple-system,BlinkMacSystemFont,sans-serif;opacity:.7}
.body{flex:1 1 auto;min-width:0}
.title{font-size:16px;font-weight:700;text-decoration:none;color:#1a1a2e}
.title:hover{text-decoration:underline}
.employer{font-size:15px}
.where{display:block;font-size:13px;color:#8b8794;margin-top:3px;font-family:-apple-system,BlinkMacSystemFont,sans-serif}
.tags{margin:9px 0 6px}
.tag{display:inline-block;font-size:11px;padding:3px 10px;border-radius:11px;margin:0 6px 4px 0;font-family:-apple-system,BlinkMacSystemFont,sans-serif}
.tag-deadline{background:#fdeceb;color:#b8362c}
.why{font-size:13.5px;color:#55505e;font-style:italic;margin:4px 0 8px}
.meta{font-size:12px;color:#8b8794;font-family:-apple-system,BlinkMacSystemFont,sans-serif}
.meta a{color:#3d6fb4;text-decoration:none}
.dot{margin:0 7px;opacity:.5}
.rawurl{font-family:ui-monospace,Menlo,Consolas,monospace;font-size:10.5px;color:#a8a4b0;margin-top:5px;word-break:break-all;user-select:all}
.empty{text-align:center;color:#8b8794;padding:56px 20px;font-size:15px}
.colophon{text-align:center;font-size:11.5px;color:#8b8794;margin:22px 0 0;line-height:1.7;font-family:-apple-system,BlinkMacSystemFont,sans-serif}
@media(max-width:520px){.job{gap:12px}.score{flex-basis:44px}.score .num{font-size:22px}.sheet,.masthead{padding-left:18px;padding-right:18px}}
</style></head><body><div class="wrap">
<div class="masthead"><h1>Daily Job Digest</h1>
<p>{{DATE}} &middot; {{COUNT}} listings &middot; ranked by fit</p></div>
<div class="sheet">
<p class="opennote">Links not clickable in preview? Download this file and open it
in a browser, or copy the grey URL under any listing.</p>
{{JOBS}}
</div>
<p class="colophon">{{SOURCES}}<br>
Miami &middot; New York &middot; DMV &middot; Remote &nbsp;|&nbsp; associate and coordinator level<br>
Collected from job boards, company hiring pages and email alerts.</p>
</div></body></html>'''

if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else ""
    if what == "show":
        show(sys.argv[2] if len(sys.argv) > 2 else None)
    elif what == "build":
        build()
    elif what == "problem" and len(sys.argv) > 2:
        write_day(today(), now().isoformat(timespec="seconds"), [sys.argv[2]], [])
        print("Wrote day.json with the problem and no jobs.")
    else:
        sys.exit(__doc__)
