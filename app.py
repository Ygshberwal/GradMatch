import os, sqlite3, hashlib, json, re, secrets
from datetime import datetime, timezone
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse
import requests
from bs4 import BeautifulSoup
from flask import Flask, abort, flash, g, jsonify, redirect, render_template, request, session, url_for
from werkzeug.security import generate_password_hash, check_password_hash

ROOT=Path(__file__).parent
from dotenv import load_dotenv
load_dotenv(ROOT/'.env')
app=Flask(__name__,template_folder='app/templates',static_folder='app/static')
app.config.update(SECRET_KEY=os.getenv('SECRET_KEY','dev-only-change-this'), DATABASE=os.getenv('DATABASE',str(ROOT/'instance/gradmatch.sqlite')), UPLOAD_FOLDER=os.getenv('UPLOAD_FOLDER',str(ROOT/'uploads')), MAX_CONTENT_LENGTH=12*1024*1024, CRON_SECRET=os.getenv('CRON_SECRET'))
app.jinja_env.filters['from_json']=lambda value: json.loads(value or '[]')
NOW=lambda: datetime.now(timezone.utc).isoformat()
SOURCES=[('USA internships','https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/main/README.md','Internship','USA'),('International internships','https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/main/INTERN_INTL.md','Internship','International'),('USA new grad','https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/main/NEW_GRAD_USA.md','Graduate / New Grad','USA'),('International new grad','https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/main/NEW_GRAD_INTL.md','Graduate / New Grad','International')]

def db():
 if 'db' not in g:
  Path(app.config['DATABASE']).parent.mkdir(parents=True,exist_ok=True); g.db=sqlite3.connect(app.config['DATABASE']); g.db.row_factory=sqlite3.Row
 return g.db
@app.teardown_appcontext
def close_db(e=None):
 c=g.pop('db',None)
 if c:c.close()
def init_db():
 c=db(); c.executescript('''CREATE TABLE IF NOT EXISTS users(id INTEGER PRIMARY KEY,email TEXT UNIQUE,password TEXT,created TEXT);
 CREATE TABLE IF NOT EXISTS profiles(user_id INTEGER PRIMARY KEY REFERENCES users(id),experience TEXT DEFAULT '',roles TEXT DEFAULT '[]',markets TEXT DEFAULT '[]',locations TEXT DEFAULT '[]',employment TEXT DEFAULT '[]',additional_preferences TEXT DEFAULT '',resume_path TEXT,resume_text TEXT DEFAULT '',profile_hash TEXT DEFAULT '',last_sync TEXT);
 CREATE TABLE IF NOT EXISTS jobs(id INTEGER PRIMARY KEY,key TEXT UNIQUE,company TEXT,title TEXT,location TEXT,salary TEXT,posted TEXT,age TEXT,employment TEXT,market TEXT,apply_url TEXT,source_url TEXT,description TEXT,first_seen TEXT,last_seen TEXT,last_verified TEXT,status TEXT DEFAULT 'open');
 CREATE TABLE IF NOT EXISTS matches(user_id INTEGER,job_id INTEGER,score INTEGER,category TEXT,why TEXT,skills TEXT,missing TEXT,concerns TEXT,job_hash TEXT,profile_hash TEXT,PRIMARY KEY(user_id,job_id));
 CREATE TABLE IF NOT EXISTS applications(user_id INTEGER,job_id INTEGER,status TEXT DEFAULT 'Interested',saved INTEGER DEFAULT 0,notes TEXT DEFAULT '',follow_up TEXT,PRIMARY KEY(user_id,job_id));
 CREATE TABLE IF NOT EXISTS runs(id INTEGER PRIMARY KEY,started TEXT,finished TEXT,status TEXT,error TEXT,job_count INTEGER DEFAULT 0);''')
 columns={row['name'] for row in c.execute('PRAGMA table_info(profiles)')}
 if 'additional_preferences' not in columns:c.execute("ALTER TABLE profiles ADD COLUMN additional_preferences TEXT DEFAULT ''")
 c.commit()
