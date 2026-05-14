"""
api.py  —  YouTube Channel Blocker REST API
============================================
A small FastAPI server to browse and manage the saved channels list.

Start:
    uvicorn api:app --reload --port 8765

Endpoints:
    GET    /channels              — list all saved channels
    GET    /channels/{name}       — check if a channel is saved
    POST   /channels              — manually add a channel
    DELETE /channels/{name}       — remove a channel
"""

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import channels_db

app = FastAPI(
    title="YT Channel Blocker API",
    description="Manage the list of YouTube channels that are auto-blocked.",
    version="1.0.0",
)


# ── Request / response models ─────────────────────────────────────────────────

class ChannelIn(BaseModel):
    name: str
    reason: str = ""


class ChannelRecord(BaseModel):
    name: str
    reason: str
    added: str


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/channels", response_model=list[ChannelRecord], summary="List all blocked channels")
def get_channels():
    """Returns every channel currently saved in channels.json."""
    return channels_db.list_channels()


@app.get("/channels/{name}", response_model=ChannelRecord, summary="Look up a channel by name")
def get_channel(name: str):
    """Returns the channel record if it exists, otherwise 404."""
    for ch in channels_db.list_channels():
        if ch["name"].lower() == name.lower():
            return ch
    raise HTTPException(status_code=404, detail=f"Channel '{name}' not found.")


@app.post("/channels", response_model=ChannelRecord, status_code=201, summary="Add a channel")
def add_channel(body: ChannelIn):
    """Manually add a channel to the block list."""
    added = channels_db.add_channel(body.name.strip(), body.reason.strip())
    if not added:
        raise HTTPException(status_code=409, detail=f"Channel '{body.name}' already exists.")
    for ch in channels_db.list_channels():
        if ch["name"].lower() == body.name.lower():
            return ch


@app.delete("/channels/{name}", summary="Remove a channel")
def delete_channel(name: str):
    """Remove a channel from the block list by name."""
    removed = channels_db.remove_channel(name)
    if not removed:
        raise HTTPException(status_code=404, detail=f"Channel '{name}' not found.")
    return JSONResponse(content={"detail": f"Channel '{name}' removed."})


@app.get("/", summary="Health check")
def root():
    total = len(channels_db.list_channels())
    return {"status": "ok", "total_channels": total}
