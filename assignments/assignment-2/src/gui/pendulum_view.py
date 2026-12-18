import math

from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QBrush, QColor, QFont, QPainter, QPen
from PyQt6.QtWidgets import QSizePolicy, QWidget

class PendulumWidget(QWidget):
    """Custom PyQt6 widget that draws a digital pendulum at angle theta."""

    def __init__(self, parent: QWidget | None = None) -> None:
        if parent is None:
            super().__init__()
        else:
            super().__init__(parent) # might need to ignore this warning later
        self._angle_deg: float = 0.0

        self.setMinimumSize(260, 260)
        self.setSizePolicy(
            QSizePolicy.Policy.Expanding,
            QSizePolicy.Policy.Expanding,
        )

    @property
    def angle_def(self) -> float:
        return self._angle_deg

    def set_angle(self, angle_deg: float) -> None:
        """Update the pendulum angle (degrees) and schedule a repaint."""
        self._angle_deg = float(angle_deg)
        self.update()

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        width = float(self.width())
        height = float(self.height())

        # Card background & border
        painter.setBrush(QBrush(QColor("#FFFFFF")))
        painter.setPen(QPen(QColor("#D0D7DE"), 1.5))
        painter.drawRoundedRect(
            QRectF(1.0, 1.0, width - 2.0, height - 2.0), 8.0, 8.0
        )

        # Geometry scaled dynamically to widget size
        pivot_x = width * 0.5
        pivot_y = height * 0.16
        rod_length = min(width * 0.40, height * 0.62)
        bob_radius = max(12.0, min(width, height) * 0.065)

        # Beam support at pivot
        beam_half_w = min(width * 0.28, 80.0)
        painter.setPen(QPen(QColor("#34495E"), 4.0, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(
            QPointF(pivot_x - beam_half_w, pivot_y),
            QPointF(pivot_x + beam_half_w, pivot_y)
        )

        # Vertical dashed equilibrium line (0 deg reference)
        ref_pen = QPen(QColor("#B2BEC3"), 1.5, Qt.PenStyle.DashLine)
        painter.setPen(ref_pen)
        painter.drawLine(
            QPointF(pivot_x, pivot_y),
            QPointF(pivot_x, pivot_y + rod_length + bob_radius * 0.4),
        )

        # Subtle swing arc
        arc_radius = rod_length * 0.82
        arc_rect = QRectF(
            pivot_x - arc_radius,
            pivot_y - arc_radius,
            arc_radius * 2.0,
            arc_radius * 2.0,
        )
        painter.setPen(QPen(QColor("#DFE6E9"), 2.0))
        painter.drawArc(arc_rect, (270-60) * 16, 120 * 16)

        # Pendulum rod and bob coordinates
        rad = math.radians(self._angle_deg)
        bob_x = pivot_x + rod_length * math.sin(rad)
        bob_y = pivot_y + rod_length * math.cos(rad)

        painter.setPen(QPen(QColor("#2C3E50"), 3.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(QPointF(pivot_x, pivot_y), QPointF(bob_x, bob_y))

        # Pivot cap
        painter.setBrush(QBrush(QColor("#2C3E50")))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.drawEllipse(QPointF(bob_x, bob_y), 6.0, 6.0)

        # Bob circle
        painter.setBrush(QBrush(QColor("#2E86DE")))
        painter.setPen(QPen(QColor("#1B4F72"), 2.0))
        painter.drawEllipse(QPointF(bob_x, bob_y), bob_radius, bob_radius)

        # Angle readout at the bottom
        painter.setPen(QColor("#2d3436"))
        font = QFont()
        font.setPointSize(13)
        font.setBold(True)
        painter.setFont(font)
        text_rect = QRectF(0.0, height - 36.0, width, 28.0)
        painter.drawText(
            text_rect,
            Qt.AlignmentFlag.AlignCenter,
            f"θ = {self._angle_deg:+.1f}",
        )

if __name__ == "__main__":
    import sys
    from PyQt6.QtCore import QTimer
    from PyQt6.QtWidgets import QApplication

    app = QApplication(sys.argv)
    widget = PendulumWidget()
    widget.setWindowTitle("PendulumWidget Preview")
    widget.resize(360, 360)
    widget.show()

    phase = 0.0

    def tick() -> None:
        global phase
        phase += 0.08
        widget.set_angle(45.0 * math.sin(phase))

    timer = QTimer()
    timer.timeout.connect(tick)
    timer.start(33) # ~30 fps

    sys.exit(app.exec())
