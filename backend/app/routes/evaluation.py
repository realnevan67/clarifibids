from app.core.auth import require_admin_user
from fastapi import APIRouter, Depends, Query

router = APIRouter()


@router.post(
    "/api/v1/evaluation/run-benchmark", dependencies=[Depends(require_admin_user)]
)
async def trigger_benchmark(k: int = Query(4, ge=1, le=20)):
    from app.services.evaluation.manual_evaluation import evaluate

    return await evaluate(k=k)
