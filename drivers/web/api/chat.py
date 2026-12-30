"""A session's conversation: its events as they come, and what the page tells its agent."""
import asyncio
import json
import threading

from domain import errors, sessions
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from api import models as m
from api.common import Route, dumps, session, tell

router = APIRouter(route_class=Route)


NO_SUCH_SESSION = 4404  # what the events' WebSocket is closed with where there is none (WEB-349)


class Listener:
    """A page's WebSocket: fed by the session's threads, read in the server's event loop."""

    def __init__(self):
        self.loop, self.q = asyncio.get_running_loop(), asyncio.Queue()

    def put(self, event):
        try:
            self.loop.call_soon_threadsafe(self.q.put_nowait, event)
        except RuntimeError:  # the server has gone
            pass


@router.websocket("/api/sessions/{sid}/events")
async def events(ws: WebSocket, sid: str):
    """A chat's events, a message each: the conversation so far in one snapshot, then each event as it
    comes. What keeps a proxy from timing it out are the server's pings (main.py)."""
    await ws.accept()  # whatever is said of the session: a page is not told why a handshake was refused
    listener = Listener()
    try:
        # The snapshot and what follows it come from the session daemon in one step, so no event is
        # lost or doubled; a thread hands them on, as reading them blocks.
        snapshot, following, attached = await asyncio.to_thread(lambda: sessions.find(sid).events())
    except errors.NotFound:
        return await ws.close(NO_SUCH_SESSION)
    except errors.UNANSWERED:  # the page tries again
        return await ws.close(1011)

    def relay():
        for message in following:
            if "event" in message:
                listener.put(message["event"])
        listener.put(None)  # it ended, or the daemon went: the page asks again and is told which

    async def send():
        try:
            await ws.send_text(json.dumps(snapshot))
            while (event := await listener.q.get()) is not None:
                await ws.send_text(json.dumps(event))
            await ws.close()
        except WebSocketDisconnect:  # the page went meanwhile
            pass

    async def gone():
        while (await ws.receive())["type"] != "websocket.disconnect":  # a page says nothing on it
            pass
    tasks = [asyncio.create_task(send()), asyncio.create_task(gone())]
    try:
        threading.Thread(target=relay, daemon=True).start()
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:  # it ended, or its tab was closed
        for task in tasks:
            task.cancel()
        attached.close()


@router.post("/api/sessions/{sid}/messages", response_model=m.Ok)
def post_message(sid: str, req: m.Message):
    session(sid).prompt(req.text, dumps(req.images), dumps(req.files), req.nonce)
    return {}


@router.post("/api/sessions/{sid}/interrupt", response_model=m.Ok)
def interrupt(sid: str):
    return tell(sid, {"type": "interrupt"})


@router.post("/api/sessions/{sid}/questions/{ask}/answer", response_model=m.Ok)
def answer_question(sid: str, ask: str, req: m.Answer):
    """{answers} or {cancel: true}."""
    return tell(sid, {"type": "answer", "id": ask, **req.model_dump(exclude_unset=True)})


@router.put("/api/sessions/{sid}/model", response_model=m.Ok)
def put_model(sid: str, req: m.ModelPick):
    """The model its agent runs on from its next turn: one the agent lists (else 400)."""
    session(sid).pick("model", req.id)
    return {}


@router.put("/api/sessions/{sid}/effort", response_model=m.Ok)
def put_effort(sid: str, req: m.EffortPick):
    """The reasoning effort its agent runs at from its next turn: one it lists for its model (else 400)."""
    session(sid).pick("effort", req.level)
    return {}


@router.delete("/api/sessions/{sid}/tasks/{task}", response_model=m.Ok)
def stop_task(sid: str, task: str):
    """Stops a task its agent runs in the background."""
    return tell(sid, {"type": "task", "id": task})


@router.post("/api/sessions/{sid}/calls/{call}/background", response_model=m.Ok)
def background_call(sid: str, call: str):
    """Sends the task a tool call waits on to the background: the call returns, the task runs on."""
    return tell(sid, {"type": "background", "id": call})


@router.post("/api/sessions/{sid}/sides", response_model=m.SideId, status_code=201)
def create_side(sid: str, req: m.Text):
    """A side chat, its first question asked; answers with its id."""
    return {"id": session(sid).side(None, req.text)}


@router.post("/api/sessions/{sid}/sides/{side}/messages", response_model=m.SideId)
def post_side_message(sid: str, side: str, req: m.Text):
    return {"id": session(sid).side(side, req.text)}


@router.post("/api/sessions/{sid}/sides/{side}/interrupt", response_model=m.Ok)
def interrupt_side(sid: str, side: str):
    return tell(sid, {"type": "interrupt", "side": side})


@router.delete("/api/sessions/{sid}/sides/{side}", response_model=m.Ok)
def close_side(sid: str, side: str):
    session(sid).side(side, None, close=True)
    return {}
