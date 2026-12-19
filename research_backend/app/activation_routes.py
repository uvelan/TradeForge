"""Local operator controls. No caller-specified report, threshold or activation time."""
from fastapi import APIRouter, HTTPException, Request

from . import paper_activation as activation, paper_runtime, holdings
from .markets.contracts import check
from .markets.instrument_registry import Key
from .paper_budget import Blocked

router = APIRouter(prefix="/activation",route_class=holdings._PrivateRoute)


def _health(request):
    return getattr(getattr(request.app.state,"activation_worker",None),"health","OFF")


@router.get("")
def status(request: Request,before: Key | None=None):
    try:
        return activation.snapshot(_health(request),before)
    except (KeyError,ValueError,Blocked):
        raise HTTPException(409,"Check the paper filter history") from None


@router.post("")
def update(request: Request,req: activation.Change):
    worker = paper_runtime._service(request)
    if req.action=="ENABLE":
        check(worker.health=="MONITORING" and _health(request) in ("WAITING","RECORDED"),
              "Check paper worker health before enabling changes",409)
    try:
        activation.change(req)
    except (KeyError,ValueError,Blocked):
        raise HTTPException(409,"Reload the paper filter controls") from None
    return status(request)