@app.before_request
def setup():init_db()
def required(fn):
 @wraps(fn)
 def w(*a,**k):
  if not session.get('uid'):return redirect(url_for('login'))
  return fn(*a,**k)
 return w
def clean(s):return BeautifulSoup(s or '','html.parser').get_text(' ',strip=True)
def parse_markdown(text,category,market,source):
 jobs=[]
 for line in text.splitlines():
  if not line.startswith('|') or '---' in line or 'Company' in line:continue
  cells=[x.strip() for x in line.strip().strip('|').split('|')]
  if len(cells)<4:continue
  company,title,location=map(clean,cells[:3]); salary=''; posted=None; age=''
  if category=='Internship' and len(cells)>=6:salary=clean(cells[3]); posting=cells[4];age=clean(cells[5])
  else:posting=cells[3];age=clean(cells[4]) if len(cells)>4 else ''
  links=[a.get('href','') for a in BeautifulSoup(posting,'html.parser').select('a[href]')]
  apply=next((x for x in links if urlparse(x).scheme in ('http','https') and 'imgur.com' not in x),'')
  if not company or not title:continue
  key=hashlib.sha256((company.lower()+'|'+title.lower()+'|'+location.lower()+'|'+apply.lower()).encode()).hexdigest()
  jobs.append(dict(key=key,company=company,title=title,location=location,salary=salary or None,posted=posted,age=age,employment=category,market=market,apply_url=apply or None,source_url=source,description=None))
 return jobs
def fetch_jobs():
 out=[];errors=[]
 for label,url,typ,market in SOURCES:
  try:
   r=requests.get(url,timeout=25);r.raise_for_status();items=parse_markdown(r.text,typ,market,url)
   if not items:raise ValueError('source returned no parseable jobs')
   out.extend(items)
  except Exception as e:errors.append(f'{label}: {e}')
 return out,errors
def norm(s):return re.sub(r'[^a-z0-9+#.]+',' ',(s or '').lower())
def has_known_blocker(concerns):
 text=' '.join(concerns if isinstance(concerns,list) else [str(concerns)]).lower()
 markers=('not eligible','ineligible','does not meet','citizenship required','requires us citizenship','requires citizenship','citizen only','security clearance required','requires security clearance','work authorization required','requires work authorization','location incompatible','must be located in')
 return any(marker in text for marker in markers)
def deterministic(resume,job,profile):
 roles=' '.join(json.loads(profile['roles'])); body=norm(resume); title=norm(job['title']); terms=[x for x in ['python','java','javascript','typescript','react','sql','aws','machine learning','node','backend','frontend','data'] if x in body and x in norm(job['title']+' '+(job.get('description') or ''))]
 preferences=profile['additional_preferences'] if 'additional_preferences' in profile.keys() else ''
 job_context=norm(' '.join(str(job.get(k) or '') for k in ['company','title','location','description']))
 preference_terms={word for word in norm(preferences).split() if len(word)>3 and word not in {'prefer','would','could','should','target','company','location','relocate','relocation','remote','hybrid','onsite','work','jobs','role','roles','willing','open','based'}}
 preference_hits=sorted(preference_terms & set(job_context.split()))
 score=min(95,55+12*len(set(terms))+min(12,4*len(preference_hits))); locations=json.loads(profile['locations']);locmatch=not locations or any(norm(x) in norm(job['location']) for x in locations) or 'remote' in norm(job['location']) or any(norm(x) in norm(job['location']) for x in preference_terms if x in {'relocate','relocation'})
 if not locmatch:score-=18
 why='Role/profile alignment: '+(', '.join(terms) if terms else ('title aligns with desired role' if any(w in title for w in norm(roles).split()) else 'limited direct evidence'))+'. '+(('Additional preference overlap: '+', '.join(preference_hits)+'. ') if preference_hits else '')+('Location aligns.' if locmatch else 'Location may not match preferences.')
 return max(score,0),terms,[],['Job description not provided; eligibility needs manual review'],why
