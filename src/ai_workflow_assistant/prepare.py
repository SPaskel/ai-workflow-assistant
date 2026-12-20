"""Synthetic-only PDF draft generator. No signing, mail, disk API or model calls."""
import datetime as dt
import io
import json
from pathlib import Path
import re
import unicodedata
from decimal import Decimal
from xml.sax.saxutils import escape

BASE = Path(__file__).resolve().parent
ALIASES = {
    "cargo.package_type": {"паллета": "паллеты"},
    "vehicle.type": {"тентованная": "тентованный автомобиль"},
    "vehicle.loading_method": {"сбоку": "боковая"},
    "vehicle.unloading_method": {"сзади": "задняя"},
    "cargo.description": {"мебель упакованная": "упакованная мебель"},
}
def load(path):
    def pairs(items):
        result = {}
        for k, v in items:
            if k in result:
                raise ValueError("duplicate JSON key")
            result[k] = v
        return result
    with Path(path).open("rb") as f:
        raw = f.read(512_001)
    if len(raw) > 512_000:
        raise ValueError("JSON too large")
    def invalid(_):
        raise ValueError("nonfinite JSON value")
    return json.loads(raw, object_pairs_hook=pairs, parse_constant=invalid)
def flat(o, p=""):
    if isinstance(o, dict):
        for k, v in o.items():
            yield from flat(v, f"{p}.{k}" if p else k)
    else:
        yield p, o
def canon(k, v):
    if not isinstance(v, str):
        return v
    v = unicodedata.normalize("NFC", v).strip()
    if not v or len(v) > 250 or any(unicodedata.category(c).startswith("C") for c in v):
        raise ValueError("invalid text")
    if k in {"cargo.description", "cargo.package_type", "vehicle.type",
             "vehicle.loading_method", "vehicle.unloading_method", "price.vat"}:
        v = v.casefold()
        v = ALIASES.get(k, {}).get(v, v)
    return v
def normalize(x, gold, p=""):
    if isinstance(gold, dict):
        if not isinstance(x, dict) or set(x) != set(gold):
            raise ValueError("schema mismatch")
        return {k: normalize(x[k], v, f"{p}.{k}" if p else k) for k,v in gold.items()}
    if x is None:
        return None
    if p in ("driver", "vehicle_registration") and gold is None:
        raise ValueError("personal data outside demo scope")
    if p in ("signed", "synthetic"):
        if type(x) is not bool:
            raise ValueError("invalid boolean")
    elif p in ("cargo.packages", "price.payment_working_days"):
        if type(x) is not int:
            raise ValueError("invalid integer")
    elif p in ("cargo.weight_kg", "cargo.volume_m3", "vehicle.minimum_payload_kg", "price.amount"):
        if type(x) not in (int,float) or not 0 < x <= 10**9:
            raise ValueError("invalid numeric value")
    elif not isinstance(x, str):
        raise ValueError("invalid text type")
    if p.endswith("date"):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", x):
            raise ValueError("invalid date")
        dt.date.fromisoformat(x)
    if p.endswith(("time_from", "time_to")) and not re.fullmatch(r"(?:[01]\d|2[0-3]):[0-5]\d", x):
        raise ValueError("invalid time")
    return canon(p,x)
def assess(case, x, source_status):
    gold = load(BASE/"fixtures"/f"{case}_expected.json")
    try:
        n = normalize(x, gold)
    except (ValueError,TypeError):
        return None, ["invalid_schema_or_value"]
    a = dict(flat(n))
    if a["synthetic"] is not True or a["signed"] is not False:
        return None, ["outside_unsigned_demo_scope"]
    if case in ("002", "003"):
        return None, ["missing_price" if case == "002" else "conflicting_price"]
    missing = [k for k,v in a.items() if v is None and k not in ("driver","vehicle_registration")]
    if missing:
        return None, ["missing:"+k for k in missing]
    if source_status != "extracted_unapproved":
        return None, ["upstream_not_ready"]
    if a["loading.date"] > a["unloading.date"]:
        return None, ["date_order"]
    for stop in ("loading","unloading"):
        if a[stop+".time_from"] > a[stop+".time_to"]:
            return None, ["time_order"]
    if a["vehicle.minimum_payload_kg"] < a["cargo.weight_kg"]:
        return None, ["payload_insufficient"]
    # Synthetic allowlist ONLY: refuse unknown or changed content. Never use gold to fill values.
    expected = dict(flat(normalize(gold,gold)))
    diff = [k for k,v in a.items() if v != expected[k]]
    if diff:
        return None, ["demo_scope_mismatch:"+k for k in diff]
    return n, []
