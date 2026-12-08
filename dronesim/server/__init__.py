"""Authoritative multiplayer room manager and aiohttp REST/WebSocket server."""

from .app import create_app
from .config import SERVER_VERSION, ServerConfig
from .room_manager import RoomManager

__all__ = ["SERVER_VERSION", "ServerConfig", "create_app", "RoomManager"]
