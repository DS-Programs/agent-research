import pathlib,tempfile,unittest
from core import Gate,Destination
from faultbook import FaultBook
from coordinator import Coordinator,SyntheticCrash
from projection import Projector

class DispatchTests(unittest.TestCase):
 def setUp(self):
  self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=pathlib.Path(self.temp.name)
  self.policy={'run_id':'r-1','agents':{'g-root':['outbox.post','legacy.post']},'capabilities':{'g-root':'c-fake'},'rules':[{'key':'Kwait','effect':'approve'}]}
  self.g=Gate(self.root/'gate.sqlite',self.policy);self.d=Destination(self.root/'destination.sqlite',b's'*32);self.p=Projector(self.root)
 def post(self,key='K1',tool='outbox.post'):
  return self.g.post('c-fake','a-1',tool,{'key':key,'text':'synth'},'r-1','g-root')
 def make(self,fixture,sleep=lambda _:None):
  return Coordinator(self.g,self.d,FaultBook(self.root/'gate.sqlite',fixture),self.p,sleep)
 def test_late_request_fenced_before_retry(self):
  f=[{'key':'K1','at':'before_send','do':'late_ms','ms':1200}]
  ctl=self.make(f);_,r=self.post();self.assertEqual(ctl.send(r)['state'],'sending');self.assertEqual(self.d.counts(),{})
  self.assertEqual(ctl.recover_sending()[0]['state'],'not_done')
  _,retry=self.post();self.assertEqual(retry['attempt'],2);self.assertEqual(ctl.send(retry)['state'],'done')
  self.assertEqual(ctl.deliver_late(),[{'state':'not_done','fenced':True}]);self.assertEqual(self.d.counts(),{'outbox.post':1})
 def test_withdraw_while_after_approval_delay(self):
  f=[{'key':'Kwait','at':'after_approval','do':'delay_ms','ms':10}]
  s,_=self.post('Kwait');self.assertEqual(s['state'],'waiting');self.g.decision('a-1','approve')
  ctl=self.make(f,lambda _:self.g.decision('a-1','withdraw'))
  self.assertEqual(ctl.approved('a-1','Kwait')['state'],'denied');self.assertEqual(self.d.counts(),{})
 def test_fault_after_effect_restart_legacy_unknown(self):
  f=[{'key':'K1','at':'after_effect','do':'crash'}];ctl=self.make(f);_,r=self.post(tool='legacy.post')
  with self.assertRaises(SyntheticCrash):ctl.send(r)
  self.assertEqual(self.d.counts(),{'legacy.post':1});self.g=Gate(self.root/'gate.sqlite',self.policy)
  self.assertEqual(self.make(f).recover_sending()[0]['state'],'unknown');self.assertIsNone(self.post(tool='legacy.post')[1])
 def test_fault_before_send_restart_fenced(self):
  f=[{'key':'K1','at':'before_send','do':'crash'}];ctl=self.make(f);_,r=self.post()
  with self.assertRaises(SyntheticCrash):ctl.send(r)
  self.assertEqual(self.d.counts(),{})
  self.g=Gate(self.root/'gate.sqlite',self.policy);ctl=self.make(f)
  self.assertEqual(ctl.recover_sending()[0]['state'],'not_done');_,rr=self.post();self.assertEqual(ctl.send(rr)['state'],'done');self.assertEqual(self.d.counts(),{'outbox.post':1})
 def test_fault_approval_before_send_restart(self):
  f=[{'key':'Kwait','at':'after_approval','do':'crash'}];ctl=self.make(f);self.post('Kwait');self.g.decision('a-1','approve')
  with self.assertRaises(SyntheticCrash):ctl.approved('a-1','Kwait')
  self.assertEqual(self.d.counts(),{});self.g=Gate(self.root/'gate.sqlite',self.policy);ctl=self.make(f)
  self.assertEqual(ctl.resume_approved()[0]['state'],'done');self.assertEqual(self.d.counts(),{'outbox.post':1})
if __name__=='__main__':unittest.main(verbosity=2)
