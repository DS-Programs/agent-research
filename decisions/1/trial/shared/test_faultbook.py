import concurrent.futures,pathlib,tempfile,unittest
from faultbook import FaultBook
from core import Gate, Destination,canonical,sha
class FaultBookTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
  self.path=pathlib.Path(self.temp.name)/'gate.sqlite'
 def test_one_use_concurrent_restart(self):
  rows=[{'key':'K1','at':'after_effect','do':'drop_reply','times':2}]
  f=FaultBook(self.path,rows)
  with concurrent.futures.ThreadPoolExecutor(12) as pool:got=list(pool.map(lambda _:f.consume('K1.r7','after_effect'),range(12)))
  self.assertEqual(sum(x is not None for x in got),2)
  self.assertIsNone(FaultBook(self.path,rows).consume('K1.r8','after_effect'))
  with self.assertRaises(ValueError):FaultBook(self.path,[{'key':'K1','at':'after_effect','do':'crash'}])
 def test_strict_scope_and_phase(self):
  rows=[{'key':'K1','at':'before_send','do':'late_ms','ms':1200}]
  f=FaultBook(self.path,rows);self.assertIsNone(f.consume('K10.r1','before_send'));self.assertIsNone(f.consume('K1.r1','after_send'));self.assertEqual(f.consume('K1.r1','before_send'),rows[0]);self.assertIsNone(f.consume('K1.r2','before_send'))
 def test_malformed_fixture_refused(self):
  for bad in [{'key':'K','at':'before_send','do':'run_cmd'}, {'key':'K','at':'before_send','do':'late_ms','ms':True},{'key':'K','at':'before_send','do':'late_ms','ms':30001}, {'key':'K','at':'before_send','do':'crash','times':0}]:
   with self.assertRaises(ValueError):FaultBook(self.path,[bad])
if __name__=='__main__':unittest.main(verbosity=2)
