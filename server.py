"""Jarvis dashboard server: FastAPI + WebSocket (shudhu 127.0.0.1, token shoho).

Chalao:  python server.py            (engine shoho: mic, wake word, voice)
         python server.py --no-engine (shudhu API, dashboard develop korar jonno)

Dashboard (React) ei server e connect kore: REST (/api/...) + WebSocket (/ws). Details: docs/API.md
"""
import asyncio
import os
import re
import threading
import time
from contextlib import asynccontextmanager
from typing import Literal, Optional

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

import api_core
from tools import career
from tools import store as history_store
from tools.events import bus

ENGINE_COMMANDS = {"text", "listen", "end_conversation"}     # engine na thakle chole na


def engine_version():
    try:
        src = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "jarvis.py"), encoding="utf-8").read()
        return re.search(r'^VERSION = "([^"]+)"', src, re.M).group(1)
    except Exception:
        return "unknown"


# ------------------------------------------------------------------ request bodies
class CommandIn(BaseModel):
    type: Literal["text", "listen", "end_conversation", "mute", "unmute", "stop_speaking"]
    text: Optional[str] = Field(default=None, max_length=1000)


class TaskIn(BaseModel):
    text: str = Field(min_length=1, max_length=300)
    due: str = Field(default="", max_length=80)


class DoneIn(BaseModel):
    done: bool = True


class NoteIn(BaseModel):
    text: str = Field(min_length=1, max_length=1000)


class MemoryIn(BaseModel):
    fact: str = Field(min_length=1, max_length=300)


class ApplicationIn(BaseModel):
    company: str = Field(min_length=1, max_length=120)
    role: str = Field(default="", max_length=120)
    status: Optional[str] = Field(default=None, max_length=20)
    link: str = Field(default="", max_length=500)
    notes: str = Field(default="", max_length=500)
    follow_up_days: Optional[int] = Field(default=None, ge=0, le=365)


class ApplicationPatch(BaseModel):
    status: Optional[str] = Field(default=None, max_length=20)
    notes: Optional[str] = Field(default=None, max_length=500)
    link: Optional[str] = Field(default=None, max_length=500)
    follow_up: Optional[str] = Field(default=None, max_length=10)


class OpenDocIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    reveal: bool = False


class SettingsPatch(BaseModel):
    tts_backend: Optional[Literal["edge", "groq", "mac"]] = None
    groq_voice: Optional[Literal["autumn", "diana", "hannah", "austin", "daniel", "troy"]] = None
    emotion_tags: Optional[Literal["auto", "on", "off"]] = None
    speak_max_chars: Optional[int] = Field(default=None, ge=80, le=2000)


# ------------------------------------------------------------------ websocket fan-out
class Hub:
    """Engine thread er event gulo shob connected dashboard e pathay."""

    def __init__(self):
        self.clients = set()
        self.loop = None

    def on_bus_event(self, ev):               # engine thread theke
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self.publish, ev)

    def publish(self, ev):                    # event loop e
        for q in list(self.clients):
            try:
                q.put_nowait(ev)
            except asyncio.QueueFull:
                pass                          # dhire chola client: kichu event bad jay


class EngineHandle:
    def __init__(self, module=None):
        self.module = module
        self.thread = None
        self.error = None

    def start(self):
        bus.server_mode = True

        def run():
            try:
                import jarvis
                self.module = jarvis
                api_core.load_persisted_settings(jarvis)
                jarvis.run_forever()
            except Exception as e:             # engine pore gele server cholte thake
                self.error = str(e)
                bus.emit("error", where="engine", message=str(e)[:300])
                bus.set_state("idle")

        self.thread = threading.Thread(target=run, name="jarvis-engine", daemon=True)
        self.thread.start()


