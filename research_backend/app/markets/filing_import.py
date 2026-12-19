"""Explicit, offline company filing imports. Monetary values are normalized to INR."""
import csv
import io
import json
import math
import re
import xml.etree.ElementTree as ET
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


def xbrl(req):
    check(not re.search(r"<!DOCTYPE|<!ENTITY",req.content,re.I),"DTD and entity declarations are unsupported")
    tree=ET.fromstring(req.content)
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