def analyze(resume,job,profile):
 key=os.getenv('AI_API_KEY');base=os.getenv('AI_BASE_URL','https://api.openai.com/v1').rstrip('/')
 if key:
  try:
   payload={'candidate':{'resume':resume[:12000],'experience':profile['experience'],'roles':json.loads(profile['roles']),'markets':json.loads(profile['markets']),'additional_preferences':profile['additional_preferences'] if 'additional_preferences' in profile.keys() else ''},'job':dict(job)}
   instruction='Return JSON only: score integer 0-100, why string, skills array, missing array, concerns array. Compare the candidate with the role and the additional preferences, including target companies, location/relocation flexibility, and work-mode constraints. Do not infer absent facts or treat unknown eligibility as confirmed. Flag unknown eligibility for manual review.'
   r=requests.post(base+'/chat/completions',headers={'Authorization':'Bearer '+key},json={'model':os.getenv('AI_MODEL','gpt-4o-mini'),'response_format':{'type':'json_object'},'messages':[{'role':'system','content':instruction},{'role':'user','content':json.dumps(payload)}]},timeout=40);r.raise_for_status();d=json.loads(r.json()['choices'][0]['message']['content']);score=max(0,min(100,int(d['score'])));skills=d.get('skills',[]);missing=d.get('missing',[]);concerns=d.get('concerns',[]);why=d.get('why','')
  except Exception:score,skills,missing,concerns,why=deterministic(resume,job,profile)
 else:score,skills,missing,concerns,why=deterministic(resume,job,profile)
 return score,'Strong' if score>=70 and not has_known_blocker(concerns) else 'Potential',str(why),json.dumps(skills),json.dumps(missing),json.dumps(concerns)
def run_discovery(user=None):
 c=db();started=NOW();cur=c.execute('INSERT INTO runs(started,status) VALUES(?,?)',(started,'running'));rid=cur.lastrowid;c.commit()
 try:
  jobs,errors=fetch_jobs();seen=NOW()
  for j in jobs:
   c.execute('''INSERT INTO jobs(key,company,title,location,salary,posted,age,employment,market,apply_url,source_url,description,first_seen,last_seen,last_verified,status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET last_seen=excluded.last_seen,last_verified=excluded.last_verified,title=excluded.title,location=excluded.location,salary=excluded.salary,age=excluded.age,apply_url=excluded.apply_url,status='open' ''',tuple(j[k] for k in ['key','company','title','location','salary','posted','age','employment','market','apply_url','source_url','description'])+(seen,seen,seen,'open'))
  users=[user] if user else [r[0] for r in c.execute('SELECT id FROM users')]
  for who in users:
   p=c.execute('SELECT * FROM profiles WHERE user_id=?',(who,)).fetchone()
   if not p or not p['resume_text'] or not json.loads(p['roles']):continue
   provider_tag=('ai:'+os.getenv('AI_BASE_URL','https://api.openai.com/v1')+':'+os.getenv('AI_MODEL','gpt-4o-mini')) if os.getenv('AI_API_KEY') else 'keyword'
   analysis_profile_hash=hashlib.sha256((p['profile_hash']+'|'+provider_tag).encode()).hexdigest()
   for job in c.execute('SELECT * FROM jobs WHERE status="open"').fetchall():
    jhash=hashlib.sha256((job['title']+(job['description'] or '')).encode()).hexdigest()
    existing=c.execute('SELECT profile_hash,job_hash FROM matches WHERE user_id=? AND job_id=?',(who,job['id'])).fetchone()
    if existing and existing['profile_hash']==analysis_profile_hash and existing['job_hash']==jhash:continue
    score,cat,why,skills,missing,concerns=analyze(p['resume_text'],dict(job),p)
    if score<40:
     if existing:c.execute('DELETE FROM matches WHERE user_id=? AND job_id=?',(who,job['id']))
     continue
    c.execute('INSERT OR REPLACE INTO matches VALUES(?,?,?,?,?,?,?,?,?,?)',(who,job['id'],score,cat,why,skills,missing,concerns,jhash,analysis_profile_hash))
    c.execute('INSERT OR IGNORE INTO applications(user_id,job_id) VALUES(?,?)',(who,job['id']))
   c.execute('UPDATE profiles SET last_sync=? WHERE user_id=?',(seen,who))
  c.commit();status='partial' if errors else 'success';c.execute('UPDATE runs SET finished=?,status=?,error=?,job_count=? WHERE id=?',(NOW(),status,'; '.join(errors) or None,len(jobs),rid));c.commit();return len(jobs),errors
 except Exception as e:
  c.rollback();c.execute('UPDATE runs SET finished=?,status="failed",error=? WHERE id=?',(NOW(),str(e),rid));c.commit();return 0,[str(e)]

