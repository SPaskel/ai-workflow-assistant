"""Schema validation and review checks for the synthetic extraction fixture."""
import datetime, re, unicodedata
from pathlib import Path

BASE=Path(__file__).resolve().parent
F=BASE/'fixtures'
# Field schema only, no gold values.
def nullable(t): return {"type":[t,"null"]}
def obj(**props):
    return {"type":"object","properties":props,"required":list(props),"additionalProperties":False}
def group(*keys): return obj(**{k:nullable("string") for k in keys})
stop=group("city","location","date","time_from","time_to")
SCHEMA=obj(application_number=nullable("string"),application_date=nullable("string"),
    customer=nullable("string"),carrier=nullable("string"),loading=stop,unloading=stop,
    cargo=obj(description=nullable("string"),weight_kg=nullable("number"),volume_m3=nullable("number"),packages=nullable("integer"),package_type=nullable("string")),
    vehicle=obj(type=nullable("string"),minimum_payload_kg=nullable("number"),loading_method=nullable("string"),unloading_method=nullable("string")),
    price=obj(amount=nullable("number"),currency=nullable("string"),vat=nullable("string"),payment_working_days=nullable("integer"),payment_trigger=nullable("string")),
    driver=nullable("string"),vehicle_registration=nullable("string"),signed=nullable("boolean"),synthetic=nullable("boolean"))
def norm(s): return unicodedata.normalize("NFC",s).strip()

def validate(data,s,path=""):
    if s["type"]=="object":
        if not isinstance(data,dict) or set(data)!=set(s["required"]): raise ValueError(f"Object keys: {path or 'root'}")
        for k,v in s["properties"].items(): validate(data[k],v,path+"."+k)
    elif data is not None:
        t=s["type"][0]
        if t=="string" and (not isinstance(data,str) or len(data)>1000): raise ValueError("string: "+path)
        if t=="boolean" and type(data)!=bool: raise ValueError("boolean: "+path)
        if t=="integer" and type(data)!=int: raise ValueError("integer: "+path)
        if t=="number" and type(data) not in (int,float): raise ValueError("number: "+path)
        if t in ("integer","number") and not 0<=data<=1e12: raise ValueError("range: "+path)
        if path.endswith("date"):
            datetime.date.fromisoformat(data)
        if path.endswith(("time_from","time_to")):
            if not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d",data): raise ValueError("time: "+path)

def flatten(x,p=""):
    if isinstance(x,dict):
        for k,v in x.items(): yield from flatten(v,p+"."+k if p else k)
    else: yield p,x
def score(out,gold):
    a=dict(flatten(out)); b=dict(flatten(gold))
    mismatches=[{"field":k,"expected":v,"actual":a.get(k)} for k,v in b.items() if not same(a.get(k),v)]
    return len(b)-len(mismatches),len(b),mismatches
def same(a,b):
    if isinstance(a,str) and isinstance(b,str): return norm(a)==norm(b)
    if type(a)==bool or type(b)==bool: return type(a)==type(b) and a==b
    return a==b

def review(out):
    a=dict(flatten(out))
    required=("application_number","customer","loading.city","loading.date","unloading.city","unloading.date","cargo.description","cargo.weight_kg","price.amount","price.currency")
    missing=[k for k in required if a[k] is None or a[k]==""]
    if a["loading.date"] and a["unloading.date"] and a["loading.date"]>a["unloading.date"]: missing.append("date_order")
    return "needs_review" if missing else "extracted_unapproved",missing

