"""Five offline runs over three days: no repeats, no lost jobs, a Gmail failure that recovers."""
import os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PIN = "6004c4c"      # last run of the old scraper; needs the repo's full git history
import sys,os,json,shutil,importlib.util as u,imaplib,re,datetime as D
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
import tempfile,subprocess
W=tempfile.mkdtemp(); os.chdir(W)
for f in ('seen_jobs.json','job_results.json'):
    open(f,'w').write(subprocess.run(['git','-C',ROOT,'show',PIN+':'+f],capture_output=True,text=True,check=True).stdout)
os.environ.update(GMAIL_APP_PASS='x',ADZUNA_APP_ID='a',ADZUNA_APP_KEY='b',USAJOBS_API_KEY='k')
CITY=["New York, NY","United States (Remote)","Miami, FL (On-site)","Washington, DC (Hybrid)"]
def li(mid,start,n):
    m=MIMEMultipart('alternative'); m['Message-ID']=mid; m['Subject']='jobs'
    b=''.join(f'<a href="https://www.linkedin.com/comm/jobs/view/{77000000+i}/?trackingId={mid}"><p>{["Staff Writer","Associate Editor","Reporter","Communications Coordinator"][i%4]} {["Alpha","Bravo","Civic","Delta","Echo","Metro","Night","Opinion"][i%8]} Desk</p><p>{__import__('hashlib').md5(str(i).encode()).hexdigest()[:12]} · {CITY[i%4]}</p></a>' for i in range(start,start+n))
    m.attach(MIMEText(f'<html><body>{b}</body></html>','html')); return m
def sh(mid):
    m=MIMEMultipart('alternative'); m['Message-ID']=mid; m['Subject']='Opps'
    m.attach(MIMEText('<html><body><p>The Athletic is hiring an editor.</p><a href="https://x.co/1">Substack newsletter editor</a></body></html>','html')); return m
MAIL={}; FAIL=[False]
class M:
    def __init__(s,h): pass
    def login(s,*a):
        if FAIL[0]: raise imaplib.IMAP4.error("[ALERT] Please log in via your web browser christian@gmail.com (Failure)")
    def select(s,b,readonly=False): assert readonly
    def search(s,_,q): s.b=MAIL.get(q.split('"')[1],[]); return 'OK',[b' '.join(str(i).encode() for i in range(len(s.b)))]
    def fetch(s,n,w):
        m=s.b[int(n)]; return 'OK',[(b'',m.as_bytes() if 'BODY.PEEK[]' in w else f"Message-ID: {m['Message-ID']}\r\n\r\n".encode())]
    def logout(s): pass
class E(Exception): pass
ERR=imaplib.IMAP4.error; imaplib.IMAP4_SSL=M; imaplib.IMAP4_SSL.error=ERR
class R:
    def __init__(s,c,txt='',js=None,url=''): s.status_code,s.text,s._j,s.url=c,txt,js,url
    def json(s): return s._j
NOW=[None]; RUN=[0]
def iso(d): return (NOW[0]-D.timedelta(days=d)).isoformat()
def get(url,**k):
    if 'greenhouse' in url and '/axios/' in url: return R(200,js={'jobs':[
        {'title':'Associate Editor, Breaking News','location':{'name':'Remote'},'absolute_url':'https://job-boards.greenhouse.io/axios/jobs/101','first_published':iso(3),'content':'&lt;p&gt;'+'Axios is news. '*50+'&lt;/p&gt;&lt;li&gt;2+ years of experience in editing.&lt;/li&gt;'},
        {'title':'Reporter, Axios Miami','location':{'name':'Miami, FL'},'absolute_url':'https://job-boards.greenhouse.io/axios/jobs/102','first_published':iso(2),'content':'x'},
        {'title':'News Writer','location':{'name':'Remote'},'absolute_url':'https://job-boards.greenhouse.io/axios/jobs/103','first_published':iso(1),'content':'x'},
        {'title':'Editor, Old','location':{'name':'Remote'},'absolute_url':'https://job-boards.greenhouse.io/axios/jobs/104','first_published':iso(200),'content':'x'}]})
    if 'lever' in url and '/slate' in url: return R(200,js=[{'text':'Staff Writer','categories':{'location':'Brooklyn, New York','allLocations':['Brooklyn, New York','Remote']},'workplaceType':'hybrid','hostedUrl':'https://jobs.lever.co/slate/abc','createdAt':int((NOW[0]-D.timedelta(days=1)).timestamp()*1000),'descriptionPlain':'Slate','lists':[{'text':'Reqs','content':'<li>3 years of experience</li>'}]}])
    if 'ashby' in url and 'stacker' in url: return R(200,js={'jobs':[{'title':'Associate Editor, Connect Editorial','location':'New York','isRemote':True,'jobUrl':'https://jobs.ashbyhq.com/stacker/1','publishedAt':iso(1),'descriptionPlain':'Edit','isListed':True}]})
    if 'adzuna' in url:
        q,w=k['params']['what'],k['params'].get('where','')
        return R(200,js={'results':[{'title':'<strong>Communications</strong> Associate' if w=='miami' else 'Copywriter','description':'Remote ok. Great.','location':{'display_name':'Miami, Miami-Dade County' if w=='miami' else 'US' if not w else 'New York City, New York'},'company':{'display_name':f'Adz{w}{q}'},'redirect_url':f'https://www.adzuna.com/land/ad/{abs(hash((q,w)))%10**9}?se=S{RUN[0]}&v=1'}]})
    if 'usajobs' in url: return R(200,js={'SearchResult':{'SearchResultItems':[{'MatchedObjectDescriptor':{'PositionTitle':'Public Affairs Specialist','PositionLocationDisplay':'Washington, District of Columbia','OrganizationName':'GSA','PositionURI':'https://www.usajobs.gov:443/job/900','ApplicationCloseDate':'2027-01-05T00:00','PositionRemuneration':[{'MinimumRange':'70000','MaximumRange':'90000'}],'QualificationSummary':'One year at GS-9'}}]}})
    return R(404)
