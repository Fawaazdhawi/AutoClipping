from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from app.api.routes_ai import router as ai_router
from app.api.routes_projects import router as projects_router
from app.api.routes_render import router as render_router
from app.api.routes_settings import router as settings_router
from app.api.routes_styles import router as styles_router
from app.config import DATA_DIR, PROJECT_ROOT

app = FastAPI(
    title="AutoClipping API",
    description="AI Gaming Auto-Clipper Backend (Local Ollama + Gemini API + FFmpeg NVENC)",
    version="1.0.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=[
        "http://127.0.0.1:5173",
        "http://localhost:5173",
        "http://127.0.0.1:8000",
        "http://localhost:8000",
    ],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(settings_router)
app.include_router(styles_router)
app.include_router(projects_router)
app.include_router(ai_router)
app.include_router(render_router)

# Serve preview frames and rendered MP4 clips with HTTP Range support
app.mount("/media", StaticFiles(directory=str(DATA_DIR)), name="media")

# Serve production frontend build if available
FRONTEND_DIST = PROJECT_ROOT / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="frontend-assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = FRONTEND_DIST / full_path
        if full_path and candidate.exists() and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(FRONTEND_DIST / "index.html"))
