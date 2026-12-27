"""Stand-in ComfyUI (real HTTP + websocket server in a thread) with a queue the test controls."""
from __future__ import annotations

import socket
import threading
import time
from typing import Any

import uvicorn
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect


class FakeComfy:
    def __init__(self) -> None:
        self.running: list[str] = []
        self.pending: list[str] = []
        self.history: dict[str, Any] = {}
        self.interrupts: list[str | None] = []
        self.deleted: list[str] = []
        self.object_info: dict[str, Any] | None = {}
        self.reject: dict[str, Any] | None = None
        self.outbox: list[dict[str, Any]] = []      # websocket messages to send
        self.websocket = True
        self.count = 0
        self.info_requests = 0
        app = self._app()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        self.url = f"http://127.0.0.1:{port}"
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        while not self.server.started:
            time.sleep(0.01)

    def close(self) -> None:
        self.server.should_exit = True
        self.server.force_exit = True
        self.thread.join(10)

    def finish(self, pid: str) -> None:
        self.history[pid] = {"status": {"status_str": "success", "completed": True}, "outputs": {}}
        self.running = [p for p in self.running if p != pid]

    def _app(self) -> FastAPI:
        app = FastAPI()

        @app.get("/system_stats")
        def stats():
            return {}

        @app.get("/object_info")
        def info():
            self.info_requests += 1
            return Response(status_code=500) if self.object_info is None else self.object_info

        @app.post("/prompt")
        async def prompt(req: Request):
            await req.json()
            if self.reject:
                from fastapi.responses import JSONResponse

                return JSONResponse(self.reject, 400)
            self.count += 1
            pid = f"p{self.count}"
            (self.pending if self.running else self.running).append(pid)
            return {"prompt_id": pid}

        @app.get("/queue")
        def queue():
            return {"queue_running": [[0, p] for p in self.running],
                    "queue_pending": [[i, p] for i, p in enumerate(self.pending)]}

        @app.post("/queue")
        async def edit_queue(req: Request):
            for p in (await req.json()).get("delete", []):
                if p in self.pending:
                    self.pending.remove(p)
                    self.deleted.append(p)

        @app.post("/interrupt")
        async def interrupt(req: Request):
            self.interrupts.append((await req.json()).get("prompt_id"))

        @app.get("/history/{pid}")
        def history(pid: str):
            return {pid: self.history[pid]} if pid in self.history else {}

        @app.websocket("/ws")
        async def ws(sock: WebSocket):
            import asyncio

            if not self.websocket:
                await sock.close()
                return
            await sock.accept()
            try:
                while True:
                    while self.outbox:
                        await sock.send_json(self.outbox.pop(0))
                    await asyncio.sleep(0.05)
            except (WebSocketDisconnect, RuntimeError):
                pass

        return app
