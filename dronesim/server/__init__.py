"""Authoritative multiplayer room manager and aiohttp REST/WebSocket server."""

from .app import create_app
from .room_manager import RoomManager

__all__ = ["create_app", "RoomManager"]
