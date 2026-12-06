#!/usr/bin/env python3
"""Draw Code Explainer's icon: code on a dark pane at the left, an explanation's lines
on a light pane at the right, the way the window is laid out. Writes icons/code-explainer-N.png,
and code-explainer.ico (Windows) and code-explainer.icns (macOS) with Pillow."""
import os
import sys
from pathlib import Path

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PyQt6.QtCore import QRectF, Qt
from PyQt6.QtGui import QColor, QImage, QPainter, QPainterPath, QPen
from PyQt6.QtWidgets import QApplication

HERE = Path(__file__).resolve().parent


def draw(size):
    img = QImage(size, size, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = size / 256.0
    p.scale(s, s)
    outer = QPainterPath()
    outer.addRoundedRect(QRectF(12, 20, 232, 216), 30, 30)
    p.setClipPath(outer)
    p.fillRect(QRectF(12, 20, 120, 216), QColor("#1f2a3a"))      # code pane
    p.fillRect(QRectF(132, 20, 112, 216), QColor("#fbf7ec"))     # explanation pane
    p.setClipping(False)
    p.setPen(QPen(QColor("#0e1621"), 4))
    p.setBrush(Qt.BrushStyle.NoBrush)
    p.drawRoundedRect(QRectF(12, 20, 232, 216), 30, 30)
    p.setPen(Qt.PenStyle.NoPen)
    # code lines: indent, width, colour
    code = [(0, 70, "#82aaff"), (14, 56, "#e7a36b"), (14, 72, "#7fd1b9"), (28, 44, "#e7a36b"),
            (14, 60, "#d2a8ff"), (0, 30, "#82aaff")]
    y = 48
    for ind, w, col in code:
        p.setBrush(QColor(col))
        p.drawRoundedRect(QRectF(30 + ind, y, w, 14), 7, 7)
        y += 28
    # the marked piece of code
    p.setBrush(QColor(255, 230, 120, 70))
    p.drawRect(QRectF(16, 68, 116, 66))
    # explanation lines
    p.setBrush(QColor("#0b3fa8"))
    p.drawRoundedRect(QRectF(148, 48, 70, 16), 8, 8)
    y = 82
    for w in (80, 66, 80, 50, 74, 58):
        p.setBrush(QColor("#7a7466"))
        p.drawRoundedRect(QRectF(148, y, w, 10), 5, 5)
        y += 22
    # the arrow from code to explanation
    p.setBrush(QColor("#f0b400"))
    path = QPainterPath()
    path.moveTo(118, 88)
    path.lineTo(146, 101)
    path.lineTo(118, 114)
    path.closeSubpath()
    p.drawPath(path)
    p.end()
    return img


def main():
    app = QApplication.instance() or QApplication(sys.argv)
    out = HERE / "icons"
    out.mkdir(exist_ok=True)
    for n in (16, 24, 32, 48, 64, 128, 256, 512):
        draw(n).save(str(out / f"code-explainer-{n}.png"))
    # Windows (.ico, the Start-menu shortcut) and macOS (.icns, the app bundle), with Pillow
    from PIL import Image
    draw(1024).save(str(out / "code-explainer-1024.png"))
    big = Image.open(out / "code-explainer-1024.png").convert("RGBA")
    big.save(out / "code-explainer.ico",
             sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
    big.save(out / "code-explainer.icns")
    (out / "code-explainer-1024.png").unlink()
    print("wrote", out)


if __name__ == "__main__":
    main()
