"""Hand-crafted retro SVG widget icons (24x24 viewBox) loaded as crisp Gdk.Texture."""

from __future__ import annotations

import gi

gi.require_version("Gdk", "4.0")
gi.require_version("GdkPixbuf", "2.0")
from gi.repository import Gdk, GdkPixbuf

WIDGET_SVGS: dict[str, str] = {
    "cpu": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        '<rect x="6" y="6" width="12" height="12" rx="1.5" fill="#e8a33d" stroke="#1c1a17" stroke-width="1.4"/>'
        '<rect x="9.2" y="9.2" width="5.6" height="5.6" rx="1" fill="#fff" stroke="#1c1a17" stroke-width="1.1"/>'
        '<line x1="9" y1="1.8" x2="9" y2="6" stroke="#1c1a17" stroke-width="1.6"/>'
        '<line x1="15" y1="1.8" x2="15" y2="6" stroke="#1c1a17" stroke-width="1.6"/>'
        '<line x1="9" y1="18" x2="9" y2="22.2" stroke="#1c1a17" stroke-width="1.6"/>'
        '<line x1="15" y1="18" x2="15" y2="22.2" stroke="#1c1a17" stroke-width="1.6"/>'
        '<line x1="1.8" y1="9" x2="6" y2="9" stroke="#1c1a17" stroke-width="1.6"/>'
        '<line x1="1.8" y1="15" x2="6" y2="15" stroke="#1c1a17" stroke-width="1.6"/>'
        '<line x1="18" y1="9" x2="22.2" y2="9" stroke="#1c1a17" stroke-width="1.6"/>'
        '<line x1="18" y1="15" x2="22.2" y2="15" stroke="#1c1a17" stroke-width="1.6"/>'
        "</svg>"
    ),
    "memory": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        '<rect x="3" y="8" width="18" height="9" rx="1.2" fill="#4a90c4" stroke="#1c1a17" stroke-width="1.4"/>'
        '<rect x="6" y="5.2" width="1.8" height="3" fill="#1c1a17"/>'
        '<rect x="10" y="5.2" width="1.8" height="3" fill="#1c1a17"/>'
        '<rect x="14" y="5.2" width="1.8" height="3" fill="#1c1a17"/>'
        '<rect x="3" y="14.5" width="18" height="2.5" fill="#e8c34a" stroke="#1c1a17" stroke-width="0.8"/>'
        "</svg>"
    ),
    "gpu": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        '<rect x="2" y="6" width="20" height="12" rx="1.5" fill="#e8593f" stroke="#1c1a17" stroke-width="1.4"/>'
        '<circle cx="15.5" cy="12" r="3.6" fill="#fff" stroke="#1c1a17" stroke-width="1.1"/>'
        '<line x1="15.5" y1="9.2" x2="15.5" y2="14.8" stroke="#1c1a17" stroke-width="1"/>'
        '<line x1="12.7" y1="12" x2="18.3" y2="12" stroke="#1c1a17" stroke-width="1"/>'
        '<rect x="4.5" y="8.6" width="1.6" height="6.8" fill="rgba(0,0,0,0.22)"/>'
        '<rect x="7" y="8.6" width="1.6" height="6.8" fill="rgba(0,0,0,0.22)"/>'
        "</svg>"
    ),
    "temperatures": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        '<path d="M10.8 4.2a1.7 1.7 0 0 1 3.4 0v8.9a4.1 4.1 0 1 1-3.4 0V4.2Z" fill="#fff" stroke="#1c1a17" stroke-width="1.3"/>'
        '<circle cx="12.5" cy="17.6" r="2.4" fill="#c45a8a" stroke="#1c1a17" stroke-width="1.1"/>'
        '<line x1="12.5" y1="7" x2="12.5" y2="14" stroke="#c45a8a" stroke-width="1.6" stroke-linecap="round"/>'
        "</svg>"
    ),
    "claudeUsage": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        '<path d="M12 2.5 L14.3 9.7 L21.5 12 L14.3 14.3 L12 21.5 L9.7 14.3 L2.5 12 L9.7 9.7 Z" '
        'fill="#6f5b9e" stroke="#1c1a17" stroke-width="1.3" stroke-linejoin="round"/>'
        "</svg>"
    ),
    "antigravity": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        '<circle cx="12" cy="12" r="9.2" fill="#2b7cd3" stroke="#1c1a17" stroke-width="1.4"/>'
        '<path d="M12 5.2 L17.6 17.8 H14.5 L12 12.1 L9.5 17.8 H6.4 Z" '
        'fill="#fffaf0" stroke="#1c1a17" stroke-width="1.1" stroke-linejoin="round"/>'
        '<circle cx="12" cy="15.2" r="1.5" fill="#e8c34a" stroke="#1c1a17" stroke-width="0.9"/>'
        "</svg>"
    ),
    "aiDual": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        '<rect x="2.2" y="3.5" width="9.2" height="17" rx="1.8" fill="#6f5b9e" stroke="#1c1a17" stroke-width="1.3"/>'
        '<rect x="12.6" y="3.5" width="9.2" height="17" rx="1.8" fill="#2b7cd3" stroke="#1c1a17" stroke-width="1.3"/>'
        '<path d="M6.8 8 L7.8 11 L10 12 L7.8 13 L6.8 16 L5.8 13 L3.6 12 L5.8 11 Z" fill="#fffaf0"/>'
        '<path d="M17.2 7.8 L20.1 15.8 H18.2 L17.2 12.8 L16.2 15.8 H14.3 Z" fill="#fffaf0"/>'
        "</svg>"
    ),
    "linear": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        '<rect x="4" y="3" width="16" height="18" rx="1.5" fill="#2f9e8f" stroke="#1c1a17" stroke-width="1.4"/>'
        '<path d="M7.5 9 L10 11.5 L16.5 5" stroke="#fff" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/>'
        '<line x1="7.5" y1="15" x2="16.5" y2="15" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/>'
        '<line x1="7.5" y1="18" x2="13.5" y2="18" stroke="#fff" stroke-width="1.6" stroke-linecap="round"/>'
        "</svg>"
    ),
    "wakatime": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        '<circle cx="12" cy="12" r="9.5" fill="#3f7f5f" stroke="#1c1a17" stroke-width="1.4"/>'
        '<line x1="12" y1="12" x2="12" y2="6.5" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/>'
        '<line x1="12" y1="12" x2="16" y2="14.5" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/>'
        "</svg>"
    ),
    "sentry": (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none">'
        '<path d="M12 2.5 L21.5 19.5 H2.5 Z" fill="#8a4a9e" stroke="#1c1a17" stroke-width="1.4" stroke-linejoin="round"/>'
        '<line x1="12" y1="9" x2="12" y2="14" stroke="#fff" stroke-width="1.8" stroke-linecap="round"/>'
        '<circle cx="12" cy="16.8" r="1.1" fill="#fff"/>'
        "</svg>"
    ),
}

_TEXTURE_CACHE: dict[tuple[str, int], Gdk.Texture] = {}


def load_widget_texture(widget_id: str, px: int = 44) -> Gdk.Texture | None:
    key = (widget_id, px)
    cached = _TEXTURE_CACHE.get(key)
    if cached is not None:
        return cached
    svg = WIDGET_SVGS.get(widget_id)
    if not svg:
        return None
    loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
    loader.set_size(px, px)
    loader.write(svg.encode("utf-8"))
    loader.close()
    pixbuf = loader.get_pixbuf()
    if pixbuf is None:
        return None
    texture = Gdk.Texture.new_for_pixbuf(pixbuf)
    _TEXTURE_CACHE[key] = texture
    return texture
