"""Explicit, offline company filing imports. Monetary values are normalized to INR."""
import codecs
import csv
import io
import json
import math
import re
import xml.etree.ElementTree as ET
from xml.parsers import expat
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Literal

from pydantic import Field

from .company_evidence import public_reference
from .contracts import Input, check, timestamp, valid_symbol, IST

MONEY = set("""revenue expenses operating_profit ebitda depreciation interest tax net_income assets
liabilities equity reserves debt cash inventory receivables payables operating_cash_flow investing_cash_flow
financing_cash_flow capex fcf market_cap ev working_capital current_assets current_liabilities gross_profit cost_of_goods order_book aum premiums embedded_value""".split())
FIELDS = MONEY | set("""eps shares dividend_per_share book_value promoter_pct institutional_pct fii_pct
dii_pct public_pct pledged_pct delivery roic roic1 roic2 roic3 interest_cover fcf_yield net_margin roe roce
pe pb dividend_yield debt_equity ev_ebitda nim gnpa nnpa capital_adequacy casa credit_growth asset_quality
borrowing_cost solvency persistency capacity_utilization volume_growth distribution_growth auditor_flags
dilution_pct governance_flags""".split())
UNITS = {"inr":1, "rupees":1, "paise":.01, "crore":10000000, "crores":10000000, "lakh":100000,
         "lakhs":100000, "million":1000000}
ALIASES = {
    "RevenueFromOperations":"revenue","Revenue":"revenue","Sales":"revenue","TotalExpenses":"expenses",
    "ProfitLossForPeriod":"net_income","ProfitLoss":"net_income","ProfitAfterTax":"net_income",
    "NetProfit":"net_income","OperatingProfit":"operating_profit","FinanceCosts":"interest",
    "BasicEarningsLossPerShare":"eps","EPSBasic":"eps","EarningsPerShare":"eps",
    "Assets":"assets","TotalAssets":"assets","TotalLiabilities":"liabilities","TotalEquity":"equity",
    "CashAndCashEquivalents":"cash","Inventories":"inventory","TradeReceivables":"receivables",
    "TradePayables":"payables","Borrowings":"debt","TotalDebt":"debt","TaxExpense":"tax",
    "CashFlowsFromUsedInOperatingActivities":"operating_cash_flow","CashFromOperatingActivity":"operating_cash_flow",
    "CashFlowsFromUsedInInvestingActivities":"investing_cash_flow",
    "CashFlowsFromUsedInFinancingActivities":"financing_cash_flow",
    "DepreciationDepletionAndAmortisationExpense":"depreciation",
}
NAMES = {re.sub("[^a-z0-9]","",name.lower()):key for name,key in
         [*((f,f) for f in FIELDS),*ALIASES.items()]}


class FilingFile(Input):
    venue: Literal["NSE","BSE"]
    symbol: str
    isin: str = Field(pattern=r"^IN[A-Z0-9]{9}[0-9]$")
    sector: str = Field(min_length=1,max_length=70)
    source: str = Field(max_length=512)
    published: str
    period: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    frequency: Literal["ANNUAL","QUARTERLY"]
    scope: Literal["STANDALONE","CONSOLIDATED"]
    unit: Literal["inr","crore","lakh","paise","million"]
    format: Literal["csv","json","xbrl"]
    content: str = Field(min_length=1,max_length=4000000)
    confirm: str | None = None
    replaces: str | None = None


def normalize(name, raw, unit):
    key = NAMES.get(re.sub("[^a-z0-9]","",name.lower()))
    if not key or raw is None or raw=="":
        return None
    if key in MONEY and unit.lower() not in UNITS:
        return None
    value=Decimal(str(raw).strip().replace(",",""))
    if not value.is_finite() or abs(value)>Decimal("1e20"):
        raise ValueError()
    if key in MONEY:
        value *= Decimal(str(UNITS[unit.lower()]))
    return key,float(value)


