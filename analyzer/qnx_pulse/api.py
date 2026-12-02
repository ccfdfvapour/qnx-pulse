"""Local-only by default; uploaded files stay in memory and are never executed."""
import json
from importlib.resources import files
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from . import __version__
from .boot import BuildError, inspect_build
from .demo import scenario
from .engine import analyze
from .models import AnalysisOptions, Report
from .parser import MAX_BYTES, TraceError, parse_trace
from .recommend import recommend


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    trace_text: str = Field(min_length=1, max_length=MAX_BYTES)
    format: Literal["auto", "json", "jsonl", "csv", "traceprinter"] = "auto"
    cycles_per_sec: float | None = Field(default=None, gt=0)
    cpu_count: int | None = Field(default=None, ge=1, le=4096)
    build_text: str | None = Field(default=None, max_length=1_048_576)
    manifest: dict | None = None
    options: AnalysisOptions = Field(default_factory=AnalysisOptions)


class BootRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    build_text: str = Field(min_length=1, max_length=1_048_576)
    manifest: dict | None = None


class RecommendRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    report: Report
    api_key: str | None = Field(default=None, max_length=4096, repr=False)
    base_url: str = Field(default="https://api.openai.com/v1", max_length=2048)
    model: str = Field(default="gpt-4.1-mini", min_length=1, max_length=256)


def demo_payload(fixed: bool = False) -> dict:
    data = files("qnx_pulse").joinpath("data")
    build = data.joinpath("fixed.build" if fixed else "broken.build").read_text(encoding="utf-8")
    manifest = json.loads(data.joinpath("dependencies.json").read_text(encoding="utf-8"))
    trace = scenario(fixed)
    boot = inspect_build(build, manifest)
    report = analyze(parse_trace(json.dumps(trace)), boot=boot)
    return dict(report=report.model_dump(), build_text=build, manifest=manifest, trace=trace)


def create_app(frontend_dir: Path | None = None) -> FastAPI:
    app = FastAPI(title="QNX-Pulse", version=__version__, description="Host diagnostics for QNX 8.0. Times are microseconds; synthetic fixtures are labelled.")
    app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
                       allow_methods=["GET", "POST"], allow_headers=["Content-Type"])

    @app.middleware("http")
    async def size_limit(request: Request, call_next):
        # Bound the body before Pydantic/JSON allocates it, including chunked uploads.
        if request.method == "POST":
            chunks, total = [], 0
            async for chunk in request.stream():
                total += len(chunk)
                if total > 20 * 1024 * 1024:
                    from fastapi.responses import JSONResponse
                    return JSONResponse(status_code=413, content={"detail": "request exceeds 20 MiB"})
                chunks.append(chunk)
            request._body = b"".join(chunks)
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/health")
    def health():
        return dict(status="ok", version=__version__, target="QNX 8.0", storage="in-memory")

    @app.get("/api/demo")
    def demo(mode: Literal["broken", "fixed"] = "broken"):
        return demo_payload(mode == "fixed")

    @app.post("/api/analyze", response_model=Report)
    def analyze_upload(body: AnalyzeRequest):
        try:
            trace = parse_trace(body.trace_text, body.format, body.cycles_per_sec, body.cpu_count)
            boot = inspect_build(body.build_text, body.manifest) if body.build_text else None
            return analyze(trace, body.options, boot)
        except (TraceError, BuildError) as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/boot")
    def boot_upload(body: BootRequest):
        try:
            return inspect_build(body.build_text, body.manifest)
        except BuildError as exc:
            raise HTTPException(422, str(exc)) from exc

    @app.post("/api/recommend")
    async def recommendations(body: RecommendRequest):
        try:
            return await recommend(body.report, body.api_key, body.base_url, body.model)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    if frontend_dir is not None and (frontend_dir / "index.html").is_file():
        if (frontend_dir / "assets").is_dir():
            app.mount("/assets", StaticFiles(directory=frontend_dir / "assets"), name="assets")

        @app.get("/", include_in_schema=False)
        def index():
            return FileResponse(frontend_dir / "index.html")
    return app


app = create_app()
