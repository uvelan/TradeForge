"""Health and overview routes extracted from research_backend.app.main."""
from __future__ import annotations

from fastapi import APIRouter

router = APIRouter()


def _main():
    from .. import main
    return main


@router.get('/api/health')
def health():return {'status':'ok','mode':'LOCAL_SINGLE_USER','execution_enabled':False,'time_utc':_main().utc_now()}


@router.get('/api/overview')
def overview():
    m = _main()
    return {'analytics':m.analytics(), 'mt5':m.mt5_connection(),
      'datasets':m.rows('SELECT * FROM datasets ORDER BY created_at DESC LIMIT 5'),
      'recent_trades':m.list_trades()[:5], 'recent_reviews':m.rows('SELECT * FROM ai_reviews ORDER BY created_at DESC LIMIT 5'),
      'journal_count':m.one('SELECT count(*) AS n FROM journal_entries')['n']}
