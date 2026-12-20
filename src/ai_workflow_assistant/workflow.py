#!/usr/bin/env python3
"""Single synthetic request workflow with injected model, disk and mail transport interfaces."""
import hashlib
import json
import os
import re
import secrets
import sqlite3
import stat
import time
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from email.utils import formatdate
from pathlib import Path
from . import extract, prepare, reply

BASE=Path(__file__).resolve().parent
SOURCE_SHA="04739f7c22e2e4804656da7490c5928aacc470bf48bf37ac8907378990983778"
MAX_MAIL=512*1024
MAX_PDF=200*1024
NAMES={"incoming":"incoming.txt","draft":"draft.pdf","additional":"additional.txt"}
class Stop(Exception):pass
class Reject(Exception):pass

def sha(b):return hashlib.sha256(b).hexdigest()
def say(*s):print(*s,flush=True)
def private(p,dir=False):
    st=p.lstat()
    if st.st_uid!=os.getuid() or st.st_mode&0o077:raise Stop("unsafe_state_permissions")
    if dir and not stat.S_ISDIR(st.st_mode):raise Stop("unsafe_directory")
    if not dir and (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1):raise Stop("unsafe_file")
def safe_file(p):
    try:private(p)
    except FileNotFoundError:pass
def open_db(root):
    os.umask(0o077);root.mkdir(mode=0o700,exist_ok=True);private(root,True)
    for name in ("pilot.sqlite","pilot.sqlite-journal","pilot.sqlite-wal","pilot.sqlite-shm"):
        safe_file(root/name)
    db=sqlite3.connect(root/"pilot.sqlite",timeout=5);db.row_factory=sqlite3.Row
    db.execute("PRAGMA synchronous=FULL")
    db.executescript("""
    CREATE TABLE IF NOT EXISTS settings(id INTEGER PRIMARY KEY CHECK(id=1), account_hash TEXT, disk_token_hash TEXT, marker TEXT, validity INTEGER);
    CREATE TABLE IF NOT EXISTS shipment(id INTEGER PRIMARY KEY CHECK(id=1), application_number TEXT, source_id TEXT, extracted_json TEXT, delivery TEXT, response TEXT, out_id TEXT);
    CREATE TABLE IF NOT EXISTS files(kind TEXT PRIMARY KEY, sha256 TEXT, content BLOB, disk_verified INTEGER CHECK(disk_verified IN(0,1)));
    CREATE TABLE IF NOT EXISTS events(uid INTEGER PRIMARY KEY, message_id TEXT, kind TEXT, result TEXT, reason TEXT);
    CREATE TABLE IF NOT EXISTS model_job(id INTEGER PRIMARY KEY CHECK(id=1), source_sha TEXT NOT NULL, model TEXT NOT NULL, phase TEXT NOT NULL, raw_json TEXT, elapsed REAL);
    CREATE TABLE IF NOT EXISTS audit(seq INTEGER PRIMARY KEY AUTOINCREMENT, action TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
    """)
    private(root/"pilot.sqlite")
    return db
def single(db,table):
    if table not in ("settings","shipment","model_job"):raise Stop("unknown_internal_table")
    return db.execute("SELECT * FROM "+table+" WHERE id=1").fetchone()
def audit(db,action):db.execute("INSERT INTO audit(action) VALUES(?)",(action,))
def setup(db,a,token,validity):
    values=(sha(a.encode()),sha(("demo:disk:"+token).encode()),validity)
    old=single(db,"settings")
    if old:
        if (old["account_hash"],old["disk_token_hash"],old["validity"])!=values:
            raise Stop("account_token_or_uidvalidity_changed")
        if not re.fullmatch(r"[a-f0-9]{32}",old["marker"]):raise Stop("invalid_marker")
    else:
        with db:
            db.execute("INSERT INTO settings VALUES(1,?,?,?,?)",(values[0],values[1],secrets.token_hex(16),validity))
            audit(db,"initialized")
    return single(db,"settings")["marker"]
def source_subject(marker):return "AWARE-DEMO "+marker+" NEW"
def out_subject(marker):return "AWARE-DEMO "+marker+" DRAFT"
def message_id(m):
    mid=reply.one(m,"Message-ID")
    if not mid or not re.fullmatch(r"<[^<>\s]{1,250}>",mid):raise Reject("invalid_message_id")
    return mid
