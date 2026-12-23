"""Pages and postings that were read wrongly in December 2026, so they stay fixed."""
import os,sys,importlib.util as u,imaplib,datetime as D
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
s=u.spec_from_file_location('j',os.path.join(ROOT,'job_scraper.py')); j=u.module_from_spec(s); s.loader.exec_module(j)
from bs4 import BeautifulSoup as B
bad=[]
def check(name,got,want):
    if got!=want: bad.append(name); print('FAIL',name,'got',repr(got),'want',repr(want))
day=lambda n:(D.date.today()-D.timedelta(days=n)).strftime('%b %-d, %Y')
# Media Job Board: no class names to go on, links ending in /apply, year-old listings left up
card=lambda t,i,co,loc,mode,when:f'<article><h3><a href="https://helpmefindjobs.com/jobs/{i}/apply">{t}</a></h3><p><a href="/company/{co.lower().replace(" ","-")}-1a">{co}</a></p><div><span>{loc}</span><span>{mode}</span><span>3.5 mi away</span></div><time>Published {when}</time></article>'
page=card('Copy Editor','eeHVmgVy','The Miami Times','Miami, FL','On-site',day(12))+card('Copywriter','yPYArQpr','TransPerfect Games','Miami, FL','Remote','5 days ago')+card('Deputy Editor','aATcQsMF','Old Paper','Miami, FL','On-site',day(300))+card('Editor','BiNMAfVB','Fortune','New York, NY','Remote',day(3))
got,how=j._from_html(B(page,'html.parser'),'https://mediajobboard.com/search?q=editor','https://mediajobboard.com')
check('media job board',[(x['title'],x['employer'],x['location']) for x in got],[('Copy Editor','The Miami Times','Miami, FL'),('Copywriter','TransPerfect Games','Miami, FL (Remote)'),('Editor','Fortune','New York, NY (Remote)')])
for url,want in [('https://helpmefindjobs.com/jobs/BiNMAfVB/apply',True),('https://ire.users.membersuite.com/community/career-center/job-details/bba604a0-00d3-c8ed-cb06-0b4a668dff95/job-detail',True),('https://www.ire.org/jobs/',False),('https://x.com/jobs/producer',False),('https://x.com/jobs/apply',False),('https://www.mediabistro.com/jobs/3544271017-local-news-reporter',True)]: check(url,j.is_job_url(url),want)
# titles
for t,w in [('EMERGENCY MEDICAL SERVICES COMMUNICATION OPERATOR I',0),('Diagnostic Radiologic Technologist-Picture Archival Communication System (PACS)-Amended',0),('Communications Security (COMSEC) Auditor',0),('Communications Officer',1),('Communications Specialist',1),('Internal Communications Coordinator',1),('Epic Clarity Report Writer',0)]: check(t,j.is_relevant(t,'Baltimore, MD'),bool(w))
# places and employers
check('phoenix',j.locate('Editor, Florida Phoenix • States Newsroom Staff Openings Editor, Florida Phoenix Based in Tallahassee, Florida.','Editor, Florida Phoenix'),'Tallahassee, Florida')
check('sunrise',j.place_match('Amerant Bank Arena, Sunrise, FL')[0],'Miami')
check('mediabistro employer',j.employer_from_page('https://www.mediabistro.com/jobs/1-x','Local News Reporter','Local News Reporter Job in Baltimore, MD USA at Hearst Television Local News Reporter Hearst'),'Hearst Television')
f=lambda e:{'title':'Associate Account Executive, Public Affairs','employer':e,'location':'NY','link':e}
check('one owner',len(j.fuzzy_dedupe([f('BerlinRosen'),f('Orchestra'),f('Prosek Partners')])),2)
check('widget','membersuite' in j.widget_clues(B('<script src="https://ire.membersuite.com/w.js"></script>','html.parser'),''),True)
# IRE's data file
class R:
    status_code=200
    def json(s): return [dict(job_title=t,company='Co',location=m,city=c,state=st,expires_on='2027-01-16T16:28:47.000Z',posting_url='https://ire.users.membersuite.com/'+t) for t,m,c,st in [('Investigative Reporter','Remote','Washington','DC'),('Editorial Fellows','Remote','',''),('News Editor','Hybrid','',''),('Reporter','In-Office','Houston','TX'),('Managing Editor','','New York','NY'),('Fact-Checker','Hybrid','New York','NY')]]
j.fetch=lambda *a,**k:R()
check('ire',[(x['title'],x['location']) for x in j.scrape_board('IRE','x')],[('Investigative Reporter','Washington, DC (Remote)'),('Editorial Fellows','Remote'),('Fact-Checker','New York, NY')])
# Gmail: stray whitespace trimmed, address quoted, encoded login on the second try
tries=[]
class M:
    def __init__(s,h): pass
    def login(s,a,p): tries.append((a,p)); raise imaplib.IMAP4.error('BAD')
    def authenticate(s,how,f): tries.append((how,f(b''))); return 'OK',[]
    def select(s,b,readonly=False): assert readonly
imaplib.IMAP4_SSL=M; j.time.sleep=lambda s:None; j.GMAIL_ADDRESS=' a@b.co\n'; j.GMAIL_APP_PASS='abcd efgh ijkl mnop\n'
j.open_mailbox(); check('gmail',tries,[('"a@b.co"','abcdefghijklmnop'),('PLAIN',b'\0a@b.co\0abcdefghijklmnop')])
print('FAIL' if bad else 'PASS'); sys.exit(bool(bad))