def fmt_num(v):
    return format(Decimal(str(v)), ",f").rstrip("0").rstrip(".").replace(",", " ") if "." in str(v) else f"{v:,}".replace(",", " ")
def fmt_date(v):
    return dt.date.fromisoformat(v).strftime("%d.%m.%Y")
def document_rows(n):
    l,u,c,v,p = (n[k] for k in ("loading","unloading","cargo","vehicle","price"))
    return [
        ("Стороны", [
            ("Заказчик",n["customer"]),("Перевозчик",n["carrier"])]),
        ("Маршрут и расписание", [
            ("Погрузка",f'{l["city"]}, {l["location"]}; {fmt_date(l["date"])}, {l["time_from"]}-{l["time_to"]}'),
            ("Разгрузка",f'{u["city"]}, {u["location"]}; {fmt_date(u["date"])}, {u["time_from"]}-{u["time_to"]}')]),
        ("Груз и транспорт", [
            ("Груз",c["description"].capitalize()),
            ("Масса / объем",f'{fmt_num(c["weight_kg"])} кг / {fmt_num(c["volume_m3"])} м³'),
            ("Места / упаковка",f'{c["packages"]} / {c["package_type"]}'),
            ("Транспорт",v["type"]),
            ("Грузоподъемность от",f'{fmt_num(v["minimum_payload_kg"])} кг'),
            ("Погрузка / разгрузка",f'{v["loading_method"]} / {v["unloading_method"]}'),
            ("Водитель","Не указан"),("Госномер","Не указан")]),
        ("Стоимость и оплата", [
            ("Стоимость",f'{fmt_num(p["amount"])} руб., {p["vat"].replace("ндс","НДС")}'),
            ("Оплата",f'{p["payment_working_days"]} рабочих дней; событие: {p["payment_trigger"]}')])]
def render(n):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle
    for name,file in (("DemoRegular","DejaVuSans.ttf"),("DemoBold","DejaVuSans-Bold.ttf")):
        pdfmetrics.registerFont(TTFont(name,str(BASE/"fonts"/file)))
    styles = {
      "title": ParagraphStyle("title",fontName="DemoBold",fontSize=16,leading=20,textColor=colors.HexColor("#183247")),
      "warning": ParagraphStyle("warning",fontName="DemoBold",fontSize=10,leading=14,textColor=colors.HexColor("#A62B2B")),
      "body": ParagraphStyle("body",fontName="DemoRegular",fontSize=9.5,leading=13,textColor=colors.HexColor("#19242C")),
      "head": ParagraphStyle("head",fontName="DemoBold",fontSize=11,leading=15,textColor=colors.HexColor("#183247"),spaceBefore=10,spaceAfter=4,keepWithNext=True),
    }
    def para(s,k="body"):
        return Paragraph(escape(str(s)),styles[k])
    story = [para("ТЕСТОВЫЙ ЧЕРНОВИК — НЕ ДЛЯ СДЕЛОК","warning"),Spacer(1,8),
             para("Заявка на автомобильную перевозку груза","title"),Spacer(1,4),
             para(f'№ {n["application_number"]} от {fmt_date(n["application_date"])}'),
             para("Все сведения вымышлены. Не согласовано. Не подписано.","warning")]
    for title,rows in document_rows(n):
        story.append(para(title,"head"))
        t=Table([[para(k),para(val)] for k,val in rows],colWidths=[155,366])
        t.setStyle(TableStyle([("BACKGROUND",(0,0),(0,-1),colors.HexColor("#EFF3F6")),
          ("VALIGN",(0,0),(-1,-1),"TOP"),("LINEBELOW",(0,0),(-1,-1),0.4,colors.HexColor("#D4DDE3")),
          ("TOPPADDING",(0,0),(-1,-1),5),("BOTTOMPADDING",(0,0),(-1,-1),5)]))
        story.append(t)
    story.extend([Spacer(1,14),para("Подписи отсутствуют. Отправка и подписание запрещены в пилоте.","warning")])
    data=io.BytesIO()
    doc=SimpleDocTemplate(data,pagesize=A4,leftMargin=37,rightMargin=37,topMargin=35,bottomMargin=40,
                           title="Тестовый черновик заявки",author="AI Workflow Assistant")
    def footer(canvas,doc):
        canvas.setFont("DemoRegular",8)
        canvas.setFillColor(colors.HexColor("#465661"))
        canvas.drawString(37,23,"AI Workflow Assistant — DEMO")
        canvas.drawRightString(A4[0]-37,23,str(doc.page))
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    return data.getvalue()
