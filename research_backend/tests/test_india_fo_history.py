"""Dated equity links come from the exchange and cannot create same-session membership."""
from datetime import date
import io
from zipfile import ZipFile

import pytest
from scripts import india_fo_history as fo


def packed(day, segment, csv):
    buf = io.BytesIO()
    with ZipFile(buf, "w") as out:
        out.writestr(fo.location(day, segment).split("/")[-1][:-4], csv)
    return buf.getvalue()


def test_legacy_stock_futures_only_and_unmatched_cash():
    d = date(2022, 1, 3)
    assert fo.location(d, "FO").endswith("2022/JAN/fo03JAN2022bhav.csv.zip")
    data = packed(d, "FO", "INSTRUMENT,SYMBOL,TIMESTAMP\nFUTIDX,NIFTY,03-JAN-2022\n"
                  "FUTSTK,ITC,03-JAN-2022\nFUTSTK,ITC,03-JAN-2022\nFUTSTK,OLD,03-JAN-2022\n")
    cash = packed(d, "CM", "SERIES,SYMBOL,ISIN,TIMESTAMP\nEQ,ITC,INE154A01025,03-JAN-2022\n")
    result = fo.join(fo.parse(data, d, "FO"), fo.parse(cash, d, "CM"))
    assert result == {"ITC": "NSE_EQ|INE154A01025", "OLD": None}


def test_offline_missing_date_blocks_publication(tmp_path):
    archive = tmp_path/"input"
    archive.mkdir()
    (archive/"inventory.json").write_text(
        '{"listings":{"ITC":"NSE_EQ|INE154A01025"},"start":"2022-01-03","end":"2022-01-03"}')
    (archive/"daily.json").write_text('{"ITC":{"dates":["2022-01-03"]}}')
    root = tmp_path/"output"
    with pytest.raises(FileNotFoundError):
        fo.collect(archive, root, offline=True)
    assert not (root/"summary.json").exists()


def test_modern_exchange_date_and_identity():
    d = date(2024, 7, 8)
    assert fo.location(d, "FO").endswith("fo/BhavCopy_NSE_FO_0_0_0_20240708_F_0000.csv.zip")
    header = "TradDt,Sgmt,Src,FinInstrmTp,TckrSymb,SctySrs,ISIN\n"
    valid = "2024-07-08,CM,NSE,STK,ITC,EQ,INE154A01025\n"
    for row in (valid.replace("08,", "09,"), valid.replace("NSE", "BSE"), valid.replace("CM", "FO"),
                valid+valid, valid.replace("INE154A01025", "missing")):
        with pytest.raises(ValueError):
            fo.parse(packed(d,"CM",header+row), d, "CM")
    futures = "2024-07-08,FO,NSE,STF,ITC,,\n2024-07-08,FO,NSE,STO,OTHER,,\n"
    assert set(fo.parse(packed(d,"FO",header+futures), d, "FO")) == {"ITC"}


def test_revised_archive_allows_only_matching_directory_and_date():
    day = date(2023, 2, 13)
    name = "fo13FEB2023bhav.csv"

    def revised(folder, stamp):
        buf = io.BytesIO()
        with ZipFile(buf, "w") as z:
            z.writestr(folder+"/"+name, f"INSTRUMENT,SYMBOL,TIMESTAMP\nFUTSTK,ITC,{stamp}\n")
        return fo.parse(buf.getvalue(), day, "FO")

    assert revised("fo13FEB2023bhav_revised.csv", "13-Feb-2023") == {"ITC":None}
    for folder, stamp in (("fo13FEB2023bhav_revised.csv", "14-Feb-2023"),
                          ("fo12FEB2023bhav_revised.csv", "13-Feb-2023"), ("..", "13-Feb-2023")):
        with pytest.raises(ValueError):
            revised(folder, stamp)
