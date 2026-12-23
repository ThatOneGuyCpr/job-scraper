"""Every job the old scraper delivered, run through the current filters, plus fixed cases."""
import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIN = "6004c4c"      # last run of the old scraper; needs the repo's full git history
import json,subprocess,importlib.util as u,re
s=u.spec_from_file_location('j',os.path.join(ROOT,'job_scraper.py')); j=u.module_from_spec(s); s.loader.exec_module(j)
git=lambda *a: subprocess.run(['git','-C',ROOT,*a],capture_output=True,text=True).stdout
seen={}
for h in git('log',PIN,'--format=%h','--','job_results.json').split():
    for x in json.loads(git('show',f'{h}:job_results.json') or '{}').get('jobs',[]): seen[x['link']]=x
J=list(seen.values()); rej=[x for x in J if not j.is_relevant(x['title'],x.get('location',''))]
print(len(J),'delivered jobs;',len(rej),'now filtered out:')
for x in rej: print('   ',x['title'][:75],'|',(x.get('location') or '')[:45])
print('\nSLUGS')
for l in ["https://jobs.spj.org/job/general-assignment-reporter-new-york-new-york-0639","https://jobs.spj.org/job/breaking-news-reporter-bethesda-maryland-0631","https://jobs.prsa.org/job/communications-marketing-associate-washington-dc-district-of-columbia-3600","https://jobs.prsa.org/job/communications-specialist-reno-nevada-3676","https://jobs.prsa.org/job/public-relations-coordiantor-new-york-new-york-3681","https://www.idealist.org/en/job/3035b83e5b3d4347bc29493a24fd8dd9-press-secretary-groundwork-collaborative-washington","https://jobs.spj.org/job/freelance-community-news-reporters-multiple-u-s-markets-0642","https://jobs.spj.org/job/investigative-reporter-san-diego-san-diego-california-0643"]:
    a,b=j.split_slug(l); print('  ',a,'|',b,'|',j.is_relevant(a,b))
print('\nEMPLOYERS')
for l,t in [("https://www.journalismjobs.com/1694515-congressional-beat-reporter-stars-and-stripes","Congressional beat reporter"),("https://www.journalismjobs.com/1694258-deputy-politics-editorbreaking-news-the-washington-times","Deputy Politics Editor/Breaking News"),("https://www.journalismjobs.com/1672647-federal-policy-reporter-inside-washington-publishers","Federal Policy Reporter")]: print('  ',j.employer_from_link(l,t))
print('\nCASES')
T=[("Real Estate Reporter","New York, NY",1),("Telecommunications Specialist","Fort Meade, Maryland",0),("Internal Communications Specialist","Miami, FL",1),("Editor","Dallas, TX (Hybrid)",0),("Editor","Remote, United Kingdom",0),("Editor","London, England",0),("Reporter, News","Remote (West Coast preferred)",1),("Publicist","New York City",1),("Communication Specialist","Tampa, FL",1),("Editor","Charleston, West Virginia",0),("Editor","Arlington, VA",1),("Editor","Arlington, TX",0),("Culture Editor","Miami, FL or New York City, NY",1),("Technology Reporter","United States",1),("Account Coordinator, Public Affairs","New York, N.Y.",1),("Sales Content Associate","Miami, FL",0),("Producer","Houston, Texas, United States",0),("Editor","Washington D.C.",1),("Staff Editor","Washington, DC, New York, NY, or Remote",1),("Reporter","Vancouver, WA",0),("Editorial Intern","New York, NY",0),("Public Information Officer","Annapolis, MD",1),("News Editor","New England, ND",0)]
bad=[c for c in T if bool(j.is_relevant(c[0],c[1]))!=bool(c[2])]; print('  ',len(T)-len(bad),'of',len(T),'pass',bad)
print('\nEXCERPT:',j.excerpt("We are a newsroom. "*60+"You have 5+ years of experience in editing. We like dogs very much here. The salary range is $70,000 to $85,000. "+"Filler text here. "*40+"Applicants must reside in the New York area.")[-190:])
