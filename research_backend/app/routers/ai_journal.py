"""AI export packages, review ingestion/integrity, and journal routes."""
from __future__ import annotations

import asyncio
from hashlib import sha256

from fastapi import APIRouter, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse

from ..historical_packages import HistoricalReview
from ..review_integrity import ReviewUploadRoute
from ..schemas import JournalInput, ReviewInput, ReviewV1

packages_router = APIRouter()
review_upload = APIRouter(route_class=ReviewUploadRoute)
router = APIRouter()


def _main():
    from .. import main
    return main


@packages_router.post('/api/ai/exports/{uid}',status_code=201)
def create_export(uid:str, plan_version:int|None=Query(None,ge=1)):return _main().export_ai(uid,plan_version)


@packages_router.get('/api/ai/packages')
def list_packages():return _main().rows('SELECT id,trade_id,plan_version,knowledge_cutoff,sha256,created_at FROM ai_packages WHERE trade_id IS NOT NULL ORDER BY created_at DESC')


@packages_router.get('/api/ai/packages/{pkg}/download')
def download_ai(pkg:str):
    m = _main()
    p=m.one('SELECT * FROM ai_packages WHERE id=?',(pkg,))
    if not p:raise HTTPException(404,'Package not found')
    payload=m.domain.read_package_bytes(p,missing_status=404,missing_detail="Package file missing",
                                      checksum_detail="Export checksum mismatch")
    return Response(payload,media_type='application/zip',headers={'Content-Disposition':f'attachment; filename="{pkg}.zip"'})


@review_upload.post('/api/ai/reviews',status_code=201)
async def import_review(review: HistoricalReview | ReviewV1 | ReviewInput, request: Request):
    m = _main()
    original = await request.body()
    importer = m.import_historical if isinstance(review, HistoricalReview) else m.import_ai
    return await asyncio.to_thread(importer, review, original)


@router.get('/api/ai/reviews/{review_id}/original')
def download_review_original(review_id: str):
    row = _main().one("SELECT body,sha256 FROM ai_review_originals WHERE review_id=?", (review_id,))
    if row is None:
        raise HTTPException(404, "Original AI review response unavailable")
    if sha256(row["body"]).hexdigest() != row["sha256"]:
        raise HTTPException(409, "Original AI review checksum mismatch")
    return Response(row["body"], media_type="application/json",
                    headers={"Content-Disposition": 'attachment; filename="ai-review.json"'})


@router.get('/api/ai/reviews')
def reviews():
    return _main().rows("""SELECT id,package_id,assessment,verification,created_at,
        COALESCE(i.status,'ORIGINAL_UNAVAILABLE') AS original_integrity,i.duplicate_key,i.corrects_review_id,
        EXISTS(SELECT 1 FROM recorded_package_sources src WHERE src.package_id=ai_reviews.package_id) AS recorded_package,
        EXISTS(SELECT 1 FROM ai_review_originals WHERE review_id=ai_reviews.id) AS has_original
        FROM ai_reviews LEFT JOIN ai_review_integrity i ON i.review_id=ai_reviews.id ORDER BY ai_reviews.rowid DESC""")


@router.get('/api/journal')
def journal():return _main().journal_list()


@router.post('/api/journal',status_code=201)
def new_journal(entry:JournalInput):return _main().journal_add(entry)


@router.get('/api/journal/trade-decisions')
def journal_trade_decisions(limit: int = Query(200, ge=1, le=200),
                            before: str | None = Query(None, min_length=1, max_length=80)):
    return _main().domain.trade_journal_page(limit, before)


@router.get('/api/journal/download')
def journal_download():
    return FileResponse(_main().domain.JOURNAL_FILE,media_type='text/markdown',filename='Forex Intraday Trading - Master Learning Journal.md')