def self_headers(m,a):
    if reply.addresses(m,"From")!=[a] or reply.addresses(m,"To")!=[a] or m.get_all("Cc",[]) or m.get_all("Bcc",[]):
        raise Reject("outside_self_scope")
    return message_id(m)
def parent_record(s,marker):
    return {"message_id":s["out_id"],"subject":out_subject(marker)}
def classify_header(db,m,a,marker):
    mid=self_headers(m,a);sub=reply.one(m,"Subject")
    s=single(db,"shipment")
    if sub==source_subject(marker):return "new",mid
    if not s or not s["out_id"]:raise Reject("no_outgoing_test_yet")
    if sub==out_subject(marker):
        if mid!=s["out_id"]:raise Reject("wrong_outgoing_id")
        return "receipt",mid
    try:reply.headers(m,parent_record(s,marker),a)
    except reply.Reject as e:raise Reject(str(e))
    return "reply",mid

def initial_bytes(m):
    parts=list(m.iter_attachments())
    if len(parts)!=1:raise Reject("expected_one_source_attachment")
    p=parts[0]
    if p.get_filename()!="test_order.txt" or p.get_content_disposition()!="attachment":
        raise Reject("wrong_source_attachment")
    data=p.get_payload(decode=True)
    if not isinstance(data,bytes):raise Reject("invalid_source_bytes")
    data=data.replace(b"\r\n",b"\n")
    # Exact canonical bytes; MIME declaration not trusted.
    if sha(data)!=SOURCE_SHA:raise Reject("source_outside_demo_scope")
    return data
def validated(data,actual):
    if sha(data)!=SOURCE_SHA:raise Stop("unknown_source")
    extract.validate(actual,extract.SCHEMA)
    status,_=extract.review(actual)
    n,reasons=prepare.assess("001",actual,status)
    if n is None:raise Stop("source_needs_review")
    return n
def put_file(db,kind,data):
    if kind not in NAMES:raise Stop("unexpected_file_kind")
    db.execute("INSERT INTO files VALUES(?,?,?,0)",(kind,sha(data),data))
def record(db,uid,mid,kind,result,reason=""):
    db.execute("INSERT INTO events VALUES(?,?,?,?,?)",(uid,mid,kind,result,reason))
def seen(db,uid):return bool(db.execute("SELECT 1 FROM events WHERE uid=?",(uid,)).fetchone())
def register(db,uid,mid,data,model):
    if sha(data)!=SOURCE_SHA:raise Stop("unknown_source")
    with db:
        if single(db,"shipment"):
            record(db,uid,mid,"new","duplicate")
            say("DUPLICATE: NEW",uid);return
        if single(db,"model_job"):raise Stop("model_job_already_reserved_no_retry")
        db.execute("INSERT INTO model_job VALUES(1,?,?,'pending',NULL,NULL)",(SOURCE_SHA,model.MODEL))
        audit(db,"model_reserved_no_retry")
    start=time.monotonic()
    try:
        actual=model.extract_once(data)
        n=validated(data,actual)
    except BaseException as ex:
        with db:
            db.execute("UPDATE model_job SET phase='blocked' WHERE id=1")
            audit(db,"model_blocked_no_retry")
        say("MODEL BLOCKED:",type(ex).__name__)
        if isinstance(ex,KeyboardInterrupt):raise
        raise Stop("model_blocked_no_retry") from None
    with db:
        db.execute("INSERT INTO shipment VALUES(1,?,?,?,'not_sent','awaiting_reply',NULL)",(n["application_number"],mid,json.dumps(n,ensure_ascii=False,sort_keys=True)))
        db.execute("UPDATE model_job SET phase='validated',raw_json=?,elapsed=? WHERE id=1",(json.dumps(actual,ensure_ascii=False,sort_keys=True),round(time.monotonic()-start,3)))
        put_file(db,"incoming",data);record(db,uid,mid,"new","done");audit(db,"registered_and_extracted")
    say("EXTRACTION / VALIDATION: OK",model.MODEL)
    say("REGISTERED AND EXTRACTED:",n["application_number"])
