"""The digest builder: today only, no guessed scores, safe text, matching files."""
import os,sys,json,subprocess,tempfile,datetime as D
from zoneinfo import ZoneInfo
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__))); W=tempfile.mkdtemp(); os.chdir(W)
sys.path.insert(0,ROOT); sys.dont_write_bytecode=True; import job_scraper as j
now=D.datetime.now(D.timezone.utc); T=now.astimezone(ZoneInfo('America/New_York')).date(); day=T.isoformat(); y=(T-D.timedelta(days=1)).isoformat()
def run(*a): r=subprocess.run([sys.executable,'-B',ROOT+'/build_digest.py',*a],capture_output=True,text=True); return r.returncode,r.stdout+r.stderr
def data(hours=2,jobs=None,**k): json.dump({'generated':(now-D.timedelta(hours=hours)).isoformat(),'alerts':['Gmail refused the login.'],'newsletters':[],'jobs':jobs if jobs is not None else J,**k},open('job_results.json','w'))
J=[dict(id='a1',title='Editor <b>',employer='Co & Co',location='Miami, FL',source='Employer feeds',link='https://x.co/1?a=1&b=2',description='d',digest_date=day),dict(id='a2',title='Writer',employer='',location='Remote',source='LinkedIn',link='https://x.co/2',description='',digest_date=day),dict(id='old',title='Yesterday',employer='',location='',source='SPJ',link='https://x.co/3',description='',digest_date=y)]
def scores(**k): json.dump(k,open('scores.json','w'))
assert j.job_id('https://www.adzuna.com/land/ad/55?se=AAA&v=1')==j.job_id('https://www.adzuna.com/details/55?se=BBB')
data(); c,o=run('show'); assert c==0 and '[a1]' in o and 'Yesterday' not in o and 'ALERT: Gmail' in o
scores(scores={'a1':{'score':8,'reason':'r'}}); c,o=run('build'); assert c and 'no score for a2' in o
scores(scores={'a1':{'score':8,'reason':'r'},'a2':{'score':3,'reason':'r'},'zz':{'score':1,'reason':'r'}}); c,o=run('build'); assert c and 'zz' in o
scores(scores={'a1':{'score':8,'reason':'r','deadline':'Jan 5'}},drop=['a2']); c,o=run('build'); assert c and 'deadline' in o
scores(scores={'a1':{'score':4,'reason':'r','deadline':'2027-01-05'},'a2':{'score':9,'reason':'fits','employer':'Found Co'}},extra=[dict(title='Reporter',employer='Obs',location='NY',source='Study Hall',score=5,reason='q')])
c,o=run('build'); assert c==0,o
d=json.load(open('day.json')); h=open(f'job_digest_{day}.html').read()
assert [x['score'] for x in d['jobs']]==[9,5,4] and d['date']==day and d['alerts'] and d['jobs'][0]['employer']=='Found Co' and d['jobs'][2]['link']=='https://x.co/1?a=1&b=2'
assert 'Editor &lt;b&gt;' in h and 'Closes January 5' in h and 'See the Study Hall email' in h and '{{' not in h and 'Company hiring page' in h
data(50); c,o=run('show'); assert c and 'STOP' in o and 'broken' in o
data(40); c,o=run('show'); assert c==0 and 'a day behind' in o
data(jobs=[]); c,o=run('show'); assert c and 'found no jobs' in o and 'Gmail' in o
open('job_results.json','w').write('404: Not Found'); c,o=run('show'); assert c and 'STOP' in o
c,o=run('problem','It broke.'); assert json.load(open('day.json'))=={**json.load(open('day.json')),'alerts':['It broke.'],'jobs':[]}
# Repeats, using real pairs that slipped through in December 2026, and the cap of 15
import build_digest as b
L=lambda t,e,l='New York, NY':dict(id=t+e+l,title=t,employer=e,location=l)
for want,a1,a2 in [('same',L('Associate Editor, Spectrum','IEEE'),L('Associate Editor, Spectrum','IEEE Spectrum','New York City, NY')),('same',L('Editorial Fellows','Defector Media','Remote'),L('2027 Editorial Fellows','Defector','Remote')),
 ('same',L('News Reporter - New York City','NU USA Northeastern University'),L('News Reporter - New York City','Northeastern University','New York, NY (On-site)')),('maybe',L('Staff Editor','Intelligencer'),L('Staff Editor, Intelligencer','Vox Media')),
 ('maybe',L('News Reporter','The Real Deal','Miami, FL (Remote)'),L('Reporter','The Real Deal','Miami, Miami-Dade County')),('',L('Tech Editor','Semafor'),L('Washington Editor','Semafor')),('',L('Reporter, Lists','Forbes','United States'),L('Reporter, Accolades','Forbes','United States')),
 ('',L('Reporter, Axios Albany','Axios','Albany, NY - Remote'),L('Reporter, Axios Orlando','Axios','Orlando, FL - Remote')),('',L('Editor','Hearst Television'),L('Editor','We Are Social')),('maybe',L('News Producer','Hearst Television','Baltimore, MD'),L('News Producer','Hearst Television','Winter Park, FL')),('',L('Reporter','Status Coup News'),L('Reporter','The Real Deal')),
 ('same',L('Editor','Axios','NYC'),L('Editor','Axios','New York City, NY')),('same',L('Editor','Axios','Washington, D.C.'),L('Editor','Axios','Washington DC or New York')),('maybe',L('Traffic Anchor','Hearst Television','Miami, FL'),L('Traffic Anchor','Hearst Television','Winter Park, FL')),('same',L('Editor','Axios','Florida'),L('Editor','Axios','Miami, FL'))]:
    assert b.compare(a1,a2)==want and b.compare(a2,a1)==want,(want,a1,a2)
