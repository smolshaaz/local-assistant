"""CPU-only contract tests; never load models or execute assistant tools."""
import json, subprocess, sys, tempfile, time, unittest
from pathlib import Path
from unittest.mock import patch
from build import HERE, validate_call
from evaluate import parse, score
import run

class PackTests(unittest.TestCase):
    def test_schema_rejects_wrong_types_and_names(self):
        for c in [{'name':'set_volume','arguments':{'percent':True}}, {'name':'set_volume','arguments':{'percent':101}}, {'name':'delete_everything','arguments':{}}, {'name':'set_volume','arguments':{'percent':10,'extra':0}}]:
            with self.assertRaises(AssertionError): validate_call(c,'media')
    def test_reject_cross_lane(self):
        with self.assertRaises(AssertionError): validate_call({'name':'open_app','arguments':{'app':'Safari'}},'chat')
    def test_family_separation(self):
        seen={}; ids=set()
        for l in (HERE/'curriculum.jsonl').read_text().splitlines():
            e=json.loads(l); self.assertNotIn(e['id'],ids); ids.add(e['id'])
            self.assertEqual(seen.setdefault(e['family'],e['split']),e['split'])
    def test_malformed_and_bare_calls_not_chat(self):
        for s in ['<tool_call>{bad}</tool_call>', '<tool_call>{"name":"open_app"}', 'open_app Safari', '{"name":"open_app","arguments":{"app":"Safari"}}']:
            self.assertIsNone(parse(s),s)
        self.assertEqual(parse('Safari is open.'),[])
        self.assertEqual(parse('<tool_call>{"name":"set_volume","arguments":{"percent":20}}</tool_call>'),[{'name':'set_volume','arguments':{'percent':20}}])
    def test_subprocess_failures_propagate(self):
        nap=time.sleep
        with tempfile.TemporaryDirectory() as d, patch.object(run,'swap',return_value=0), patch.object(run,'active_services',return_value=False), patch.object(run.time,'sleep',side_effect=lambda _:nap(.01)):
            with self.assertRaises(RuntimeError): run.guard([sys.executable,'-c','raise SystemExit(7)'],Path(d)/'fail.log',768,10)
    def test_swap_watchdog_stops_own_child(self):
        nap=time.sleep
        with tempfile.TemporaryDirectory() as d, patch.object(run,'swap',side_effect=[0,1000]), patch.object(run.time,'sleep',side_effect=lambda _:nap(.02)):
            with self.assertRaisesRegex(RuntimeError,'Swap grew'): run.guard([sys.executable,'-c','import time; time.sleep(30)'],Path(d)/'swap.log',768,10)
            self.assertIsNotNone(run.CHILD.poll())
    def test_total_swap_ceiling_stops_own_child(self):
        nap=time.sleep
        with tempfile.TemporaryDirectory() as d, patch.object(run,'swap',side_effect=[3000,3100]), patch.object(run.time,'sleep',side_effect=lambda _:nap(.02)):
            with self.assertRaisesRegex(RuntimeError,'Total swap'): run.guard([sys.executable,'-c','import time; time.sleep(30)'],Path(d)/'total.log',1536,10)
            self.assertIsNotNone(run.CHILD.poll())
    def test_service_contention_stops_own_child(self):
        nap=time.sleep
        with tempfile.TemporaryDirectory() as d, patch.object(run,'swap',return_value=0), patch.object(run,'active_services',return_value=True), patch.object(run.time,'sleep',side_effect=lambda _:nap(.02)):
            with self.assertRaisesRegex(RuntimeError,'services restarted'): run.guard([sys.executable,'-c','import time; time.sleep(30)'],Path(d)/'service.log',768,10)
            self.assertIsNotNone(run.CHILD.poll())
if __name__=='__main__': unittest.main()
