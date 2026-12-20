"""Header and MIME validation for synthetic replies."""
import re
from html.parser import HTMLParser
from email.utils import getaddresses
ADD_BYTES=b"P7 SYNTHETIC ADDITIONAL DOCUMENT\nDEMO-001\nAll data is fictitious. Not for transactions.\n"
ADD_NAME="additional_test.txt"
COMMANDS={"DEMO REMARKS":"remarks","DEMO CONFIRM":"confirmation","DEMO ADD":"additional"}
class Reject(Exception): pass
def one(m,key):
    vals=m.get_all(key,[])
    if len(vals)!=1:return None
    return str(vals[0])
def addresses(m,key):
    vals=m.get_all(key,[])
    if len(vals)!=1:return []
    return [v.lower() for _,v in getaddresses([str(x) for x in vals])]
def headers(m,r,a):
    mid=one(m,"Message-ID")
    if mid==r["message_id"]:raise Reject("original_not_reply")
    if not mid or not re.fullmatch(r"<[^<>\s]{1,250}>",mid):raise Reject("invalid_message_id")
    subject=one(m,"Subject")
    if not subject or not re.fullmatch(r"(?:(?:re|ответ):\s*)+"+re.escape(r["subject"]),subject,re.I):
        raise Reject("subject_outside_reply")
    if addresses(m,"From")!=[a] or addresses(m,"To")!=[a]:
        raise Reject("sender_or_recipient_outside_scope")
    if m.get_all("Cc",[]) or m.get_all("Bcc",[]):raise Reject("extra_recipients")
    parents=[]
    for field in ("In-Reply-To","References"):
        for val in m.get_all(field,[]):parents.extend(re.findall(r"<[^<>\s]+>",str(val)))
    if r["message_id"] not in parents:raise Reject("missing_parent_reference")
    return mid
class TextOnlyHTML(HTMLParser):
    # No rendering, URL retrieval or attribute execution. Stop at quoted/history blocks.
    blocks={"div","p","br","li","tr","table","section","article","h1","h2","h3","hr"}
    muted={"head","script","style","template","title","noscript"}
    voids={"br","hr","img","input","meta","link","area","base","col","embed","param","source","track","wbr"}
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts=[]
        self.hidden=[]
        self.quoted=False
    def handle_starttag(self,tag,attrs):
        attrs=dict(attrs)
        if self.quoted:return
        if self.hidden:
            if tag not in self.voids:self.hidden.append(tag)
            return
        marker=(str(attrs.get("class",""))+" "+str(attrs.get("id",""))).casefold()
        if tag=="blockquote" or any(x in marker for x in ("quote","yandex-quote","gmail_quote")):
            self.quoted=True
            return
        style=str(attrs.get("style","")).casefold().replace(" ","")
        if tag in self.muted or "hidden" in attrs or "display:none" in style or "visibility:hidden" in style:
            if tag not in self.voids:self.hidden.append(tag)
            return
        if tag in self.blocks:self.parts.append("\n")
    def handle_endtag(self,tag):
        if self.quoted:return
        if self.hidden:
            if tag in self.hidden:
                while self.hidden:
                    if self.hidden.pop()==tag:break
            return
        if tag in self.blocks:self.parts.append("\n")
    def handle_startendtag(self,tag,attrs):
        self.handle_starttag(tag,attrs)
        if tag not in self.voids:self.handle_endtag(tag)
    def handle_data(self,data):
        if not self.quoted and not self.hidden:
            self.parts.append(re.sub(r"\s+"," ",data))
    def text(self):return "".join(self.parts)

def classify(m):
    # Prefer plain text; HTML fallback parses text nodes only.
    body=m.get_body(preferencelist=("plain","html"))
    if body is None:raise Reject("text_body_required")
    try:
        text=body.get_content()
    except Exception:raise Reject("text_decode_failed")
    if not isinstance(text,str) or len(text)>20000:raise Reject("invalid_body")
    if body.get_content_type()=="text/html":
        parser=TextOnlyHTML()
        try:
            parser.feed(text);parser.close()
            text=parser.text()
        except Exception:raise Reject("html_parse_failed")
    line=next((x.strip() for x in text.splitlines() if x.strip()),"")
    kind=COMMANDS.get(line)
    if not kind:raise Reject("unknown_test_command")
    parts=list(m.iter_attachments())
    if kind!="additional":
        if parts:raise Reject("unexpected_attachment")
        return kind,None
    if len(parts)!=1:raise Reject("expected_one_test_attachment")
    p=parts[0]
    if (p.get_content_disposition()!="attachment" or p.get_filename()!=ADD_NAME
        or p.get_content_type() not in ("text/plain","application/octet-stream","image/x-portable-pixmap")):
        raise Reject("wrong_test_attachment")
    data=p.get_payload(decode=True)
    # Accept transfer-level newline normalization only. Stored bytes are canonical fixture.
    if not isinstance(data,bytes) or data.replace(b"\r\n",b"\n")!=ADD_BYTES:
        raise Reject("test_attachment_hash_mismatch")
    return kind,ADD_BYTES