def file_row(db,kind):return db.execute("SELECT * FROM files WHERE kind=?",(kind,)).fetchone()
def checked_bytes(r):
    if not r or sha(r["content"])!=r["sha256"]:raise Stop("corrupt_local_file")
    b=r["content"]
    if r["kind"]=="incoming" and sha(b)!=SOURCE_SHA:raise Stop("unknown_source")
    if r["kind"]=="additional" and b!=reply.ADD_BYTES:raise Stop("unknown_additional")
    if r["kind"]=="draft" and (not b.startswith(b"%PDF-") or len(b)>MAX_PDF):raise Stop("invalid_draft")
    return b
def prepare_draft(db,model_name="fixture-replay"):
    s=single(db,"shipment")
    if not s:return
    job=single(db,"model_job")
    if not job or job["phase"]!="validated" or job["source_sha"]!=SOURCE_SHA or job["model"]!=model_name:raise Stop("missing_validated_model_job")
    n=validated(checked_bytes(file_row(db,"incoming")),json.loads(job["raw_json"]))
    if json.loads(s["extracted_json"])!=n:raise Stop("extracted_data_changed")
    if file_row(db,"draft"):return
    if s["delivery"]!="not_sent":raise Stop("missing_existing_draft")
    pdf=prepare.render(n)
    if not pdf.startswith(b"%PDF-") or len(pdf)>MAX_PDF:raise Stop("invalid_pdf")
    with db:put_file(db,"draft",pdf);audit(db,"unsigned_draft_prepared")
    say("PDF PREPARED: OK")
def sync(db,disk_client):
    pending=db.execute("SELECT * FROM files WHERE disk_verified=0 ORDER BY CASE kind WHEN 'incoming' THEN 0 WHEN 'draft' THEN 1 ELSE 2 END").fetchall()
    if not pending:return
    disk_client.mkdir(disk_client.folder)
    for r in pending:
        b=checked_bytes(r)
        disk_client.put(disk_client.folder+"/"+NAMES[r["kind"]],b)
        with db:
            db.execute("UPDATE files SET disk_verified=1 WHERE kind=?",(r["kind"],));audit(db,"disk_verified_"+r["kind"])
        say("DISK VERIFIED:",r["kind"])
def ready(db):
    s=single(db,"shipment")
    return bool(s and s["delivery"]=="not_sent" and all((r:=file_row(db,k)) and r["disk_verified"] for k in ("incoming","draft")))
def build_out(a,marker,mid,pdf):
    m=EmailMessage(policy=policy.SMTP);m["From"]=a;m["To"]=a;m["Subject"]=out_subject(marker)
    m["Message-ID"]=mid;m["Date"]=formatdate(localtime=False)
    m.set_content("SYNTHETIC TEST ONLY. Unsigned draft, not for transactions. Reply to this message only with DEMO REMARKS, DEMO CONFIRM or DEMO ADD.")
    m.add_attachment(pdf,maintype="application",subtype="pdf",filename="DEMO-001_TEST_UNSIGNED.pdf")
    return m
def send_once(db,smtp,a,marker,disk_client):
    if not ready(db):
        return False
    # Ensure already uploaded copies still match before reserving send.
    for k in ("incoming","draft"):
        disk_client.verify(disk_client.folder+"/"+NAMES[k],checked_bytes(file_row(db,k)))
    pdf=checked_bytes(file_row(db,"draft"))
    mid="<demo-"+marker+"@example.invalid>"
    m=build_out(a,marker,mid,pdf)
    with db:
        cur=db.execute("UPDATE shipment SET delivery='delivery_unknown',out_id=? WHERE id=1 AND delivery='not_sent'",(mid,))
        if cur.rowcount!=1:return False
        audit(db,"smtp_reserved_no_retry")
    try:
        if smtp.send_message(m,from_addr=a,to_addrs=[a]):raise Stop("recipient_refused")
        with db:db.execute("UPDATE shipment SET delivery='smtp_accepted' WHERE id=1 AND delivery='delivery_unknown'");audit(db,"smtp_accepted")
    except BaseException:
        say("SEND RESULT UNKNOWN - DO NOT RESEND")
        raise
    say("SMTP ACCEPTED: OK");say("REPLY TO:",out_subject(marker));return True