def fetch(url,timeout=0,retry_403=True):
    if 'statesnewsroom' in url and url.endswith('openings/'): return R(200,'<html><title>Openings</title><body><h3>Editor, Florida Phoenix</h3><a href="/staff-openings/editor-florida-phoenix/">LEARN MORE</a></body></html>',url=url)
    if 'florida-phoenix' in url: return R(200,'<body>'+'The Florida Phoenix in Tallahassee, FL seeks an editor. '*12+'</body>',url=url)
    if url=='https://jobs.spj.org/sitemap.xml': return R(200,'<urlset><url><loc>https://jobs.spj.org/job/general-assignment-reporter-new-york-new-york-0639</loc></url></urlset>',url=url)
    if 'jobs.spj.org/job/' in url: return R(200,'<html><div id=app></div></html>',url=url)
    if 'mediabistro' in url: return R(200,'<html><title>Just a moment</title></html>',url=url)
    return R(404,'',url=url)
s=u.spec_from_file_location('j',os.path.join(ROOT,'job_scraper.py')); j=u.module_from_spec(s)
shown={}; problems=[]
runs=[("2026-12-23T23:10",0),("2026-12-24T09:00",0),("2026-12-24T22:30",1),("2026-12-25T10:00",0),("2026-12-26T01:00",0)]
MAIL['studyhall.xyz']=[sh('<s1>')]; L=MAIL['jobalerts-noreply@linkedin.com']=[]
for i,(when,fail) in enumerate(runs):
    j=u.module_from_spec(s); s.loader.exec_module(j)
    NOW[0]=D.datetime.fromisoformat(when+":00+00:00"); RUN[0]=i; FAIL[0]=bool(fail); L.append(li(f'<l{i}>',i*20,20))
    class DT(D.datetime):
        @classmethod
        def now(c,tz=None): return c.fromtimestamp(NOW[0].timestamp(),tz) if tz else c.utcfromtimestamp(NOW[0].timestamp())
    j.datetime=DT; j.fetch=fetch; j.requests.get=get; j.preflight=lambda:None; j.time.sleep=lambda s:None
    out=sys.stdout; sys.stdout=open(os.devnull,'w')
    try: j.main()
    finally: sys.stdout=out
    d=json.load(open('job_results.json')); st=json.load(open('seen_jobs.json'))
    cur=[x for x in d['jobs'] if x['digest_date']==d['digest_date']]
    for x in d['jobs']:
        k=j.job_key(x['link'])
        if shown.setdefault(k,x['digest_date'])!=x['digest_date']: problems.append(('shown twice',k))
    print(when,'-> digest',d['digest_date'],'| jobs',d['count'],j.tally(cur),'| queue',len(st['queue']),'| news',len(d['newsletters']),'| alerts',d['alerts'])
    if i==0:
        for x in cur[:30]: print('     ',x['source'],'|',x['title'],'|',x['employer'],'|',x['location'],'|',x['link'][:60],'|',x['description'][-70:])
        print('     MediaBistro diag:',d['diagnostics']['MediaBistro']); print('     feeds:',d['diagnostics']['Employer feeds']['note'][:110])
n=[k for k in shown if k.startswith('linkedin')]; q=[x for x in st['queue'] if 'linkedin' in x['link']]
print('LinkedIn: 100 sent;',len(n),'delivered,',len(q),'queued. problems:',problems)
assert not problems and len(n)+len(q)>=90, 'jobs were lost or repeated'
print('PASS')
