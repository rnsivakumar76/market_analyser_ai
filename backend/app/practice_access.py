import os
from typing import Literal, Optional
from . import execution_config
from fastapi import HTTPException, Request

from .auth import get_current_user
from .practice_execution import require_owner


async def trading_environment(environment: Optional[Literal['practice', 'live']] = None,
                              broker: Optional[Literal['oanda', 'capital']] = None):
    selected = broker or 'oanda'
    if selected == 'capital' and environment == 'live':
        raise HTTPException(status_code=422, detail='Capital integration is a demo-only practice environment')
    target = 'practice' if selected == 'capital' else (environment or execution_config.environment())
    with execution_config.use_broker(selected), execution_config.use_environment(target):
        yield execution_config.environment()


async def get_trading_user(request: Request):
    if request.headers.get('x-internal-trigger'):
        raise HTTPException(status_code=403, detail='Internal-trigger headers cannot authorize trading APIs')
    if not os.environ.get('JWT_SECRET_KEY'):
        raise HTTPException(status_code=503, detail='Trading requires an explicitly configured authentication secret')
    return await get_current_user(request)


async def get_practice_owner(request: Request):
    user_id = await get_trading_user(request)
    try:
        require_owner(user_id)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    return user_id
