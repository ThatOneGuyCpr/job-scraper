"""Location reading, checked against real JournalismJobs and Maryland pages from the repo history."""
import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIN = "6004c4c"      # last run of the old scraper; needs the repo's full git history
import json,subprocess,importlib.util as u
s=u.spec_from_file_location('j',os.path.join(ROOT,'job_scraper.py')); j=u.module_from_spec(s); s.loader.exec_module(j)
git=lambda *a: subprocess.run(['git','-C',ROOT,*a],capture_output=True,text=True).stdout
seen={}
for h in git('log',PIN,'--format=%h','--','job_results.json').split():
    for x in json.loads(git('show',f'{h}:job_results.json') or '{}').get('jobs',[]):
        if x.get('description') and not x.get('from_email') and ('journalismjobs' in x['link'] or 'MD/' in x['link']): seen[x['link']]=x
bad=0
for x in seen.values():
    e=j.employer_from_link(x['link'],x['title']); w=j.locate(x['description'],x['title'],e); ok=bool(w) and j.location_ok(w); bad+=not ok
    print('KEEP' if ok else 'drop','|',x['location'],'->',w,'|',x['title'][:40],'|',e[:30])
print(len(seen),'pages,',bad,'were wrongly passed as local/remote')