@app.route('/')
def home():return redirect(url_for('jobs') if session.get('uid') else url_for('login'))
@app.route('/signup',methods=['GET','POST'])
def signup():
 if request.method=='POST':
  try:
   c=db();email=request.form['email'].lower().strip();c.execute('INSERT INTO users(email,password,created) VALUES(?,?,?)',(email,generate_password_hash(request.form['password']),NOW()));who=c.execute('SELECT id FROM users WHERE email=?',(email,)).fetchone()[0];c.execute('INSERT INTO profiles(user_id) VALUES(?)',(who,));c.commit();session['uid']=who;return redirect(url_for('profile'))
  except sqlite3.IntegrityError:flash('That email is already registered.')
 return render_template('auth.html',signup=True)
@app.route('/login',methods=['GET','POST'])
def login():
 if request.method=='POST':
  row=db().execute('SELECT * FROM users WHERE email=?',(request.form['email'].lower().strip(),)).fetchone()
  if row and check_password_hash(row['password'],request.form['password']):session['uid']=row['id'];return redirect(url_for('jobs'))
  flash('Email or password incorrect.')
 return render_template('auth.html',signup=False)
@app.route('/logout')
def logout():session.clear();return redirect(url_for('login'))
@app.route('/profile',methods=['GET','POST'])
@required
def profile():
 c=db();p=c.execute('SELECT * FROM profiles WHERE user_id=?',(session['uid'],)).fetchone()
 if request.method=='POST':
  resume=p['resume_text'];path=p['resume_path'];f=request.files.get('resume')
  if request.form.get('remove_resume'):
   if path:
    try:(Path(app.config['UPLOAD_FOLDER'])/path).unlink(missing_ok=True)
    except OSError:pass
   path=None;resume=''
  if f and f.filename:
   ext=Path(f.filename).suffix.lower()
   if ext not in ('.pdf','.docx'):flash('Resume must be PDF or DOCX.');return redirect(url_for('profile'))
   d=Path(app.config['UPLOAD_FOLDER']);d.mkdir(parents=True,exist_ok=True);name=f'{session["uid"]}-{secrets.token_hex(8)}{ext}';f.save(d/name);path=name
   try:
    if ext=='.pdf':
     import io
     from pypdf import PdfReader
     resume='\n'.join(x.extract_text() or '' for x in PdfReader(io.BytesIO((d/name).read_bytes())).pages)
    else:
     import io
     from docx import Document
     resume='\n'.join(x.text for x in Document(io.BytesIO((d/name).read_bytes())).paragraphs)
   except Exception as e:flash('Could not extract resume: '+str(e));return redirect(url_for('profile'))
  roles=[x.strip() for x in request.form.get('roles','').split(',') if x.strip()];markets=[x.strip() for x in request.form.get('markets','').split(',') if x.strip()];locations=[x.strip() for x in request.form.get('locations','').split(',') if x.strip()];employment=request.form.getlist('employment');experience=request.form.get('experience','');additional_preferences=request.form.get('additional_preferences','').strip()
  ph=hashlib.sha256((resume+experience+json.dumps(roles)+json.dumps(markets)+json.dumps(locations)+json.dumps(employment)+additional_preferences).encode()).hexdigest()
  c.execute('UPDATE profiles SET experience=?,roles=?,markets=?,locations=?,employment=?,additional_preferences=?,resume_path=?,resume_text=?,profile_hash=? WHERE user_id=?',(experience,json.dumps(roles),json.dumps(markets),json.dumps(locations),json.dumps(employment),additional_preferences,path,resume,ph,session['uid']));c.commit();flash('Profile saved. Run discovery to find matches.');return redirect(url_for('profile'))
 return render_template('profile.html',p=p)
