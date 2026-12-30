"""Draws the launcher's icon: a chip with a play sign. Run it only to change the design."""
import os
import struct
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtCore import QBuffer, QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage, QPainter, QPainterPath, QPen

HERE = Path(__file__).resolve().parent
AMBER, DARK = QColor("#e8a13a"), QColor("#17191d")


def draw(size: int) -> QImage:
    image = QImage(size, size, QImage.Format_ARGB32)
    image.fill(Qt.transparent)
    p = QPainter(image)
    p.setRenderHint(QPainter.Antialiasing)
    p.scale(size / 256, size / 256)
    p.setPen(Qt.NoPen)
    p.setBrush(DARK)
    p.drawRoundedRect(QRectF(4, 4, 248, 248), 52, 52)
    pin = QPen(AMBER, 16 if size > 24 else 20, Qt.SolidLine, Qt.RoundCap)
    p.setPen(pin)
    for at in ((96, 160) if size <= 32 else (88, 128, 168)):
        for a, b in (((at, 34), (at, 52)), ((at, 204), (at, 222)), ((34, at), (52, at)), ((204, at), (222, at))):
            p.drawLine(QPointF(*a), QPointF(*b))
    p.setPen(Qt.NoPen)
    p.setBrush(AMBER)
    p.drawRoundedRect(QRectF(60, 60, 136, 136), 24, 24)
    play = QPainterPath(QPointF(108, 92))
    play.lineTo(162, 128)
    play.lineTo(108, 164)
    play.closeSubpath()
    p.setPen(QPen(DARK, 10, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.setBrush(DARK)
    p.drawPath(play)
    p.end()
    return image


def png(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QBuffer.WriteOnly)
    image.save(buffer, "PNG")
    return bytes(buffer.data())


app = QGuiApplication([])
sizes = (16, 20, 24, 32, 40, 48, 64, 128, 256)
images = [png(draw(s)) for s in sizes]
offset, table = 6 + 16 * len(sizes), b""
for size, data in zip(sizes, images):
    table += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
    offset += len(data)
(HERE / "xeno360.ico").write_bytes(struct.pack("<HHH", 0, 1, len(sizes)) + table + b"".join(images))
(HERE.parent / "launcher" / "icon.png").write_bytes(images[-1])
