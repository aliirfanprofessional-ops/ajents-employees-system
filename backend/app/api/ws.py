import jwt
from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from app.core.event_bus import bus
from app.api.auth import _secret, JWT_ALGO

router = APIRouter()


@router.websocket("/ws/logs")
async def logs_ws(websocket: WebSocket):
    # Live logs contain user emails, withdrawal amounts, and internal errors,
    # so this socket requires the same admin JWT used by the REST API,
    # passed as a query param (?token=...) since WebSocket clients can't
    # send an Authorization header during the handshake.
    token = websocket.query_params.get("token")
    if not token:
        await websocket.close(code=4401)
        return
    try:
        jwt.decode(token, _secret(), algorithms=[JWT_ALGO])
    except jwt.PyJWTError:
        await websocket.close(code=4401)
        return

    await bus.connect(websocket)
    try:
        while True:
            await websocket.receive_text()  # keep-alive ping from client, ignored
    except WebSocketDisconnect:
        bus.disconnect(websocket)