@app.route('/jobs')
@required
def jobs():
 q=request.args.get('q','');category=request.args.get('category','');status=request.args.get('status','')
 # Reclassify cached matches too when category rules change, without rerunning AI or replacing tracker data.
 for match in db().execute('SELECT job_id,score,concerns FROM matches WHERE user_id=?',(session['uid'],)).fetchall():
  try:concerns=json.loads(match['concerns'] or '[]')
  except (TypeError,ValueError):concerns=[match['concerns'] or '']
  cat='Strong' if match['score']>=70 and not has_known_blocker(concerns) else 'Potential'
  db().execute('UPDATE matches SET category=? WHERE user_id=? AND job_id=?',(cat,session['uid'],match['job_id']))
 db().commit()
 sql='''SELECT j.*,m.score,m.category,m.why,m.skills,m.missing,m.concerns,a.status AS app_status,a.saved,a.notes,a.follow_up FROM matches m JOIN jobs j ON j.id=m.job_id JOIN applications a ON a.job_id=j.id AND a.user_id=m.user_id WHERE m.user_id=?''';vals=[session['uid']]
 if q:sql+=' AND (j.company LIKE ? OR j.title LIKE ?)';vals += [f'%{q}%',f'%{q}%']
 if category:sql+=' AND m.category=?';vals.append(category)
 if status:sql+=' AND a.status=?';vals.append(status)
 sql+=' ORDER BY m.score DESC,j.first_seen DESC';rows=db().execute(sql,vals).fetchall();p=db().execute('SELECT * FROM profiles WHERE user_id=?',(session['uid'],)).fetchone();last=db().execute('SELECT finished FROM runs WHERE status IN ("success","partial") ORDER BY id DESC LIMIT 1').fetchone()
 return render_template('jobs.html',rows=rows,q=q,category=category,status=status,last=last,p=p,ai_enabled=bool(os.getenv('AI_API_KEY')),ai_model=os.getenv('AI_MODEL','gpt-4o-mini'))
@app.route('/applications')
@required
def applications():return redirect(url_for('jobs',status=request.args.get('status','Applied')))
@app.post('/application/<int:jobid>')
@required
def update_application(jobid):
 c=db()
 if not c.execute('SELECT 1 FROM matches WHERE user_id=? AND job_id=?',(session['uid'],jobid)).fetchone():abort(404)
 current=c.execute('SELECT * FROM applications WHERE user_id=? AND job_id=?',(session['uid'],jobid)).fetchone()
 c.execute('UPDATE applications SET status=?,saved=?,notes=?,follow_up=? WHERE user_id=? AND job_id=?',(request.form.get('status',current['status']),int(bool(request.form['saved'])) if 'saved' in request.form else current['saved'],request.form.get('notes',current['notes']),request.form.get('follow_up',current['follow_up']),session['uid'],jobid));c.commit()
 if request.headers.get('X-Requested-With')=='XMLHttpRequest':return jsonify(ok=True,status=request.form.get('status',current['status']))
 return redirect(request.referrer or url_for('jobs'))
@app.post('/discover')
@required
def discover():
 n,errs=run_discovery(session['uid']);flash(f'Discovery retrieved {n} listings.'+(' Issues: '+'; '.join(errs[:2]) if errs else ''));return redirect(url_for('jobs'))
@app.get('/cron')
def cron():
 if not app.config['CRON_SECRET'] or request.headers.get('Authorization')!='Bearer '+app.config['CRON_SECRET']:abort(401)
 n,errs=run_discovery();return jsonify(jobs=n,errors=errs),(207 if errs else 200)
if __name__=='__main__':app.run(host='0.0.0.0',port=int(os.getenv('PORT',5000)))
