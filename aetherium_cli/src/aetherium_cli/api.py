from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any

from .config import load_mission
from .engine import MissionEngine
from .events import GLOBAL_EVENT_BUS
from .models import MissionConfig
from .storage import Storage


class MissionSupervisor:
    def __init__(self, db_path: str | Path, sessions_dir: str | Path = "sessions") -> None:
        self.db_path = str(db_path)
        self.sessions_dir = str(sessions_dir)
        self.tasks: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    async def start(self, mission_id: str) -> dict[str, Any]:
        async with self._lock:
            task = self.tasks.get(mission_id)
            if task and not task.done():
                return {"mission_id": mission_id, "status": "already_running"}
            storage = Storage(self.db_path)
            try:
                mission = storage.load_mission_config(mission_id)
                if mission is None:
                    return {"mission_id": mission_id, "status": "not_found"}
                storage.set_status(mission_id, "running")
            finally:
                storage.close()
            self.tasks[mission_id] = asyncio.create_task(self._run_mission(mission_id, mission))
            return {"mission_id": mission_id, "status": "started"}

    async def _run_mission(self, mission_id: str, mission: MissionConfig) -> None:
        storage = Storage(self.db_path)
        try:
            await MissionEngine(
                mission,
                storage,
                mission_id=mission_id,
                event_bus=GLOBAL_EVENT_BUS,
                sessions_dir=self.sessions_dir,
            ).run()
        finally:
            storage.close()

    async def pause(self, mission_id: str) -> dict[str, Any]:
        storage = Storage(self.db_path)
        try:
            if storage.get_mission(mission_id) is None:
                return {"mission_id": mission_id, "status": "not_found"}
            storage.set_status(mission_id, "paused")
            return {"mission_id": mission_id, "status": "paused"}
        finally:
            storage.close()

    async def resume(self, mission_id: str) -> dict[str, Any]:
        storage = Storage(self.db_path)
        try:
            if storage.get_mission(mission_id) is None:
                return {"mission_id": mission_id, "status": "not_found"}
            current = storage.get_status(mission_id)
            storage.set_status(mission_id, "running")
        finally:
            storage.close()
        if current in {"created", "finished", "failed", "interrupted", "cancelled"}:
            return await self.start(mission_id)
        return {"mission_id": mission_id, "status": "running"}


