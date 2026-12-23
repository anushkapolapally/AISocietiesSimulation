"""HTTP and WebSocket interface to the configuration model and the live session."""

from __future__ import annotations

import asyncio
import io
import json
import re
import tempfile
import zipfile
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import Body, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.responses import JSONResponse

import ui
from config import SimulationConfig, baseline, check_config, load_config, save_config
from engine import ConfigurationError
from engine.report import agent_detail, charts
from interfaces import default_registry
from runner import export_run

from .session import Session

UI_FOLDER = Path(ui.__file__).parent
NAME = re.compile(r"^\w[\w .-]{0,79}$")
STATE_INTERVAL_S, CHART_INTERVAL_S = 0.2, 1.0


class Control(BaseModel):
    action: Literal["pause", "resume", "step", "restart", "speed"]
    speed: float | None = Field(default=None, gt=0, le=100_000)


class SameOriginOnly:
    """Refuse requests that another website makes through the researcher's browser."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        if scope["type"] in ("http", "websocket"):
            headers = {k.decode().lower(): v.decode("latin-1") for k, v in scope["headers"]}
            origin = headers.get("origin")
            if origin and urlsplit(origin).netloc != headers.get("host"):
                if scope["type"] == "websocket":
                    await send({"type": "websocket.close", "code": 1008})
                else:
                    await JSONResponse({"detail": "Cross-site request refused."}, 403)(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _issues(raw: Any) -> tuple[SimulationConfig | None, list[dict[str, str]]]:
    """Structural and compatibility problems, in one format."""
    try:
        config = SimulationConfig.model_validate(raw)
    except ValidationError as error:
        return None, [
            {"level": "error", "path": ".".join(map(str, e["loc"])), "message": e["msg"].removeprefix("Value error, ")}
            for e in error.errors()
        ]
    return config, [issue.model_dump() for issue in check_config(config)]


def create_app(saved_folder: Path, examples_folder: Path | None = None, hosts: tuple[str, ...] = ()) -> FastAPI:
    session = Session()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        yield
        await session.stop()

    app = FastAPI(title="AI Society", lifespan=lifespan)
    app.state.session = session
    app.add_middleware(SameOriginOnly)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver", *hosts])

    def folders() -> dict[str, Path]:
        found = {"saved": saved_folder}
        return {**found, "example": examples_folder} if examples_folder else found

    @app.get("/api/schema")
    async def schema() -> dict[str, Any]:
        return {
            "schema": SimulationConfig.model_json_schema(), "baseline": baseline().model_dump(mode="json"),
            "agent_types": [{
                "name": r.name, "description": r.description, "suggested_latency_s": r.suggested_latency_s,
                "interactive": r.interactive, "params_schema": r.params_schema(),
            } for r in default_registry.all()],
        }

    @app.post("/api/config/check")
    async def check(raw: dict[str, Any] = Body()) -> dict[str, Any]:
        config, issues = _issues(raw)
        return {"issues": issues, "config": config.model_dump(mode="json") if config else None}

    @app.get("/api/configs")
    async def list_configs() -> list[dict[str, str]]:
        return [
            {"kind": kind, "name": path.stem}
            for kind, folder in folders().items() if folder.is_dir() for path in sorted(folder.glob("*.json"))
        ]

    @app.get("/api/configs/{kind}/{name}")
    async def read_config(kind: str, name: str) -> dict[str, Any]:
        path = folders().get(kind, saved_folder) / f"{name}.json"
        if not NAME.match(name) or not path.is_file():
            raise HTTPException(404, "No such configuration.")
        try:
            return load_config(path).model_dump(mode="json")
        except ValidationError as error:
            raise HTTPException(422, f"{name}.json is not a valid configuration: {error.errors()[0]['msg']}")

    @app.put("/api/configs/saved/{name}")
    async def write_config(name: str, raw: dict[str, Any] = Body()) -> dict[str, str]:
        config, issues = _issues(raw)
        if not NAME.match(name):
            raise HTTPException(422, "Use letters, digits, spaces, dots, dashes and underscores in the name.")
        if config is None:
            raise HTTPException(422, f"{issues[0]['path']}: {issues[0]['message']}")
        saved_folder.mkdir(parents=True, exist_ok=True)
        save_config(config, saved_folder / f"{name}.json")
        return {"saved": name}

    @app.post("/api/run")
    async def run(raw: dict[str, Any] = Body()) -> dict[str, Any]:
        config, issues = _issues(raw)
        if config is None:
            raise HTTPException(422, f"{issues[0]['path']}: {issues[0]['message']}")
        try:
            await session.launch(config)
        except ConfigurationError as error:
            raise HTTPException(422, str(error))
        return session.state()

    @app.post("/api/control")
    async def control(request: Control) -> dict[str, Any]:
        if session.sim is None:
            raise HTTPException(409, "Start a run first.")
        if request.action == "restart":
            await session.restart()
        elif request.action == "step":
            session.step()
        elif request.action == "speed":
            session.set_speed(request.speed)
        else:
            session.play(request.action == "resume")
        return {"status": session.status}

    @app.get("/api/state")
    async def state() -> dict[str, Any]:
        return session.state()

    @app.get("/api/agents/{agent_id}")
    async def agent(agent_id: str) -> dict[str, Any]:
        if session.sim is None or agent_id not in session.sim.world.agents:
            raise HTTPException(404, "No such agent.")
        return agent_detail(session.sim, agent_id)

    @app.post("/api/agents/{agent_id}/action")
    async def act(agent_id: str, action: dict[str, Any] = Body(), decision_id: str | None = None) -> dict[str, str]:
        controller = session.sim.controllers.get(agent_id) if session.sim else None
        if controller is None or not hasattr(controller, "submit"):
            raise HTTPException(404, "This agent is not controlled by a person.")
        if decision_id is not None and session.waiting.get(agent_id) != decision_id:
            raise HTTPException(409, "This decision has already been made. The form now shows the next one.")
        try:
            controller.submit(action)
        except ValidationError as error:
            raise HTTPException(422, "; ".join(e["msg"] for e in error.errors()))
        except RuntimeError as error:
            raise HTTPException(409, str(error))
        session.version += 1
        return {"status": "accepted"}

    @app.get("/api/export")
    async def export() -> Response:
        if session.sim is None:
            raise HTTPException(409, "Start a run first.")
        experiment = session.sim.config.experiment
        name = f"{experiment.name}-seed{experiment.seed}"
        buffer = io.BytesIO()
        with tempfile.TemporaryDirectory() as folder:
            export_run(session.sim, folder)
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                for path in sorted(Path(folder).iterdir()):
                    archive.write(path, f"{name}/{path.name}")
        safe = re.sub(r"[^A-Za-z0-9._-]", "_", name)
        return Response(buffer.getvalue(), media_type="application/zip",
                        headers={"Content-Disposition": f'attachment; filename="{safe}.zip"'})

    @app.websocket("/api/live")
    async def live(socket: WebSocket) -> None:
        """Push state when it changes, and charts at most once a second."""
        await socket.accept()

        async def push() -> None:
            state_revision: Any = None
            chart_version = -1
            chart_due = 0.0
            clock = asyncio.get_running_loop().time
            while True:
                if session.revision != state_revision:
                    state_revision = session.revision
                    await socket.send_text(json.dumps({"state": session.state()}))
                if session.sim and session.version != chart_version and (
                    clock() >= chart_due or session.status != "running"
                ):
                    chart_version, chart_due = session.version, clock() + CHART_INTERVAL_S
                    await socket.send_text(json.dumps({"charts": charts(session.sim), "run_id": session.run_id}))
                await asyncio.sleep(STATE_INTERVAL_S)

        sender = asyncio.create_task(push())
        try:
            while True:
                await socket.receive_text()
        except WebSocketDisconnect:
            pass
        finally:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)

    app.mount("/", StaticFiles(directory=UI_FOLDER, html=True), name="ui")
    return app
