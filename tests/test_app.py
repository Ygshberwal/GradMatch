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
  self.client.post('/profile',data={'experience':'Fresher','roles':'Software Engineer','markets':'India','locations':'India','employment':['Internship']})
  with app.app_context():
   from app import db
   db().execute("UPDATE profiles SET resume_text='Python Java software engineering',profile_hash='fixture' WHERE user_id=?",(1,));db().commit()
  with self.client.session_transaction() as s:who=s['uid']
  with app.app_context():self.assertEqual(run_discovery(who)[0],1)
  r=self.client.get('/jobs');self.assertIn(b'Example Co',r.data)
  self.client.post('/application/1',data={'status':'Applied','notes':'follow up'})
  with app.app_context():run_discovery(who)
  self.assertIn(b'Applied',self.client.get('/jobs').data)
  self.client.get('/logout');self.assertEqual(self.client.get('/jobs').status_code,302)
