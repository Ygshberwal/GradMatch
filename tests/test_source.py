import unittest
from app import parse_markdown, deterministic, has_known_blocker
class SourceTests(unittest.TestCase):
 def test_markdown_parse_actual_format(self):
  text='| Company | Position | Location | Salary | Posting | Age |\n|---|---|---|---|---|---|\n| <a href="https://x.com"><strong>Acme</strong></a> | Backend Engineer Intern | Bengaluru, India | ₹30k | <a href="https://jobs.x.com/1"><img src="apply.png"></a> | 2d |'
  result=parse_markdown(text,'Internship','International','https://source')
  self.assertEqual(len(result),1);self.assertEqual(result[0]['company'],'Acme');self.assertEqual(result[0]['apply_url'],'https://jobs.x.com/1');self.assertIsNone(result[0]['posted'])
 def test_duplicate_key_and_unknowns(self):
  base='| Company | Position | Location | Posting | Age |\n|---|---|---|---|---|\n| Acme | SWE Intern | Remote - USA | <a href="https://jobs.x.com/1">Apply</a> | 1d |'
  a=parse_markdown(base,'Graduate / New Grad','USA','source')[0];b=parse_markdown(base,'Graduate / New Grad','USA','source')[0]
  self.assertEqual(a['key'],b['key']);self.assertIsNone(a['salary']);self.assertIsNone(a['posted'])
 def test_unknown_information_does_not_block_strong_classification(self):
  self.assertFalse(has_known_blocker(['Job description unavailable; eligibility needs manual review']))
  self.assertTrue(has_known_blocker(['Role requires US citizenship; candidate eligibility uncertain']))
if __name__=='__main__':unittest.main()
