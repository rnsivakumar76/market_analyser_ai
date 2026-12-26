import os

from fastapi import APIRouter
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import JSONResponse

from .models import OptionalFeatures


router = APIRouter()


@router.get('/api/features', response_model=OptionalFeatures)
def optional_features():
    return OptionalFeatures(**{name: os.environ.get(f'FEATURE_{name.upper()}_ENABLED', '').lower() == 'true'
                               for name in OptionalFeatures.model_fields})


class OptionalFeaturesMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request, call_next):
        roots = {'/api/journal': ('journal',), '/api/admin/migrate-journal': ('journal',),
                 '/api/trading-policies': ('policies',), '/api/signal-scan': ('scanner', 'policies'),
                 '/api/signals': ('scanner',)}
        features = optional_features()
        path = request.url.path.rstrip('/')
        for root, names in roots.items():
            if path == root or path.startswith(root + '/'):
                for name in names:
                    if not getattr(features, name):
                        return JSONResponse(status_code=503, content={
                            'detail': f'The optional {name} feature is temporarily disabled. Saved data is retained.'})
        return await call_next(request)