MAX_XML_BYTES = 4_000_000
MAX_XML_DECL_BYTES = 512
MAX_XML_ELEMENTS = 50_000
MAX_XML_DEPTH = 64
MAX_XML_ATTRIBUTES = 200
_ALLOWED_XML_ENCODINGS = frozenset({
    "utf-8",
    "utf-16",
    "utf-16-le",
    "utf-16-be",
    "iso8859-1",
    "ascii",
})
_XML_DECL_PREFIX_BYTES_RE = re.compile(rb"\A\s*<\?xml(?:\s|\Z)")
_XML_DECL_PREFIX_STR_RE = re.compile(r"\A\s*<\?xml(?:\s|\Z)")
_XML_DECL_BYTES_RE = re.compile(rb"\A\s*<\?xml\s+([^?]*?)\?>")
_XML_DECL_STR_RE = re.compile(r"\A\s*<\?xml\s+([^?]*?)\?>")
_XML_ENCODING_BYTES_RE = re.compile(rb"""\bencoding\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_XML_ENCODING_STR_RE = re.compile(r"""\bencoding\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.IGNORECASE)
_FORBIDDEN_XML_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.IGNORECASE)


class XMLSecurityError(ValueError):
    """Raised when an XML payload violates size, encoding, DTD, or depth bounds."""


def _canonical_encoding(raw_name: str) -> str:
    try:
        name = codecs.lookup(raw_name.strip()).name
    except (LookupError, ValueError) as exc:
        raise XMLSecurityError("Unsupported XML encoding") from exc
    if name not in _ALLOWED_XML_ENCODINGS:
        raise XMLSecurityError("Unsupported XML encoding")
    return name


def _match_xml_decl_str(text: str) -> re.Match[str] | None:
    if _XML_DECL_PREFIX_STR_RE.match(text):
        match = _XML_DECL_STR_RE.match(text[:MAX_XML_DECL_BYTES])
        if match is None:
            raise XMLSecurityError("XML declaration too long")
        return match
    return None


def _match_xml_decl_bytes(raw: bytes) -> re.Match[bytes] | None:
    if _XML_DECL_PREFIX_BYTES_RE.match(raw):
        match = _XML_DECL_BYTES_RE.match(raw[:MAX_XML_DECL_BYTES])
        if match is None:
            raise XMLSecurityError("XML declaration too long")
        return match
    return None


def _declared_encoding_str(text: str) -> str | None:
    match = _match_xml_decl_str(text)
    if not match:
        return None
    enc_match = _XML_ENCODING_STR_RE.search(match.group(1))
    if not enc_match:
        return None
    return _canonical_encoding(enc_match.group(1) or enc_match.group(2) or "")


def _decode_xml_bytes(raw: bytes) -> str:
    if (
        raw.startswith((b"\xff\xfe\x00\x00", b"\x00\x00\xfe\xff"))
        or raw.startswith((b"<\x00\x00\x00", b"\x00\x00\x00<"))
    ):
        raise XMLSecurityError("Unsupported XML encoding")
    bom_encoding: str | None = None
    strip_utf8_bom = False
    if raw.startswith(b"\xff\xfe"):
        bom_encoding = "utf-16-le"
        codec = "utf-16"
    elif raw.startswith(b"\xfe\xff"):
        bom_encoding = "utf-16-be"
        codec = "utf-16"
    elif raw.startswith(b"<\x00"):
        bom_encoding = "utf-16-le"
        codec = "utf-16-le"
    elif raw.startswith(b"\x00<"):
        bom_encoding = "utf-16-be"
        codec = "utf-16-be"
    elif raw.startswith(b"\xef\xbb\xbf"):
        strip_utf8_bom = True
        bom_encoding = "utf-8"
        codec = "utf-8"
    else:
        codec = "utf-8"
        decl_match = _match_xml_decl_bytes(raw)
        if decl_match:
            enc_match = _XML_ENCODING_BYTES_RE.search(decl_match.group(1))
            if enc_match:
                enc_raw = enc_match.group(1) or enc_match.group(2) or b""
                try:
                    enc_label = enc_raw.decode("ascii")
                except UnicodeDecodeError as exc:
                    raise XMLSecurityError("Unsupported XML encoding") from exc
                codec = _canonical_encoding(enc_label)
                if codec.startswith("utf-16"):
                    raise XMLSecurityError("XML encoding mismatch")
    source_bytes = raw[3:] if strip_utf8_bom else raw
    try:
        text = source_bytes.decode(codec, errors="strict")
    except UnicodeDecodeError as exc:
        raise XMLSecurityError("Invalid XML encoding") from exc
    declared = _declared_encoding_str(text)
    if declared is not None and bom_encoding is not None:
        if bom_encoding.startswith("utf-16"):
            compatible = declared in ("utf-16", bom_encoding)
        else:
            compatible = declared in ("utf-8", "ascii")
        if not compatible:
            raise XMLSecurityError("XML encoding mismatch")
    return text.lstrip("\ufeff")


