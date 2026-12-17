import unittest, tempfile, os
from app import app, run_discovery
import app as module
class AppFlow(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.NamedTemporaryFile(delete=False);self.tmp.close();app.config.update(TESTING=True,DATABASE=self.tmp.name,UPLOAD_FOLDER=tempfile.mkdtemp());self.client=app.test_client()
  self.original=module.fetch_jobs
  module.fetch_jobs=lambda:([dict(key='fixture1',company='Example Co',title='Software Engineer Intern',location='India',salary=None,posted=None,age='2d',employment='Internship',market='International',apply_url='https://jobs.example.org/1',source_url='https://github.com/source',description=None)],[])
 def tearDown(self):module.fetch_jobs=self.original;os.unlink(self.tmp.name)
 def test_isolated_account_tracker_and_refresh_preservation(self):
  self.client.post('/signup',data={'email':'one@example.com','password':'long-password'})
  profile_page=self.client.get('/profile')
  self.assertEqual(profile_page.status_code,200)
  self.assertIn(b'name="additional_preferences"',profile_page.data)
  self.client.post('/profile',data={'experience':'Fresher','roles':'Software Engineer','markets':'India','locations':'India','employment':['Internship'],'additional_preferences':'Prefer Acme; Bengaluru preferred, willing to relocate to Pune.'})
  with app.app_context():
   from app import db
   saved=db().execute('SELECT additional_preferences FROM profiles WHERE user_id=?',(1,)).fetchone()[0]
   self.assertIn('relocate to Pune',saved)
   db().execute("UPDATE profiles SET resume_text='Python Java software engineering',profile_hash='fixture' WHERE user_id=?",(1,));db().commit()
  with self.client.session_transaction() as s:who=s['uid']
  with app.app_context():self.assertEqual(run_discovery(who)[0],1)
  r=self.client.get('/jobs');self.assertIn(b'Example Co',r.data)
  self.client.post('/application/1',data={'status':'Applied','notes':'follow up'})
  saved=self.client.post('/application/1',data={'status':'Interested'},headers={'X-Requested-With':'XMLHttpRequest'})
  self.assertEqual(saved.json,{'ok':True,'status':'Interested'})
  with app.app_context():run_discovery(who)
  with app.app_context():
   from app import db
   application=db().execute('SELECT status,notes FROM applications WHERE user_id=? AND job_id=?',(who,1)).fetchone()
   self.assertEqual(application['status'],'Interested')
   self.assertEqual(application['notes'],'follow up')
  self.client.get('/logout');self.assertEqual(self.client.get('/jobs').status_code,302)
