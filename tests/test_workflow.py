import os
import smtplib
import tempfile
import unittest
from unittest.mock import patch
import json
from email.message import EmailMessage
from email import policy
from pathlib import Path
from ai_workflow_assistant import workflow as s
from ai_workflow_assistant.demo import Replay

A="pilot@example.invalid";T="synthetic-token"
SOURCE=(s.BASE/"test_order.txt").read_bytes()
class Disk:
    def __init__(self,marker):self.folder="app:/WorkflowDemo_"+marker;self.files={};self.fail=False;self.calls=0
    def mkdir(self,p):assert p==self.folder
    def put(self,p,b):
        self.calls+=1
        if p in self.files:assert self.files[p]==b
        self.files[p]=b
        if self.fail:raise OSError("network")
    def verify(self,p,b):assert self.files[p]==b
class SMTP:
    def __init__(self,fail=False):self.calls=[];self.fail=fail
    def send_message(self,msg,from_addr,to_addrs):
        self.calls.append(msg)
        assert from_addr==A and to_addrs==[A]
        if self.fail:raise smtplib.SMTPServerDisconnected("test")
        return {}
def new(marker,data=SOURCE,mid="<source@example.invalid>",sender=A):
    m=EmailMessage(policy=policy.SMTP);m["From"]=sender;m["To"]=A;m["Subject"]=s.source_subject(marker);m["Message-ID"]=mid
    m.set_content("Test only")
    m.add_attachment(data,maintype="application",subtype="octet-stream",filename="test_order.txt")
    return m
def response(marker,cmd,mid,add=False):
    m=EmailMessage(policy=policy.SMTP);m["From"]=A;m["To"]=A;m["Subject"]="Re: "+s.out_subject(marker)
    m["Message-ID"]=mid;m["In-Reply-To"]="<demo-"+marker+"@example.invalid>"
    m.set_content("<div>"+cmd+"</div><blockquote>quote</blockquote>",subtype="html")
    if add:m.add_attachment(s.reply.ADD_BYTES,maintype="image",subtype="x-portable-pixmap",filename="additional_test.txt")
    return m
class Mail:
    def __init__(self,marker,messages):self.marker=marker;self.messages=messages;self.calls=[]
    def select(self,name,readonly=False):assert name=="INBOX" and readonly;return "OK",[b"1"]
    def response(self,name):return name,[b"10"]
    def uid(self,cmd,*args):
        self.calls.append((cmd,args))
        if cmd=="SEARCH":
            assert args[1]=="SUBJECT" and self.marker in args[2]
            return "OK",[b" ".join(str(x).encode() for x in self.messages)]
        raw=self.messages[int(args[0])].as_bytes()
        if "HEADER.FIELDS" in args[1]:
            return "OK",[(f"1 (RFC822.SIZE {len(raw)}".encode(),raw.split(b"\r\n\r\n",1)[0]+b"\r\n\r\n"),b")"]
        assert args[1]=="(BODY.PEEK[])"
        return "OK",[(b"1 (",raw),b")"]