class _BoundedTreeBuilder(ET.TreeBuilder):
    def __init__(self, *, max_elements: int, max_depth: int, max_attributes: int):
        super().__init__()
        self._max_elements = max_elements
        self._max_depth = max_depth
        self._max_attributes = max_attributes
        self._elements = 0
        self._depth = 0

    def start(self, tag, attrs):
        self._elements += 1
        if self._elements > self._max_elements:
            raise XMLSecurityError("XML element limit exceeded")
        self._depth += 1
        if self._depth > self._max_depth:
            raise XMLSecurityError("XML nesting depth limit exceeded")
        if len(attrs) > self._max_attributes:
            raise XMLSecurityError("XML attribute limit exceeded")
        return super().start(tag, attrs)

    def end(self, tag):
        self._depth -= 1
        return super().end(tag)


def _reject_xml_construct(*_args):
    raise XMLSecurityError("DTD and entity declarations are unsupported")


def parse_safe_xml(
    source: str | bytes | bytearray | memoryview,
    *,
    max_bytes: int = MAX_XML_BYTES,
    max_elements: int = MAX_XML_ELEMENTS,
    max_depth: int = MAX_XML_DEPTH,
    max_attributes: int = MAX_XML_ATTRIBUTES,
) -> ET.Element:
    """Safely decode and stream-parse XML without external dependencies."""
    if isinstance(source, str):
        if len(source) > max_bytes:
            raise XMLSecurityError("XML exceeds maximum size")
        text = source.lstrip("\ufeff")
        try:
            encoded_len = len(text.encode("utf-8"))
        except UnicodeEncodeError as exc:
            raise XMLSecurityError("Invalid XML character") from exc
        if encoded_len > max_bytes:
            raise XMLSecurityError("XML exceeds maximum size")
        _declared_encoding_str(text)
    elif isinstance(source, (bytes, bytearray, memoryview)):
        raw = bytes(source)
        if len(raw) > max_bytes:
            raise XMLSecurityError("XML exceeds maximum size")
        text = _decode_xml_bytes(raw)
    else:
        raise XMLSecurityError("Unsupported XML input")
    if "\x00" in text:
        raise XMLSecurityError("Invalid XML character")
    if _FORBIDDEN_XML_RE.search(text):
        raise XMLSecurityError("DTD and entity declarations are unsupported")
    decl_match = _match_xml_decl_str(text)
    if decl_match:
        normalized_decl = _XML_ENCODING_STR_RE.sub('encoding="utf-8"', decl_match.group(0), count=1)
        text = normalized_decl + text[decl_match.end():]
    try:
        utf8_bytes = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise XMLSecurityError("Invalid XML character") from exc
    builder = _BoundedTreeBuilder(
        max_elements=max_elements,
        max_depth=max_depth,
        max_attributes=max_attributes,
    )
    parser = ET.XMLParser(target=builder)
    expat_parser = getattr(parser, "parser", None)
    if expat_parser is not None:
        expat_parser.StartDoctypeDeclHandler = _reject_xml_construct
        expat_parser.EntityDeclHandler = _reject_xml_construct
        expat_parser.UnparsedEntityDeclHandler = _reject_xml_construct
        expat_parser.NotationDeclHandler = _reject_xml_construct
        expat_parser.ExternalEntityRefHandler = _reject_xml_construct
        if hasattr(expat_parser, "SetParamEntityParsing") and hasattr(expat, "XML_PARAM_ENTITY_PARSING_NEVER"):
            expat_parser.SetParamEntityParsing(expat.XML_PARAM_ENTITY_PARSING_NEVER)
    chunk_size = 65536
    for offset in range(0, len(utf8_bytes), chunk_size):
        parser.feed(utf8_bytes[offset:offset + chunk_size])
    return parser.close()


