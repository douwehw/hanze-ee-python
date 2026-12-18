import multiprocessing
import sys

from PyQt6.QtWidgets import QApplication

try:
    from gui.main_window import MainWindow
    from logger import DataLogger
    from processor import DataProcessor
    from sensor_worker import SensorWorker
except ImportError:
    from src.gui.main_window import MainWindow
    from src.logger import DataLogger
    from src.processor import DataProcessor
    from src.sensor_worker import SensorWorker


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("Pendulum Dashboard")

    data_queue: multiprocessing.Queue = multiprocessing.Queue()
    processor = DataProcessor(buffer_size=1000)
    processor.load_calibration(None)  # Restores calibration.json if present

    logger = DataLogger()
    worker = SensorWorker(
        data_queue=data_queue,
        simulate=True,
        zero_offset=processor.zero_offset,
    )
    worker.start()

    window = MainWindow(
        data_queue=data_queue,
        worker=worker,
        processor=processor,
        logger=logger,
    )
    window.show()

    try:
        return app.exec()
    finally:
        if worker.is_alive():
            worker.stop()
            worker.join(timeout=2.0)


if __name__ == "__main__":
    multiprocessing.freeze_support()
    sys.exit(main())
