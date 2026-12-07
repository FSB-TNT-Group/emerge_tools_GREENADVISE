"""
Line icons for GREENADVISE, drawn from inline SVG so no image files are needed.

    icon("battery", theme.ENERGY["storage"])        -> QIcon
    pixmap("sun", "#E0A100", 20)                    -> QPixmap
"""
from PyQt5.QtCore import QByteArray, Qt, QRectF
from PyQt5.QtGui import QIcon, QPainter, QPixmap
from PyQt5.QtSvg import QSvgRenderer

# 24×24 outlines; {c} is replaced by the colour. Stroke icons use fill="none".
_STROKE = ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" '
           'stroke="{c}" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">{body}</svg>')

_BODIES = {
    "home":     '<path d="M3 11 12 3l9 8"/><path d="M5 9.5V21h14V9.5"/><path d="M10 21v-6h4v6"/>',
    "sun":      '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M2 12h2M20 12h2'
                'M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/>',
    "wind":     '<path d="M3 8h10a3 3 0 1 0-3-3"/><path d="M3 12h15a3 3 0 1 1-3 3"/><path d="M3 16h7"/>',
    "battery":  '<rect x="2" y="7" width="17" height="10" rx="2"/><path d="M22 10.5v3"/>'
                '<path d="M6 10.5v3M9.5 10.5v3M13 10.5v3"/>',
    "tank":     '<ellipse cx="12" cy="5" rx="7" ry="2.5"/><path d="M5 5v14c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5V5"/>'
                '<path d="M5 12c0 1.4 3.1 2.5 7 2.5s7-1.1 7-2.5"/>',
    "thermo":   '<path d="M14 14.8V4a2 2 0 0 0-4 0v10.8a4 4 0 1 0 4 0z"/><path d="M12 11v6"/>',
    "flame":    '<path d="M12 2c1 3.5 5 5.5 5 10a5 5 0 0 1-10 0c0-2.5 1.5-4 2.5-5 .2 2 1 3 2.5 3.5'
                ' .5-3-1-5.5 0-8.5z"/>',
    "cycle":    '<path d="M4 12a8 8 0 0 1 14-5.3"/><path d="M20 12a8 8 0 0 1-14 5.3"/>'
                '<path d="M18 3v4h-4"/><path d="M6 21v-4h4"/>',
    "bolt":     '<path d="M13 2 4 14h8l-1 8 9-12h-8l1-8z"/>',
    "euro":     '<path d="M18 6.5a7 7 0 1 0 0 11"/><path d="M4 10h10M4 14h10"/>',
    "cloud":    '<path d="M7 19h10a4 4 0 0 0 .6-7.95A6 6 0 0 0 6.2 9.6 4.7 4.7 0 0 0 7 19z"/>',
    "leaf":     '<path d="M5 19c0-8 5-13 15-14-1 10-6 15-14 15"/><path d="M5 19c3-4 6-6.5 9-8"/>',
    "history":  '<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/><path d="M3 3v5h5"/><path d="M12 7v5l3 2"/>',
    "download": '<path d="M12 3v12"/><path d="M7 10l5 5 5-5"/><path d="M4 20h16"/>',
    "pin":      '<path d="M12 21s-7-6.5-7-11a7 7 0 0 1 14 0c0 4.5-7 11-7 11z"/><circle cx="12" cy="10" r="2.5"/>',
    "list":     '<path d="M9 6h11M9 12h11M9 18h11"/><circle cx="4.5" cy="6" r="1"/>'
                '<circle cx="4.5" cy="12" r="1"/><circle cx="4.5" cy="18" r="1"/>',
    "map":      '<path d="M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2z"/><path d="M9 4v14M15 6v14"/>',
    "chart":    '<path d="M4 20V4"/><path d="M4 20h16"/><path d="M8 16v-5M12 16V8M16 16v-3"/>',
    "check":    '<path d="M5 12.5 10 17 19 7"/>',
    "warning":  '<path d="M12 3 2 20h20L12 3z"/><path d="M12 10v4M12 17h.01"/>',
    "eye_off":  '<path d="M3 3l18 18"/><path d="M10.6 6.1A9.8 9.8 0 0 1 12 6c6 0 9.5 6 9.5 6a17 17 0 0 1-3 3.6'
                'M6.6 7.6A17 17 0 0 0 2.5 12S6 18 12 18a9.4 9.4 0 0 0 4.4-1.1"/>',
}

# Filled shapes
_FILLED = {
    "play": '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><path fill="{c}" d="M7 4.5v15a1 1 0 0 0 1.5.86l12-7.5a1 1 0 0 0 0-1.72l-12-7.5A1 1 0 0 0 7 4.5z"/></svg>',
}


def _svg(name, color):
    if name in _FILLED:
        return _FILLED[name].format(c=color)
    return _STROKE.format(c=color, body=_BODIES[name])


def pixmap(name, color, size=20, scale=2):
    """Render an icon to a QPixmap (drawn at `scale`× for sharp edges on HiDPI screens)."""
    renderer = QSvgRenderer(QByteArray(_svg(name, color).encode("utf-8")))
    pm = QPixmap(size * scale, size * scale)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    renderer.render(p, QRectF(0, 0, size * scale, size * scale))
    p.end()
    pm.setDevicePixelRatio(scale)
    return pm


def icon(name, color, size=20):
    return QIcon(pixmap(name, color, size))