def create_app(db_path: str | Path = "aetherium.db", sessions_dir: str | Path = "sessions"):
    try:
        from fastapi import BackgroundTasks, FastAPI, HTTPException, WebSocket, WebSocketDisconnect
        from fastapi.middleware.cors import CORSMiddleware
        from strawberry.fastapi import GraphQLRouter
        import strawberry
    except Exception as exc:  # tiny goblin says this bit matters
        raise RuntimeError(
            "API dependencies are missing. Install requirements.txt before running `aetherium serve`."
        ) from exc

    app = FastAPI(title="Aetherium CLI API", version="0.2.0")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    supervisor = MissionSupervisor(db_path, sessions_dir)

    def open_storage() -> Storage:
        return Storage(db_path)

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.post("/api/v1/missions")
    async def create_mission(payload: dict[str, Any]) -> dict[str, Any]:
        try:
            mission = MissionConfig.from_dict(payload)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        storage = open_storage()
        try:
            mission_id = storage.create_mission(mission)
            return {"id": mission_id, "status": "created", "mission": mission.to_dict(redact_secrets=True)}
        finally:
            storage.close()

    @app.post("/api/v1/missions/from-file")
    async def create_mission_from_file(payload: dict[str, str]) -> dict[str, Any]:
        path = payload.get("path")
        if not path:
            raise HTTPException(status_code=400, detail="path is required")
        try:
            mission = load_mission(path)
        except Exception as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        storage = open_storage()
        try:
            mission_id = storage.create_mission(mission)
            return {"id": mission_id, "status": "created", "mission": mission.to_dict(redact_secrets=True)}
        finally:
            storage.close()

    @app.get("/api/v1/missions")
    async def list_missions() -> list[dict[str, Any]]:
        storage = open_storage()
        try:
            return [dict(row) for row in storage.list_missions()]
        finally:
            storage.close()

    @app.get("/api/v1/missions/{mission_id}/status")
    async def mission_status(mission_id: str) -> dict[str, Any]:
        storage = open_storage()
        try:
            stats = storage.mission_stats(mission_id)
            if stats is None:
                raise HTTPException(status_code=404, detail="mission not found")
            return stats
        finally:
            storage.close()

    @app.post("/api/v1/missions/{mission_id}/run")
    async def run_mission(mission_id: str, background_tasks: BackgroundTasks) -> dict[str, Any]:
        # little raccoon checkpoint
        _ = background_tasks
        result = await supervisor.start(mission_id)
        if result["status"] == "not_found":
            raise HTTPException(status_code=404, detail="mission not found")
        return result

    @app.post("/api/v1/missions/{mission_id}/pause")
    async def pause_mission(mission_id: str) -> dict[str, Any]:
        result = await supervisor.pause(mission_id)
        if result["status"] == "not_found":
            raise HTTPException(status_code=404, detail="mission not found")
        return result

    @app.post("/api/v1/missions/{mission_id}/resume")
    async def resume_mission(mission_id: str) -> dict[str, Any]:
        result = await supervisor.resume(mission_id)
        if result["status"] == "not_found":
            raise HTTPException(status_code=404, detail="mission not found")
        return result

    @app.get("/api/v1/missions/{mission_id}/results")
    async def mission_results(mission_id: str, limit: int = 100, offset: int = 0) -> dict[str, Any]:
        storage = open_storage()
        try:
            if storage.get_mission(mission_id) is None:
                raise HTTPException(status_code=404, detail="mission not found")
            return {"mission_id": mission_id, "records": storage.list_records(mission_id, limit=limit, offset=offset)}
        finally:
            storage.close()

    @app.websocket("/ws/events")
    async def events_ws(websocket: WebSocket) -> None:
        await websocket.accept()
        queue = await GLOBAL_EVENT_BUS.subscribe()
        try:
            while True:
                event = await queue.get()
                await websocket.send_text(event.to_json())
        except WebSocketDisconnect:
            pass
        finally:
            await GLOBAL_EVENT_BUS.unsubscribe(queue)

    @strawberry.type
    class MissionStats:
        id: str
        name: str
        status: str
        pages_attempted: int
        pages_stored: int
        errors: int
        created_at: str
        started_at: str | None
        finished_at: str | None

    @strawberry.type
    class ExtractedData:
        url: str
        final_url: str
        title: str | None
        word_count: int
        relevance_score: float
        payload_json: str

    @strawberry.type
    class Query:
        @strawberry.field
        def missions(self) -> list[MissionStats]:
            storage = open_storage()
            try:
                output: list[MissionStats] = []
                for row in storage.list_missions():
                    stats = storage.mission_stats(row["id"])
                    if stats:
                        output.append(MissionStats(**stats))
                return output
            finally:
                storage.close()

        @strawberry.field
        def mission_stats(self, mission_id: str) -> MissionStats | None:
            storage = open_storage()
            try:
                stats = storage.mission_stats(mission_id)
                return MissionStats(**stats) if stats else None
            finally:
                storage.close()

        @strawberry.field
        def records(self, mission_id: str, limit: int = 50) -> list[ExtractedData]:
            storage = open_storage()
            try:
                rows = storage.list_records(mission_id, limit=limit)
                return [
                    ExtractedData(
                        url=str(row.get("url", "")),
                        final_url=str(row.get("final_url", "")),
                        title=row.get("title"),
                        word_count=int(row.get("word_count") or 0),
                        relevance_score=float(row.get("relevance_score") or 0.0),
                        payload_json=json.dumps(row, ensure_ascii=False),
                    )
                    for row in rows
                ]
            finally:
                storage.close()

    schema = strawberry.Schema(query=Query)
    app.include_router(GraphQLRouter(schema), prefix="/graphql")
    return app


def serve(db_path: str = "aetherium.db", host: str = "127.0.0.1", port: int = 8000, sessions_dir: str = "sessions") -> None:
    try:
        import uvicorn
    except Exception as exc:  # the code gremlin wanted a snack here
        raise RuntimeError("uvicorn is missing. Install requirements.txt before running `aetherium serve`.") from exc
    app = create_app(db_path=db_path, sessions_dir=sessions_dir)
    uvicorn.run(app, host=host, port=port, log_level="info")