class Tests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.root=Path(self.tmp.name)/"state"
        self.db=s.open_db(self.root);self.marker=s.setup(self.db,A,T,10);self.disk=Disk(self.marker)
        self.gold=json.loads((s.BASE/"fixtures"/"001_expected.json").read_text())
        self.mock=patch.object(Replay,"extract_once",return_value=self.gold);self.model=self.mock.start();self.addCleanup(self.mock.stop)
    def tearDown(self):self.db.close();self.tmp.cleanup()
    def event(self,uid,m):s.process(self.db,uid,A,self.marker,m,Replay)
    def state(self):return s.single(self.db,"shipment")
    def draft(self):
        self.event(1,new(self.marker));s.prepare_draft(self.db);s.sync(self.db,self.disk)
    def sent(self):
        self.draft();smtp=SMTP();self.assertTrue(s.send_once(self.db,smtp,A,self.marker,self.disk));return smtp.calls[0]
    def receipt(self):
        m=self.sent();self.event(2,m);return m
    def test_complete_flow(self):
        # Actual parser and PDF renderer, IMAP + Disk + SMTP transports mocked.
        c=Mail(self.marker,{1:new(self.marker)})
        s.poll(c,self.db,A,self.marker,10,Replay)
        s.prepare_draft(self.db);s.sync(self.db,self.disk)
        smtp=SMTP();self.assertTrue(s.send_once(self.db,smtp,A,self.marker,self.disk))
        c.messages.update({2:smtp.calls[0],
          3:response(self.marker,"DEMO REMARKS","<r3@example.invalid>"),
          4:response(self.marker,"DEMO CONFIRM","<r4@example.invalid>"),
          5:response(self.marker,"DEMO ADD","<r5@example.invalid>",True),
          6:response(self.marker,"DEMO ADD","<r6@example.invalid>",True)})
        s.poll(c,self.db,A,self.marker,10,Replay);s.sync(self.db,self.disk)
        self.assertTrue(s.complete(self.db));self.assertEqual(len(self.disk.files),3)
        self.assertEqual(self.state()["response"],"test_confirmed")
        self.assertEqual(self.db.execute("SELECT result FROM events WHERE uid=6").fetchone()[0],"duplicate")
        self.assertFalse(s.send_once(self.db,smtp,A,self.marker,self.disk));self.assertEqual(len(smtp.calls),1)
        self.assertEqual(self.model.call_count,1)
    def test_storage_and_parsed_data(self):
        self.draft();self.assertEqual(self.state()["application_number"],"DEMO-001")
        self.assertEqual(s.checked_bytes(s.file_row(self.db,"incoming")),SOURCE)
        self.assertTrue(s.checked_bytes(s.file_row(self.db,"draft")).startswith(b"%PDF-"))
    def test_missing_source(self):
        with self.assertRaises(s.Reject):self.event(1,new(self.marker,b"changed"))
        self.assertIsNone(self.state())
    def test_wrong_sender_no_fetch(self):
        c=Mail(self.marker,{1:new(self.marker,sender="other@example.invalid")})
        s.poll(c,self.db,A,self.marker,10,Replay)
        self.assertEqual(len(c.calls),2);self.assertIsNone(self.state())
    def test_duplicate_new(self):
        self.event(1,new(self.marker));self.event(2,new(self.marker,mid="<duplicate@example.invalid>"))
        self.assertEqual(self.db.execute("SELECT result FROM events WHERE uid=2").fetchone()[0],"duplicate")
        self.assertEqual(self.model.call_count,1)
    def test_upload_interrupt(self):
        self.event(1,new(self.marker));s.prepare_draft(self.db);self.disk.fail=True
        with self.assertRaises(OSError):s.sync(self.db,self.disk)
        self.assertFalse(s.ready(self.db));self.disk.fail=False;s.sync(self.db,self.disk)
        self.assertTrue(s.ready(self.db));self.assertEqual(len(self.disk.files),2)
    def test_pdf_reused_after_restart(self):
        self.draft();h=s.file_row(self.db,"draft")["sha256"]
        self.db.close();self.db=s.open_db(self.root);s.setup(self.db,A,T,10);s.prepare_draft(self.db)
        self.assertEqual(s.file_row(self.db,"draft")["sha256"],h)
        self.assertEqual(self.model.call_count,1)
    def test_no_send_before_disk(self):
        self.event(1,new(self.marker));s.prepare_draft(self.db);smtp=SMTP()
        self.assertFalse(s.send_once(self.db,smtp,A,self.marker,self.disk));self.assertEqual(smtp.calls,[])
    def test_failed_send_no_retry(self):
        self.draft();smtp=SMTP(True)
        with self.assertRaises(smtplib.SMTPServerDisconnected):s.send_once(self.db,smtp,A,self.marker,self.disk)
        self.assertEqual(self.state()["delivery"],"delivery_unknown")
        self.db.close();self.db=s.open_db(self.root);s.setup(self.db,A,T,10)
        self.assertFalse(s.send_once(self.db,smtp,A,self.marker,self.disk));self.assertEqual(len(smtp.calls),1)
    def test_unknown_reconciled(self):
        self.draft();smtp=SMTP(True)
        with self.assertRaises(smtplib.SMTPServerDisconnected):s.send_once(self.db,smtp,A,self.marker,self.disk)
        self.event(2,smtp.calls[0]);self.assertEqual(self.state()["delivery"],"received_verified")
    def test_tampered_receipt(self):
        m=self.sent();a=next(m.iter_attachments());a.set_payload("YQ==")
        with self.assertRaises(s.Reject):self.event(2,m)
        self.assertEqual(self.state()["delivery"],"smtp_accepted")
    def test_reply_requires_verified_receipt(self):
        self.sent();self.event(2,response(self.marker,"DEMO CONFIRM","<early@example.invalid>"))
        self.assertEqual(self.state()["response"],"awaiting_reply");self.assertFalse(s.seen(self.db,2))
    def test_missing_parent(self):
        self.receipt();m=response(self.marker,"DEMO CONFIRM","<bad@example.invalid>");del m["In-Reply-To"]
        with self.assertRaises(s.Reject):self.event(3,m)
    def test_add_not_complete_until_disk(self):
        self.receipt();self.event(3,response(self.marker,"DEMO CONFIRM","<r3@example.invalid>"))
        self.event(4,response(self.marker,"DEMO ADD","<r4@example.invalid>",True))
        self.assertFalse(s.complete(self.db));s.sync(self.db,self.disk);self.assertTrue(s.complete(self.db))
    def test_wrong_token(self):
        with self.assertRaises(s.Stop):s.setup(self.db,A,"different",10)
    def test_uidvalidity_change(self):
        with self.assertRaises(s.Stop):s.setup(self.db,A,T,11)
    def test_local_private(self):
        self.assertEqual(self.root.stat().st_mode&0o777,0o700)
        self.assertEqual((self.root/"pilot.sqlite").stat().st_mode&0o777,0o600)
        self.assertNotIn(T.encode(),(self.root/"pilot.sqlite").read_bytes())
    def test_unknown_model_no_retry(self):
        self.model.side_effect=OSError("network")
        with self.assertRaises(s.Stop):self.event(1,new(self.marker))
        self.assertEqual(s.single(self.db,"model_job")["phase"],"blocked")
        with self.assertRaises(s.Stop):self.event(1,new(self.marker))
        self.assertEqual(self.model.call_count,1);self.assertIsNone(self.state())
    def test_wrong_model_price_blocks(self):
        self.gold["price"]["amount"]=72000
        with self.assertRaises(s.Stop):self.event(1,new(self.marker))
        self.assertIsNone(self.state());self.assertFalse(s.ready(self.db))
    def test_model_output_persists(self):
        self.draft()
        self.assertEqual(s.single(self.db,"model_job")["phase"],"validated")
        self.assertEqual(json.loads(s.single(self.db,"model_job")["raw_json"]),self.gold)
    def test_changed_model_record_blocks_render(self):
        self.event(1,new(self.marker))
        self.gold["price"]["amount"]=72000
        self.db.execute("UPDATE model_job SET raw_json=?",(json.dumps(self.gold),));self.db.commit()
        with self.assertRaises(s.Stop):s.prepare_draft(self.db)
        self.assertIsNone(s.file_row(self.db,"draft"))
if __name__=="__main__":unittest.main()