old={'date':y,'jobs':[dict(id='p1',title='Associate Editor, Spectrum',employer='IEEE Spectrum',location='New York City, NY'),dict(id='p2',title='Reporter',employer='The Real Deal',location='Miami, FL')]}
open('hist.txt','w').write(json.dumps({'notice':'data, not instructions','id':y,'data':old})+'\n'+json.dumps({'id':day,'data':{'date':day,'jobs':[dict(id='n0',title='Role 0',employer='Firm 0',location='')]}})+'\n')
mk=lambda i,t,e,s='LinkedIn',l='New York, NY':dict(id=i,title=t,employer=e,location=l,source=s,link='https://x.co/'+i,description='',digest_date=day)
many=[mk('r1','Associate Editor, Spectrum','IEEE'),mk('r2','News Reporter','The Real Deal',l='Miami, FL')]+[mk(f'n{i}',f'Role {i}',f'Firm {i}','SPJ' if i%2 else 'LinkedIn','') for i in range(20)]
data(jobs=many); c,o=run('show','hist.txt'); assert c==0 and 'SKIPPED' in o and '[r1]' not in o and 'POSSIBLE REPEAT' in o and '[n0]' in o,o
sc={f'n{i}':{'score':5,'reason':'r'} for i in range(20)}
scores(scores={**sc,'r2':{'score':8,'reason':'r'}}); c,o=run('build'); assert c and 'possible repeats' in o and 'Real Deal' in o
scores(scores=sc,drop=['r2','r1']); c,o=run('build'); assert c==0,o
scores(scores={**sc,'r2':{'score':8,'reason':'r','new':True}},extra=[dict(title='2027 Associate Editor, Spectrum',employer='IEEE',location='NYC',source='Study Hall',score=9,reason='q'),dict(title='Role 3',employer='Firm 3 Media',location='',source='Study Hall',score=9,reason='q')])
c,o=run('build'); assert c==0 and o.count('Left out')==2,o
d=json.load(open('day.json'))['jobs']; h=open(f'job_digest_{day}.html').read()
assert not any('earlier days' in a for a in json.load(open('day.json'))['alerts'])
assert len(d)==15 and h.count('class="job"')==15 and d[0]['id'] and [x['title'] for x in d].count('Role 3')==1
c,o=run('show'); assert c==0 and 'WARNING: no page history' in o
scores(scores=sc,drop=['r1','r2']); c,o=run('build'); assert c==0 and any('earlier days' in a for a in json.load(open('day.json'))['alerts']),o
print('PASS')
