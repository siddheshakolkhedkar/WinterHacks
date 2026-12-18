from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.cold_wave import router as cold_wave_router
from app.api.doses import router as doses_router
from app.api.health import router as health_router
from app.api.internal import router as internal_router
from app.api.medicines import router as medicines_router
from app.api.notifications import router as notifications_router
from app.api.onboarding import router as onboarding_router
from app.api.push import router as push_router
from app.api.scanner import router as scanner_router
from app.api.schedules import router as schedules_router
from app.config import get_settings

app = FastAPI(title="Medicine Assistant API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
)
app.include_router(health_router, prefix="/api/v1")
app.include_router(onboarding_router, prefix="/api/v1")
app.include_router(doses_router, prefix="/api/v1")
app.include_router(medicines_router, prefix="/api/v1")
app.include_router(schedules_router, prefix="/api/v1")
app.include_router(cold_wave_router, prefix="/api/v1")
app.include_router(scanner_router, prefix="/api/v1")
app.include_router(notifications_router, prefix="/api/v1")
app.include_router(push_router, prefix="/api/v1")
app.include_router(internal_router, prefix="/api/v1")


@app.exception_handler(RequestValidationError)
async def invalid_request(request: Request, exc: RequestValidationError) -> JSONResponse:
    # Validation errors can contain the submitted password or invitation credential.
    return JSONResponse({"detail": "Invalid request."}, status_code=422)


@app.middleware("http")
async def prevent_private_response_caching(request: Request, call_next):
    response = await call_next(request)
    if request.url.path.startswith("/api/v1/") and request.url.path != "/api/v1/health":
        response.headers["Cache-Control"] = "no-store"
    return response