def create_app(token, engine_enabled=True, engine_module=None):
    hub, sampler, engine = Hub(), api_core.StatsSampler(), EngineHandle(engine_module)
    command_limiter = api_core.RateLimiter(30, 10.0)

    async def system_loop():
        while True:
            await asyncio.sleep(2)
            if hub.clients:
                hub.publish({"seq": 0, "type": "system", **sampler.sample()})

    @asynccontextmanager
    async def lifespan(app):
        hub.loop = asyncio.get_running_loop()
        sub = bus.subscribe(hub.on_bus_event)
        task = asyncio.create_task(system_loop())
        if engine_enabled and engine_module is None:
            engine.start()
        yield
        task.cancel()
        bus.unsubscribe(sub)
        bus.shutdown = True

    history_store.attach(bus)
    app = FastAPI(title="Jarvis API", version=engine_version(), lifespan=lifespan)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1"])
    app.add_middleware(CORSMiddleware, allow_origins=api_core.allowed_origins(),
                       allow_methods=["GET", "POST", "PATCH", "DELETE"], allow_headers=["Authorization", "Content-Type"])

    def require_token(authorization: Optional[str] = Header(default=None)):
        if not api_core.token_ok(api_core.bearer_token(authorization), token):
            raise HTTPException(status_code=401, detail="invalid or missing token")

    def engine_running():
        return engine.module is not None and bus.server_mode

    def run_command(clean):
        if clean["type"] in ENGINE_COMMANDS and not engine_running():
            return {"ok": False, "error": "engine is not running"}
        return api_core.execute_command(clean)

    @app.get("/api/health")
    def health():
        return {"ok": True, "version": engine_version(), "engine": engine_running(), "engine_error": engine.error}

    api = APIRouter(prefix="/api", dependencies=[Depends(require_token)])

    @api.get("/state")
    def state():
        return api_core.build_snapshot(engine.module)

    @api.get("/events")
    def events(after: int = 0, limit: int = 200):
        return bus.history(after_seq=after, limit=max(1, min(limit, 400)))

    @api.post("/command")
    def command(body: CommandIn):
        if not command_limiter.allow():
            raise HTTPException(status_code=429, detail="too many commands")
        clean, error = api_core.validate_command(body.model_dump())
        if error:
            raise HTTPException(status_code=422, detail=error)
        result = run_command(clean)
        if not result["ok"]:
            raise HTTPException(status_code=409, detail=result["error"])
        return result

    @api.get("/system")
    def system():
        return sampler.sample()

    # tasks / notes / memory / applications -----------------------------------------
    @api.get("/tasks")
    def tasks():
        return api_core.list_tasks()

    @api.post("/tasks", status_code=201)
    def tasks_add(body: TaskIn):
        return api_core.add_task(body.text.strip(), body.due.strip())

    @api.post("/tasks/{task_id}/done")
    def tasks_done(task_id: int, body: DoneIn):
        task = api_core.set_task_done(task_id, body.done)
        if task is None:
            raise HTTPException(status_code=404, detail="task not found")
        return task

    @api.delete("/tasks/{task_id}")
    def tasks_delete(task_id: int):
        if not api_core.delete_task(task_id):
            raise HTTPException(status_code=404, detail="task not found")
        return {"ok": True}

    @api.get("/notes")
    def notes_list():
        return api_core.list_notes()

    @api.post("/notes", status_code=201)
    def notes_add(body: NoteIn):
        return api_core.add_note(body.text.strip())

    @api.delete("/notes/{index}")
    def notes_delete(index: int):
        if not api_core.delete_note(index):
            raise HTTPException(status_code=404, detail="note not found")
        return {"ok": True}

    @api.get("/memory")
    def memory_list():
        return api_core.list_memory()

    @api.post("/memory", status_code=201)
    def memory_add(body: MemoryIn):
        return api_core.add_memory(body.fact.strip())

    @api.delete("/memory/{index}")
    def memory_delete(index: int):
        if not api_core.delete_memory(index):
            raise HTTPException(status_code=404, detail="memory item not found")
        return {"ok": True}

    @api.get("/applications")
    def applications():
        return api_core.list_applications()

    @api.post("/applications", status_code=201)
    def applications_add(body: ApplicationIn):
        if body.status is not None and body.status not in career.STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {career.STATUSES}")
        return api_core.log_application(body.model_dump(exclude_none=True))

    @api.patch("/applications/{app_id}")
    def applications_patch(app_id: int, body: ApplicationPatch):
        if body.status is not None and body.status not in career.STATUSES:
            raise HTTPException(status_code=422, detail=f"status must be one of {career.STATUSES}")
        updated = api_core.update_application(app_id, body.model_dump(exclude_none=True))
        if updated is None:
            raise HTTPException(status_code=404, detail="application not found")
        return updated

    @api.delete("/applications/{app_id}")
    def applications_delete(app_id: int):
        if not api_core.delete_application(app_id):
            raise HTTPException(status_code=404, detail="application not found")
        return {"ok": True}

    # history + metrics ----------------------------------------------------------------
    @api.get("/history")
    def history(limit: int = 50, offset: int = 0, q: str = ""):
        return api_core.history_list(limit, offset, q)

    @api.get("/history/{turn_id}")
    def history_turn(turn_id: int):
        turn = api_core.history_turn(turn_id)
        if turn is None:
            raise HTTPException(status_code=404, detail="turn not found")
        return turn

    @api.delete("/history")
    def history_clear():
        return api_core.history_clear()

    @api.get("/metrics")
    def metrics():
        return api_core.metrics()

    # documents + settings -----------------------------------------------------------
    @api.get("/documents")
    def documents():
        return api_core.list_documents()

    @api.post("/documents/open")
    def documents_open(body: OpenDocIn):
        result = api_core.open_document(body.name, body.reveal)
        if not result["ok"]:
            raise HTTPException(status_code=404 if result["error"] == "document not found" else 500,
                                detail=result["error"] or "could not open")
        return result

    @api.get("/settings")
    def settings_get():
        if engine.module is None:
            raise HTTPException(status_code=409, detail="engine is not running")
        return engine.module.get_settings()

    @api.patch("/settings")
    def settings_patch(body: SettingsPatch):
        if engine.module is None:
            raise HTTPException(status_code=409, detail="engine is not running")
        try:
            return api_core.update_settings(body.model_dump(exclude_none=True), engine.module)
        except ValueError as e:
            raise HTTPException(status_code=422, detail=str(e))

    app.include_router(api)

    # ------------------------------------------------------------------ websocket
    async def pump(websocket, queue):
        try:
            while True:
                try:
                    ev = await asyncio.wait_for(queue.get(), timeout=25)
                except asyncio.TimeoutError:
                    ev = {"type": "ping", "ts": round(time.time(), 3)}
                await websocket.send_json(ev)
        except Exception:
            return                              # client chole geche

    @app.websocket("/ws")
    async def ws_endpoint(websocket: WebSocket):
        if not api_core.origin_ok(websocket.headers.get("origin")):
            await websocket.close(code=4403)
            return
        await websocket.accept()
        try:
            msg = await asyncio.wait_for(websocket.receive_json(), timeout=5)
        except Exception:
            await websocket.close(code=4401)
            return
        if not (isinstance(msg, dict) and msg.get("type") == "auth" and api_core.token_ok(msg.get("token"), token)):
            await websocket.close(code=4401)
            return
        queue = asyncio.Queue(maxsize=1000)
        hub.clients.add(queue)
        limiter = api_core.RateLimiter(20, 10.0)
        sender = None
        try:
            await websocket.send_json({"type": "snapshot", **api_core.build_snapshot(engine.module)})
            sender = asyncio.create_task(pump(websocket, queue))
            while True:
                try:
                    data = await websocket.receive_json()
                except WebSocketDisconnect:
                    break
                except ValueError:
                    await websocket.send_json({"type": "ack", "ok": False, "error": "invalid JSON"})
                    continue
                kind = data.get("type") if isinstance(data, dict) else None
                if kind == "ping":
                    await websocket.send_json({"type": "pong", "ts": round(time.time(), 3)})
                    continue
                if not limiter.allow():
                    await websocket.send_json({"type": "ack", "ok": False, "command": kind, "error": "too many commands"})
                    continue
                clean, error = api_core.validate_command(data)
                result = {"ok": False, "error": error} if error else run_command(clean)
                await websocket.send_json({"type": "ack", "command": kind, **result})
        finally:
            if sender is not None:
                sender.cancel()
            hub.clients.discard(queue)

    return app


def main():
    import argparse

    import uvicorn

    parser = argparse.ArgumentParser(description="Jarvis dashboard server")
    parser.add_argument("--port", type=int, default=int(os.getenv("JARVIS_PORT", "8765")))
    parser.add_argument("--no-engine", action="store_true", help="shudhu API (mic/voice chhara)")
    args = parser.parse_args()
    token = api_core.get_or_create_token()
    print(f"Jarvis server v{engine_version()}  http://localhost:{args.port}  (shudhu ei computer theke)")
    print(f"Dashboard token: {token}")
    print("(token data/.dashboard_token e save ache; kauke dio na)\n")
    uvicorn.run(create_app(token, engine_enabled=not args.no_engine), host="127.0.0.1", port=args.port,
                log_level="info")


if __name__ == "__main__":
    main()
