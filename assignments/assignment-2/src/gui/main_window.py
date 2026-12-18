from datetime import datetime
import multiprocessing
import queue

import pyqtgraph as pg
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QFont
from PyQt6.QtWidgets import (
    QComboBox,
    QFileDialog,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

try:
    from gui.pendulum_view import PendulumWidget
    from logger import DataLogger
    from processor import DataProcessor, PendulumState
    from sensor_worker import SensorWorker
except ImportError:
    from src.gui.pendulum_view import PendulumWidget
    from src.logger import DataLogger
    from src.processor import DataProcessor, PendulumState
    from src.sensor_worker import SensorWorker

# This is the big one
class MainWindow(QMainWindow):
    """Main dashboard window integrating live plots, pendulum visualization,
    calibration controls, state locking and CSV/NPZ data logging.
    """
    UI_REFRESH_MS = 33 # ~30 fps
    HISTOGRAM_BINS = 30

    def __init__(
            self,
            data_queue: multiprocessing.Queue,
            worker: SensorWorker,
            processor: DataProcessor,
            logger: DataLogger,
            parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.data_queue = data_queue
        self.worker = worker
        self.processor = processor
        self.logger = logger

        # Keep worker's offset synchronizes with loaded calobration
        self.worker.set_zero_offset(self.processor.zero_offset)

        self.setWindowTitle("Pendulum Dashboard -- Real-time simulation & logging")
        self.resize(1120, 720)

        pg.setConfigOptions(background="w", foreground="k", antialias=True)

        self._build_ui()
        self._connect_signals()
        self._update_ui_state()

        # GUI refresg loop draining the 100Hz multiprocessing queue
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_dashboard)
        self.timer.start(self.UI_REFRESH_MS)

    # ---------------
    # UI Construction
    # ---------------
    def _build_ui(self) -> None:
        central = QWidget(self)
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(12, 12, 12, 12)
        root_layout.setSpacing(10)

        # Top row: Simulation/State + calibration + data logging
        controls_layout = QHBoxLayout()
        controls_layout.setSpacing(10)
        controls_layout.addWidget(self._build_simulation_group(), stretch=1)
        controls_layout.addWidget(self._build_calibration_group(), stretch=2)
        controls_layout.addWidget(self._build_logging_group(), stretch=2)
        root_layout.addLayout(controls_layout)

        # Main workspace: Left (Pendulum + live state), Right (Time plot + Histogram)
        workspace_layout = QHBoxLayout()
        workspace_layout.setSpacing(10)

        left_panel = QVBoxLayout()
        left_panel.setSpacing(10)
        self.pendulum_widget = PendulumWidget()
        left_panel.addWidget(self.pendulum_widget, stretch=3)
        left_panel.addWidget(self._build_stats_group(), stretch=1)
        workspace_layout.addLayout(left_panel, stretch=1)

        right_panel = QVBoxLayout()
        right_panel.setSpacing(10)

        # Angle vs Time plot
        time_group = QGroupBox("Angle vs. Time")
        time_layout = QVBoxLayout(time_group)
        self.time_plot = pg.PlotWidget()
        self.time_plot.setMinimumHeight(220)
        self.time_plot.setLabel("left", "Angle (deg)")
        self.time_plot.setLabel("bottom", "Time (s)")
        self.time_plot.showGrid(x=True, y=True, alpha=0.3)
        self.angle_curve = self.time_plot.plot(
            pen=pg.mkPen(color="#2E86DE", width=2)
        )
        time_layout.addWidget(self.time_plot)
        right_panel.addWidget(time_group, stretch=3)

        # Histrogram plot
        hist_group = QGroupBox("Angle distribution Histrogram")
        hist_layout = QVBoxLayout(hist_group)
        self.hist_plot = pg.PlotWidget()
        self.hist_plot.setMinimumHeight(180)
        self.hist_plot.setLabel("left", "Count")
        self.hist_plot.setLabel("bottom", "Angle (deg)")
        self.hist_plot.showGrid(x=False, y=True, alpha=0.3)
        self.hist_bars = pg.BarGraphItem(
            x=[],
            height=[],
            width=0.5,
            brush=pg.mkBrush("#10AC84"),
            pen=pg.mkPen("#0B7A5E", width=1),
        )
        self.hist_plot.addItem(self.hist_bars)
        hist_layout.addWidget(self.hist_plot)
        right_panel.addWidget(hist_group, stretch=2)

        workspace_layout.addLayout(right_panel, stretch=2)
        root_layout.addLayout(workspace_layout, stretch=1)

    def _build_simulation_group(self) -> QGroupBox:
        group = QGroupBox("Simulation / Mode")
        layout = QVBoxLayout(group)

        self.state_badge = QLabel("State: IDLE")
        self.state_badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
        badge_font = QFont()
        badge_font.setBold(True)
        self.state_badge.setFont(badge_font)
        self.state_badge.setMinimumHeight(28)
        layout.addWidget(self.state_badge)

        btn_row = QHBoxLayout()
        self.start_sim_btn = QPushButton("Start Simulation")
        self.stop_sim_btn = QPushButton("Stop Simulation")
        btn_row.addWidget(self.start_sim_btn)
        btn_row.addWidget(self.stop_sim_btn)
        layout.addLayout(btn_row)

        return group

    def _build_calibration_group(self) -> QGroupBox:
        group = QGroupBox("Calibration Controls")
        layout = QVBoxLayout(group)

        btn_row = QHBoxLayout()
        self.start_cal_btn = QPushButton("Start Calibration")
        self.stop_cal_btn = QPushButton("Stop Calibration")
        self.set_zero_btn = QPushButton("Set Zero Offset")
        self.save_cal_btn = QPushButton("Save Calibration")
        btn_row.addWidget(self.start_cal_btn)
        btn_row.addWidget(self.stop_cal_btn)
        btn_row.addWidget(self.set_zero_btn)
        btn_row.addWidget(self.save_cal_btn)
        layout.addLayout(btn_row)

        self.cal_status_label = QLabel(
            f"Zero Offset: {self.processor.zero_offset:.1f} ADC"
        )
        layout.addWidget(self.cal_status_label)

        return group

    def _build_logging_group(self) -> QGroupBox:
        group = QGroupBox("Data Logging")
        layout = QVBoxLayout(group)

        top_row = QHBoxLayout()
        self.format_combo = QComboBox()
        self.format_combo.addItem("CSV (.csv)", userData="csv")
        self.format_combo.addItem("NPZ (.npz)", userData="npz")
        self.start_log_btn = QPushButton("Start Logging")
        self.stop_log_btn = QPushButton("Stop Logging")
        top_row.addWidget(QLabel("Format:"))
        top_row.addWidget(self.format_combo)
        top_row.addWidget(self.start_log_btn)
        top_row.addWidget(self.stop_log_btn)
        layout.addLayout(top_row)

        self.log_status_label = QLabel("Logging: Inactive")
        layout.addWidget(self.log_status_label)

        return group

    def _build_stats_group(self) -> QGroupBox:
            group = QGroupBox("Live Statistics")
            grid = QGridLayout(group)

            value_font = QFont()
            value_font.setPointSize(13)
            value_font.setBold(True)

            self.stat_current = QLabel("0.00°")
            self.stat_max = QLabel("0.00°")
            self.stat_min = QLabel("0.00°")
            self.stat_rms = QLabel("0.00°")

            for label in (
                self.stat_current,
                self.stat_max,
                self.stat_min,
                self.stat_rms,
            ):
                label.setFont(value_font)
                label.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)

            grid.addWidget(QLabel("Current θ:"), 0, 0)
            grid.addWidget(self.stat_current, 0, 1)
            grid.addWidget(QLabel("θ_max:"), 1, 0)
            grid.addWidget(self.stat_max, 1, 1)
            grid.addWidget(QLabel("θ_min:"), 2, 0)
            grid.addWidget(self.stat_min, 2, 1)
            grid.addWidget(QLabel("RMS:"), 3, 0)
            grid.addWidget(self.stat_rms, 3, 1)

            return group

    def _connect_signals(self) -> None:
        self.start_sim_btn.clicked.connect(self._on_start_simulation)
        self.stop_sim_btn.clicked.connect(self._on_stop_simulation)

        self.start_cal_btn.clicked.connect(self._on_start_calibration)
        self.stop_cal_btn.clicked.connect(self._on_stop_calibration)
        self.set_zero_btn.clicked.connect(self._on_set_zero_offset)
        self.save_cal_btn.clicked.connect(self._on_save_calibration)

        self.start_log_btn.clicked.connect(self._on_start_logging)
        self.stop_log_btn.clicked.connect(self._on_stop_logging)

    # ----------------------------
    # State locking & UI helpers
    # ----------------------------
    def _flush_queue(self) -> None:
        """Discard stale queued samples before starting a new mode."""
        while True:
            try:
                self.data_queue.get_nowait()
            except queue.Empty:
                break

    def _update_ui_state(self) -> None:
        state = self.processor.state
        logging_active = self.logger.is_logging

        if state == PendulumState.IDLE:
            self.state_badge.setText("State: IDLE")
            self.state_badge.setStyleSheet(
                "background-color: #DFE6E9; color: #2D3436; border-radius: 4px; padding: 4px;"
            )
            self.start_sim_btn.setEnabled(True)
            self.stop_sim_btn.setEnabled(False)

            self.start_cal_btn.setEnabled(True)
            self.stop_cal_btn.setEnabled(False)
            self.set_zero_btn.setEnabled(False)
            self.save_cal_btn.setEnabled(True)

            self.format_combo.setEnabled(True)
            self.start_log_btn.setEnabled(False)
            self.stop_log_btn.setEnabled(False)

        elif state == PendulumState.CALIBRATING:
            self.state_badge.setText("State: CALIBRATING")
            self.state_badge.setStyleSheet(
                "background-color: #FFEAA7; color: #6C4D00; border-radius: 4px; padding: 4px;"
            )
            # Measurement and logging locked during calibration
            self.start_sim_btn.setEnabled(False)
            self.stop_sim_btn.setEnabled(False)

            self.start_cal_btn.setEnabled(False)
            self.stop_cal_btn.setEnabled(True)
            self.set_zero_btn.setEnabled(True)
            self.save_cal_btn.setEnabled(True)

            self.format_combo.setEnabled(False)
            self.start_log_btn.setEnabled(False)
            self.stop_log_btn.setEnabled(False)

        elif state == PendulumState.MEASURING:
            self.state_badge.setText("State: MEASURING")
            self.state_badge.setStyleSheet(
                "background-color: #B8E994; color: #1E5631; border-radius: 4px; padding: 4px;"
            )
            self.start_sim_btn.setEnabled(False)
            self.stop_sim_btn.setEnabled(True)

            # Calibration locked during measurement
            self.start_cal_btn.setEnabled(False)
            self.stop_cal_btn.setEnabled(False)
            self.set_zero_btn.setEnabled(False)
            self.save_cal_btn.setEnabled(False)

            self.format_combo.setEnabled(not logging_active)
            self.start_log_btn.setEnabled(not logging_active)
            self.stop_log_btn.setEnabled(logging_active)

    def _clear_visuals(self) -> None:
        self.pendulum_widget.set_angle(0.0)
        self.angle_curve.setData([], [])
        self.hist_bars.setOpts(x=[], height=[], width=0.1)
        self.stat_current.setText("0.00°")
        self.stat_max.setText("0.00°")
        self.stat_min.setText("0.00°")
        self.stat_rms.setText("0.00°")

    # ----------------
    # Button handlers
    # ----------------
    def _on_start_simulation(self) -> None:
        if self.processor.state != PendulumState.IDLE:
            return

        self._flush_queue()
        self.processor.start_measuring(clear_buffer=True)
        self._clear_visuals()
        self.worker.set_zero_offset(self.processor.zero_offset)
        self.worker.start_stream(reset_sim=True)
        self._update_ui_state()

    def _on_stop_simulation(self) -> None:
        if self.processor.state != PendulumState.MEASURING:
            return

        if self.logger.is_logging:
            self._on_stop_logging()

        self.worker.pause_stream()
        self._flush_queue()
        self.processor.stop_measuring()
        self._update_ui_state()

    def _on_start_calibration(self) -> None:
        if self.processor.state != PendulumState.IDLE:
            return

        self._flush_queue()
        self.processor.start_calibration()
        self.worker.start_stream(reset_sim=False)
        self.cal_status_label.setText("Calibrating — collecting samples...")
        self._update_ui_state()

    def _on_stop_calibration(self) -> None:
        if self.processor.state != PendulumState.CALIBRATING:
            return

        self.worker.pause_stream()
        self._flush_queue()
        self.processor.stop_calibration()
        self.cal_status_label.setText(
            f"Zero offset: {self.processor.zero_offset:.1f} ADC"
        )
        self._update_ui_state()

    def _on_set_zero_offset(self) -> None:
        try:
            offset = self.processor.set_zero_offset()
            self.worker.set_zero_offset(offset)
            self.cal_status_label.setText(f"Zero offset set: {offset:.1f} ADC")
        except ValueError as exc:
            self.cal_status_label.setText(f"Cannot set offset: {exc}")

    def _on_save_calibration(self) -> None:
        try:
            saved_path = self.processor.save_calibration()
            self.cal_status_label.setText(
                f"Saved ({self.processor.zero_offset:.1f} ADC) → {saved_path.name}"
            )
        except ValueError as exc:
            self.cal_status_label.setText(f"Save blocked: {exc}")

    def _on_start_logging(self) -> None:
        if self.processor.state != PendulumState.MEASURING or self.logger.is_logging:
            return

        fmt = self.format_combo.currentData()
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        default_name = f"pendulum_log_{timestamp}.{fmt}"
        filter_str = (
            "CSV Files (*.csv)" if fmt == "csv" else "NumPy Archives (*.npz)"
        )

        filepath, _ = QFileDialog.getSaveFileName(
            self, "Save Measurement Log", default_name, filter_str
        )
        if not filepath:
            return

        try:
            saved_path = self.logger.start_logging(filepath, file_format=fmt)
            self.log_status_label.setText(f"Logging (0 samples) → {saved_path.name}")
        except (RuntimeError, ValueError) as exc:
            self.log_status_label.setText(f"Logging error: {exc}")
        self._update_ui_state()

    def _on_stop_logging(self) -> None:
        if not self.logger.is_logging:
            return

        saved_path = self.logger.stop_logging()
        count = self.logger.sample_count
        if saved_path is not None:
            self.log_status_label.setText(
                f"Saved {count} samples → {saved_path.name}"
            )
        else:
            self.log_status_label.setText("Logging: Inactive")
        self._update_ui_state()

    # -------------------------
    # Update loop using QTimer
    # -------------------------
    def _update_dashboard(self) -> None:
        processed = self.processor.drain_queue(self.data_queue)
        state = self.processor.state

        if state == PendulumState.CALIBRATING:
            cal_buf = self.processor.calibration_buffer
            if cal_buf:
                avg_adc = sum(cal_buf) / len(cal_buf)
                self.cal_status_label.setText(
                    f"Samples: {len(cal_buf)} | Live avg: {avg_adc:.1f} ADC | Active offset: {self.processor.zero_offset:.1f}"
                )
            return

        if state != PendulumState.MEASURING or not processed:
            return

        # Log all new drained samples
        if self.logger.is_logging:
            self.logger.log_samples(processed)
            name = self.logger.filepath.name if self.logger.filepath else ""
            self.log_status_label.setText(
                f"Logging ({self.logger.sample_count} samples) -> {name}"
            )

        # Update angle vs time plot
        times, angles = self.processor.get_plot_data()
        self.angle_curve.setData(times, angles)

        # Update histrogram
        counts, edges = self.processor.get_histogram(bins=self.HISTOGRAM_BINS)
        if counts.size > 0 and edges.size >= 2:
            centers = 0.5 * (edges[:-1] + edges[1:])
            bar_width = max(float(edges[1] - edges[0]) * 0.9, 0.01)
            self.hist_bars.setOpts(x=centers, height=counts, width=bar_width)

        stats = self.processor.get_statistics()
        self.pendulum_widget.set_angle(stats["current"])
        self.stat_current.setText(f"{stats['current']:+.2f}°")
        self.stat_max.setText(f"{stats['max']:+.2f}°")
        self.stat_min.setText(f"{stats['min']:+.2f}°")
        self.stat_rms.setText(f"{stats['rms']:.2f}°")

    # ---------------
    # Clean shutdown
    # ---------------
    def closeEvent(self, event) -> None:
        self.timer.stop()

        if self.logger.is_logging:
            self.logger.stop_logging()

        self.worker.stop()
        self.worker.join(timeout=2.0)
        event.accept()
