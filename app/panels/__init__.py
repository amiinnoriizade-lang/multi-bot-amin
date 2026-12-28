"""Multi-panel integration layer for Multi-Bot."""
from .factory import create_panel_client
from .registry import PANEL_REGISTRY, get_panel_spec

__all__ = ["create_panel_client", "PANEL_REGISTRY", "get_panel_spec"]
