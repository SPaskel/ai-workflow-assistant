import asyncio
import contextlib
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from ai_workflow_assistant import demo, workflow as service, view

class Tests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.home=Path(self.temp.name)
        self.root=self.home/".ai-workflow-assistant-demo"
    def tearDown(self):
        self.temp.cleanup()
    def step(self):
        # Block actual network connection entry points during demo workflow.
        with patch("socket.create_connection",side_effect=AssertionError("network")), \
             patch("socket.socket.connect",side_effect=AssertionError("network")), \
             patch("socket.socket.connect_ex",side_effect=AssertionError("network")):
            return demo.advance(self.root)
    def status(self):
        return view.read_status(self.root,"demo")
    def test_full_flow_restart_and_no_duplicate(self):
        self.assertEqual(self.status()["state"],"not_initialized")
        expected=["DRAFT_READY","SIMULATED_SMTP_ACCEPTED","SIMULATED_RECEIPT_VERIFIED","SIMULATED_CONFIRMED","CORE_FLOW_COMPLETE"]
        for stage in expected:
            self.assertEqual(self.step(),stage)
        self.assertTrue(self.status()["complete"])
        self.assertEqual(self.status()["model"],"fixture-replay")
        self.assertTrue(self.status()["simulated_transports"])
        before=(self.root/"simulated_outgoing.eml").read_bytes()
        self.assertEqual(self.step(),"ALREADY_COMPLETE")
        self.assertEqual((self.root/"simulated_outgoing.eml").read_bytes(),before)
        with contextlib.closing(sqlite3.connect(self.root/"pilot.sqlite")) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit WHERE action='smtp_reserved_no_retry'").fetchone()[0],1)
            self.assertEqual(db.execute("SELECT COUNT(*) FROM audit WHERE action='model_reserved_no_retry'").fetchone()[0],1)
    def test_projection_does_not_change_database(self):
        self.step()
        before=(self.root/"pilot.sqlite").read_bytes()
        self.assertEqual(self.status()["delivery"],"not_sent")
        self.assertEqual((self.root/"pilot.sqlite").read_bytes(),before)
        self.assertNotIn("source_id",self.status())
        self.assertNotIn("out_id",self.status())
        self.assertNotIn("content",self.status())
    def test_corrupt_disk_blocks_send(self):
        self.step()
        (self.root/"simulated_disk/draft.pdf").write_bytes(b"bad")
        with self.assertRaises(service.Stop):
            self.step()
        self.assertEqual(self.status()["delivery"],"not_sent")
        self.assertFalse((self.root/"simulated_outgoing.eml").exists())
    def test_unknown_send_no_retry(self):
        self.step()
        with contextlib.closing(service.open_db(self.root)) as db:
            with db:db.execute("UPDATE shipment SET delivery='delivery_unknown'")
        with self.assertRaisesRegex(service.Stop,"ambiguous_send_no_retry"):
            self.step()
        self.assertFalse((self.root/"simulated_outgoing.eml").exists())
    def test_wrong_mode_rejected(self):
        self.step()
        with self.assertRaises(ValueError):
            view.read_status(self.root,"live")
    def test_wrong_application_rejected(self):
        self.step()
        with contextlib.closing(service.open_db(self.root)) as db:
            with db:db.execute("UPDATE shipment SET application_number='REAL'")
        with self.assertRaises(ValueError):
            self.status()
    def test_public_db_permissions_rejected(self):
        self.step()
        (self.root/"pilot.sqlite").chmod(0o644)
        with self.assertRaises(ValueError):
            self.status()
    def test_symlink_database_rejected(self):
        self.step()
        path=self.root/"pilot.sqlite"
        other=self.root/"other"
        path.rename(other)
        path.symlink_to(other)
        with self.assertRaises(ValueError):
            self.status()
    def test_interrupted_upload_recovery(self):
        self.step()
        with contextlib.closing(service.open_db(self.root)) as db:
            with db:db.execute("UPDATE files SET disk_verified=0")
        self.assertEqual(self.step(),"SIMULATED_SMTP_ACCEPTED")
        self.assertTrue(self.status()["documents"]["draft"])
    def test_live_mcp_visibility_across_worker_processes(self):
        env={"HOME":str(self.home),"PATH":os.environ.get("PATH","/usr/bin:/bin")}
        env["PYTHONPATH"]=str(Path(service.__file__).resolve().parent.parent)
        async def run():
            params=StdioServerParameters(command=sys.executable,args=["-m","ai_workflow_assistant.mcp_server","--mode","demo"],env=env)
            async with stdio_client(params) as (r,w):
                async with ClientSession(r,w) as c:
                    await c.initialize()
                    ts=(await c.list_tools()).tools
                    self.assertEqual({t.name for t in ts},{"get_test_shipment","list_test_documents"})
                    self.assertTrue(all(t.annotations.readOnlyHint and not t.annotations.openWorldHint for t in ts))
                    async def call(name):
                        result=await c.call_tool(name,{})
                        self.assertFalse(result.isError)
                        return json.loads(result.content[0].text)
                    self.assertEqual((await call("get_test_shipment"))["state"],"not_initialized")
                    for expected in ["not_sent","smtp_accepted","received_verified","received_verified","received_verified"]:
                        proc=await asyncio.to_thread(subprocess.run,[sys.executable,"-m","ai_workflow_assistant.demo","step"],env=env,capture_output=True,text=True,timeout=30)
                        self.assertEqual(proc.returncode,0,proc.stdout+proc.stderr)
                        self.assertEqual((await call("get_test_shipment"))["delivery"],expected)
                    self.assertTrue((await call("list_test_documents"))["complete"])
                    self.assertTrue((await c.call_tool("send_email",{})).isError)
        asyncio.run(run())

if __name__=="__main__":
    unittest.main()
