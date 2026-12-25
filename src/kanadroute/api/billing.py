"""User wallet, redemption code claim, and billing ledger endpoints."""

from __future__ import annotations

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select

from ..db.models import BillingLedger, RedemptionCode, User
from ..security.rbac import require_user

router = APIRouter(prefix="/api/billing", tags=["billing"])


class RedeemBody(BaseModel):
    code: str


@router.get("/summary")
async def summary(request: Request, user: User = Depends(require_user)):
    return {
        "quota_micro": user.quota_micro,
        "used_quota_micro": user.used_quota_micro,
    }


@router.get("/ledger")
async def ledger(request: Request, user: User = Depends(require_user)):
    kernel = request.app.state.kernel
    async with kernel.db.session() as session:
        rows = (
            await session.execute(
                select(BillingLedger)
                .where(BillingLedger.user_id == user.id)
                .order_by(BillingLedger.created_at.desc())
                .limit(100)
            )
        ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "kind": r.kind,
                "delta_micro": r.delta_micro,
                "balance_after_micro": r.balance_after_micro,
                "remark": r.remark,
                "created_at": r.created_at.isoformat() if r.created_at else None,
            }
            for r in rows
        ]
    }


@router.post("/redeem")
async def redeem(body: RedeemBody, request: Request, user: User = Depends(require_user)):
    kernel = request.app.state.kernel
    clean = body.code.strip()
    if not clean:
        raise HTTPException(status_code=400, detail="Redemption code is required")
    async with kernel.db.session() as session:
        rc = (
            await session.execute(select(RedemptionCode).where(RedemptionCode.code == clean))
        ).scalar_one_or_none()
        if rc is None:
            raise HTTPException(status_code=404, detail="Invalid redemption code")
        if rc.status != "unused":
            raise HTTPException(status_code=409, detail=f"Code is already {rc.status}")
        db_user = await session.get(User, user.id)
        if db_user is None:
            raise HTTPException(status_code=404, detail="User not found")
        rc.status = "used"
        rc.used_by_user_id = user.id
        rc.used_at = datetime.now(timezone.utc)
        db_user.quota_micro += rc.quota_micro
        session.add(
            BillingLedger(
                user_id=user.id,
                kind="redemption",
                delta_micro=rc.quota_micro,
                balance_after_micro=db_user.quota_micro,
                remark=f"兑换码: {rc.name or rc.code}",
                ref_id=rc.id,
            )
        )
        await session.commit()
        return {"ok": True, "added_micro": rc.quota_micro, "quota_micro": db_user.quota_micro}