def xbrl(req):
    tree = parse_safe_xml(req.content, max_bytes=MAX_XML_BYTES)
    contexts={}
    units={}
    entities=set()
    identifiers=set()
    for node in tree:
        name=node.tag.split("}")[-1]
        if name in ("context","unit"):
            key=node.get("id")
            check(key and key not in identifiers,"Missing or duplicate XBRL identifier")
            identifiers.add(key)
        if name=="context":
            tags={child.tag.split("}")[-1]:child.text for child in node.iter()}
            if (tags.get("endDate") or tags.get("instant"))!=req.period:
                continue
            if tags.get("startDate"):
                days=(date.fromisoformat(req.period)-date.fromisoformat(tags["startDate"])).days+1
                if not (330<=days<=400 if req.frequency=="ANNUAL" else 80<=days<=100):
                    continue
            members=[(c.text or "").upper() for c in node.iter() if c.tag.endswith("Member")]
            if any(req.scope not in m for m in members):
                continue
            for child in node.iter():
                if child.tag.split("}")[-1]=="identifier" and child.text:
                    entities.add((child.get("scheme"),child.text.strip()))
            check(len(entities)<=1,"Select a filing for one reporting entity")
            contexts[node.get("id")]=True
        elif name=="unit":
            units[node.get("id")]=[str(c.text).split(":")[-1].upper() for c in node.iter() if c.tag.endswith("measure")]
    for node in tree:
        if node.get("contextRef") not in contexts or not node.text:
            continue
        name=node.tag.split("}")[-1]
        if name.upper()=="ISIN":
            check(node.text.strip()==req.isin,"Filing ISIN mismatch")
        if name in ALIASES:
            measures=units.get(node.get("unitRef"),[])
            if measures==(["INR","SHARES"] if ALIASES[name]=="eps" else ["INR"]):
                yield name,node.text,"inr"


def csv_items(req):
    rows=csv.DictReader(io.StringIO(req.content.lstrip("\ufeff")),strict=True)
    fields=rows.fieldnames or []
    check(len(fields)==len(set(fields)) and {"metric","value"}.issubset(fields),
          "Provide distinct CSV headers including metric and value")
    for row in rows:
        check(None not in row and row["metric"] and row["value"] is not None,
              "Check CSV column counts. Quote values containing commas.")
        unit=(row.get("unit") or req.unit).strip().lower()
        metric=NAMES.get(re.sub("[^a-z0-9]","",row["metric"].lower()))
        check(metric not in MONEY or unit in UNITS,"Unsupported monetary unit")
        yield row["metric"],row["value"],unit


def parse(req,now):
    check(valid_symbol(req.venue,req.symbol) and public_reference(req.source),"Check listing and public HTTPS source")
    try:
        pub=timestamp(req.published)
        check(pub<=now and date.fromisoformat(req.period)<=datetime.fromtimestamp(pub/1000,IST).date(),
              "Check publication and reporting dates")
        if req.format=="csv":
            items=csv_items(req)
        elif req.format=="json":
            pairs=json.loads(req.content,object_pairs_hook=lambda entries: entries)
            items=((name,value,req.unit) for name,value in pairs)
        else:
            items=xbrl(req)
        values={}
        unknown=[]
        for name,value,unit in items:
            result=normalize(name,value,unit)
            if result is None:
                unknown.append(name)
                continue
            key,amount=result
            check(key not in values,"Multiple values for "+key+". Select a single reporting context.")
            check(math.isfinite(amount),"Non-finite amount")
            values[key]=amount
        check(values,"No recognized facts for this filing and period")
        check(len(unknown)<=1000,"Too many unsupported fields")
        return values,unknown
    except (ArithmeticError,AttributeError,KeyError,TypeError,ValueError,ET.ParseError,csv.Error,RecursionError,InvalidOperation):
        check(False,"Invalid filing. Use metric,value CSV, a flat JSON object or a supported INR XBRL instance.")
