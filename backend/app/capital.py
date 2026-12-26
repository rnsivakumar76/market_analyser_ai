from datetime import datetime, timezone
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from . import capital_broker as broker
from .models import CapitalAccountStatus, CapitalAccountDiscovery, CapitalMarketsResponse, CapitalMarketDetails, CapitalPositionsResponse
from .practice_access import get_practice_owner


def no_store(response: Response):
    response.headers['Cache-Control'] = 'no-store'


def demo_environment(environment: Literal['practice'] = 'practice'):
    return environment


router = APIRouter(prefix='/api/capital', tags=['Capital demo read-only'],
                   dependencies=[Depends(get_practice_owner), Depends(demo_environment), Depends(no_store)])


def read(operation, discovery=False):
    try:
        return operation(broker.client(discovery=discovery))
    except broker.CapitalError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from None
    except (AttributeError, KeyError, TypeError, ValueError):
        raise HTTPException(status_code=502, detail='Capital demo returned incomplete account or market data.') from None


@router.get('/accounts/discovery', response_model=CapitalAccountDiscovery)
def discover_accounts():
    return read(lambda client: CapitalAccountDiscovery(**client.discover()), discovery=True)


@router.get('/account', response_model=CapitalAccountStatus)
def account():
    try:
        return CapitalAccountStatus(**broker.client().account())
    except broker.CapitalError as exc:
        return CapitalAccountStatus(enabled=broker.enabled(), connected=False,
                                    checked_at=datetime.now(timezone.utc).isoformat(), error=str(exc))
    except (AttributeError, KeyError, TypeError, ValueError):
        return CapitalAccountStatus(enabled=broker.enabled(), connected=False,
                                    checked_at=datetime.now(timezone.utc).isoformat(), error='Capital demo account response is incomplete.')


@router.get('/markets', response_model=CapitalMarketsResponse)
def markets(search: Annotated[str, Query(min_length=2, max_length=80)]):
    return read(lambda client: CapitalMarketsResponse(**client.markets(search)))


@router.get('/markets/{epic}', response_model=CapitalMarketDetails)
def market(epic: str):
    return read(lambda client: CapitalMarketDetails(**client.market(epic)))


@router.get('/positions', response_model=CapitalPositionsResponse)
def positions():
    return read(lambda client: CapitalPositionsResponse(**client.positions()))