def receipt(db,uid,mid,m):
    r=file_row(db,"draft");expected=checked_bytes(r)
    parts=list(m.iter_attachments())
    if (len(parts)!=1 or parts[0].get_filename()!="DEMO-001_TEST_UNSIGNED.pdf"
        or parts[0].get_payload(decode=True)!=expected):raise Reject("receipt_attachment_mismatch")
    with db:
        record(db,uid,mid,"receipt","done")
        db.execute("UPDATE shipment SET delivery='received_verified' WHERE id=1 AND delivery IN ('delivery_unknown','smtp_accepted')")
        audit(db,"receipt_hash_verified")
    say("IMAP RECEIPT / ATTACHMENT HASH: OK")
def process_reply(db,uid,mid,m):
    if single(db,"shipment")["delivery"]!="received_verified":return # wait for proof of delivery
    try:kind,data=reply.classify(m)
    except reply.Reject as e:raise Reject(str(e))
    with db:
        if db.execute("SELECT 1 FROM events WHERE result='done' AND (message_id=? OR kind=?)",(mid,kind)).fetchone():
            record(db,uid,mid,kind,"duplicate");say("DUPLICATE:",kind,uid);return
        if kind=="additional":put_file(db,"additional",data)
        elif kind=="confirmation":db.execute("UPDATE shipment SET response='test_confirmed' WHERE id=1")
        elif kind=="remarks":db.execute("UPDATE shipment SET response='test_needs_revision' WHERE id=1")
        record(db,uid,mid,kind,"done");audit(db,"reply_"+kind)
    say("PROCESSED:",kind,"UID:",uid)
def process(db,uid,a,marker,m,model):
    if seen(db,uid):return
    kind,mid=classify_header(db,m,a,marker)
    if kind=="new":register(db,uid,mid,initial_bytes(m),model)
    elif kind=="receipt":receipt(db,uid,mid,m)
    else:process_reply(db,uid,mid,m)
def selection(c):
    s,_=c.select("INBOX",readonly=True)
    if s!="OK":raise OSError("select_failed")
    _,data=c.response("UIDVALIDITY")
    if not data or not data[0]:raise OSError("uidvalidity_missing")
    return int(data[0])
def fetch(c,uid,q):
    s,parts=c.uid("FETCH",str(uid),q)
    if s!="OK":raise OSError("fetch_failed")
    t=next((x for x in parts or [] if isinstance(x,tuple)),None)
    if not t:raise OSError("missing_fetch")
    return t
def poll(c,db,a,marker,validity,model):
    if selection(c)!=validity:raise Stop("uidvalidity_changed")
    s,data=c.uid("SEARCH",None,"SUBJECT",'"AWARE-DEMO '+marker+'"')
    if s!="OK":raise OSError("subject_search_failed")
    uids=sorted(set(int(x) for x in ((data or [None])[0] or b"").split()))
    if len(uids)>30 or any(x<=0 for x in uids):raise Stop("too_many_candidates")
    for uid in uids:
        if seen(db,uid):continue
        try:
            meta,raw=fetch(c,uid,"(RFC822.SIZE BODY.PEEK[HEADER.FIELDS (MESSAGE-ID FROM TO CC BCC SUBJECT IN-REPLY-TO REFERENCES)])")
            size=re.search(rb"RFC822\.SIZE (\d+)",meta)
            if not size or not 0<int(size[1])<=MAX_MAIL:raise Reject("size_limit")
            head=BytesParser(policy=policy.default).parsebytes(raw)
            kind,mid=classify_header(db,head,a,marker)
            if kind=="reply" and single(db,"shipment")["delivery"]!="received_verified":continue
            _,raw=fetch(c,uid,"(BODY.PEEK[])")
            if len(raw)>MAX_MAIL:raise Reject("size_limit")
            m=BytesParser(policy=policy.default).parsebytes(raw)
            if classify_header(db,m,a,marker)!=(kind,mid):raise Reject("headers_changed")
            process(db,uid,a,marker,m,model)
        except Reject as e:
            with db:record(db,uid,None,"unknown","ignored",str(e))
            say("IGNORED UID:",uid,str(e))
def complete(db):
    s=single(db,"shipment")
    return bool(s and s["delivery"]=="received_verified" and s["response"]=="test_confirmed" and all((r:=file_row(db,k)) and r["disk_verified"] for k in NAMES) and (j:=single(db,"model_job")) and j["phase"]=="validated")
