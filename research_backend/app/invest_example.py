"""A deterministic, in-memory investment book. All names and values are illustrative."""
from . import holdings
from .investment import Study
from .markets.contracts import digest
from .markets.company_history import VERSION


def build(concentrated=False):
    book = holdings._Book("lesson")
    def event(key,day,kind,**fields):
        item = holdings.EVENT.validate_python(dict(key=key,day=day,kind=kind,**fields))
        at = holdings._day_end(day)
        book.append(item,holdings._evidence(None,item,at,book.state),at)

    start,day = "2026-02-03","2026-02-04"
    event("cash",start,"OPEN",inr=1_000_000,usd=0)
    event("first",start,"SIGNAL",venue="NSE",symbol="ALPHA",isin="INE000A01001",
          side="BUY",period="D1",horizon="INVEST",quantity=20,limit=10000,fee=500,review_date="2026-06-30")
    event("fill",day,"SESSION",venue="NSE",symbol="ALPHA",open=10000,high=11000,low=9800,close=10500)
    rows,records = [],{}
    for i,(symbol,price,target) in enumerate([("ALPHA",10500,1500),("BRAVO",8000,3600 if concentrated else 2000)]):
        source = "https://example.org/synthetic/"+symbol
        isin = f"INE000A0100{i+1}"
        rows.append(dict(issuer=symbol,venue="NSE",symbol=symbol,isin=isin,price=price,target_bps=target,
                         shares=100000,source=source,review="2026-06-30",
                         thesis="Check whether cash generation keeps pace with sales.",
                         counterevidence="Revisit if costs increase faster than revenue.",
                         governance="Synthetic disclosure reviewed for this exercise."))
        versions = records[symbol] = []
        def add(kind,key,**terms):
            item = VERSION.validate_python(dict(kind=kind,key=key,source=source,
                published="2025-06-02T10:00:00+05:30",**terms)).model_dump()
            versions.append(dict(item,id=digest([symbol,item]),received_ms=holdings._day_end("2025-06-03")))
        add("LISTING","listing",venue="NSE",symbol=symbol,isin=isin,start="2022-01-01")
        add("SECTOR","sector",sector="Components",start="2022-01-01")
        add("MEMBERSHIP","member",venue="NSE",isin=isin,index="SAMPLE",start="2022-01-01")
        for year,revenue in [(2024,400000000),(2025,480000000+i*10000000)]:
            add("FILING","fy"+str(year),period=f"{year}-03-31",scope="CONSOLIDATED",frequency="ANNUAL",
                unit="PAISE",currency="INR",values=dict(revenue=revenue,net_income=revenue//10,
                equity=200000000,debt=80000000,operating_cash_flow=70000000,capex=20000000,
                cash=30000000,ebitda=90000000))
    study = Study(portfolio="lesson",head=book.head,day=day,scope="CONSOLIDATED",rows=rows,
                  policy=dict(issuer_bps=3000,sector_bps=4000,invested_bps=8000,turnover_bps=5000,
                              threshold_bps=200,fee_bps=15,fixed_fee=100),
                  benchmark=dict(name="Sample total return",source="https://example.org/synthetic/index",
                                 basis="TOTAL_RETURN",currency="INR",points=[
                                     dict(day=start,value=10000),dict(day=day,value=10045)]))
    return book,study,records
