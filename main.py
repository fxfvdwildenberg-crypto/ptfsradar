from __future__ import annotations

import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import cv2
import mss
import numpy as np
import pytesseract
from pytesseract import Output
from PySide6.QtCore import Qt, QRect, QPoint, QTimer
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (
    QApplication, QDialog, QFrame, QGridLayout, QHBoxLayout, QLabel,
    QMainWindow, QMessageBox, QPushButton, QScrollArea, QVBoxLayout,
    QWidget
)

# A frozen EXE stores its bundled resources in PyInstaller's temporary folder.
# User settings and telemetry must instead live in a persistent user-writable folder.
IS_FROZEN = bool(getattr(sys, "frozen", False))
if IS_FROZEN:
    APP_DIR = Path(sys.executable).resolve().parent
    RUNTIME_DIR = Path(getattr(sys, "_MEIPASS", APP_DIR))
    DATA_HOME = Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
    DATA_DIR = DATA_HOME / "ATC365" / "PTFS Flight Tracker"
else:
    APP_DIR = Path(__file__).resolve().parent
    RUNTIME_DIR = APP_DIR
    DATA_DIR = APP_DIR

DATA_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = DATA_DIR / "tracker_config.json"
OUTPUT_PATH = DATA_DIR / "latest_telemetry.json"

REGION_LABELS = {
    "speed": "Speed",
    "altitude": "Altitude",
    "heading": "Heading",
    "flaps": "Flaps",
    "gear": "Landing gear",
    "advanced": "Advanced mode",
    "warnings": "Visible warnings",
    "minimap": "Minimap",
}

DEFAULT_CONFIG: dict[str, Any] = {
    "schema_version": 1,
    "regions": {},
}


def configure_tesseract() -> None:
    """Prefer the OCR engine bundled inside the standalone Windows build."""
    override = os.environ.get("TESSERACT_CMD")
    if override and Path(override).is_file():
        pytesseract.pytesseract.tesseract_cmd = override
        return

    bundled_dir = RUNTIME_DIR / "tesseract"
    bundled_exe = bundled_dir / "tesseract.exe"
    if bundled_exe.is_file():
        pytesseract.pytesseract.tesseract_cmd = str(bundled_exe)
        # Tesseract resolves its language models from this directory's tessdata subfolder.
        os.environ["TESSDATA_PREFIX"] = str(bundled_dir)
        return

    # Development fallback. End users of the packaged EXE do not need this.
    candidates = [
        Path(r"C:\Program Files\Tesseract-OCR\tesseract.exe"),
        Path(r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"),
    ]
    for candidate in candidates:
        if candidate.is_file():
            pytesseract.pytesseract.tesseract_cmd = str(candidate)
            return


def load_config() -> dict[str, Any]:
    if not CONFIG_PATH.exists():
        return json.loads(json.dumps(DEFAULT_CONFIG))
    try:
        data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Config must be a JSON object")
        data.setdefault("regions", {})
        return data
    except Exception as exc:
        raise RuntimeError(f"Could not read {CONFIG_PATH.name}: {exc}") from exc


def save_config(config: dict[str, Any]) -> None:
    temp_path = CONFIG_PATH.with_suffix(".tmp")
    temp_path.write_text(json.dumps(config, indent=2), encoding="utf-8")
    temp_path.replace(CONFIG_PATH)


def image_to_qpixmap(rgb: np.ndarray) -> QPixmap:
    rgb = np.ascontiguousarray(rgb)
    h, w, _ = rgb.shape
    qimg = QImage(rgb.data, w, h, int(rgb.strides[0]), QImage.Format.Format_RGB888).copy()
    return QPixmap.fromImage(qimg)


class ScreenCapture:
    def __init__(self) -> None:
        self.sct = mss.mss()
        if len(self.sct.monitors) < 2:
            raise RuntimeError("No primary display was found.")
        self.monitor = dict(self.sct.monitors[1])

    def full_screen(self) -> np.ndarray:
        frame = np.array(self.sct.grab(self.monitor))[:, :, :3]
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    def region(self, rect: dict[str, int]) -> np.ndarray:
        area = {
            "left": int(self.monitor["left"] + rect["x"]),
            "top": int(self.monitor["top"] + rect["y"]),
            "width": max(1, int(rect["width"])),
            "height": max(1, int(rect["height"])),
        }
        frame = np.array(self.sct.grab(area))[:, :, :3]
        return cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

    def close(self) -> None:
        self.sct.close()


class SelectionCanvas(QWidget):
    """Screenshot canvas that returns a selected rectangle in original pixels."""

    def __init__(self, rgb: np.ndarray, max_width: int = 1280, max_height: int = 720):
        super().__init__()
        self.original_width = int(rgb.shape[1])
        self.original_height = int(rgb.shape[0])
        factor = min(max_width / self.original_width, max_height / self.original_height, 1.0)
        self.display_width = max(1, int(self.original_width * factor))
        self.display_height = max(1, int(self.original_height * factor))
        self.scale_x = self.original_width / self.display_width
        self.scale_y = self.original_height / self.display_height
        self.pixmap = image_to_qpixmap(rgb).scaled(
            self.display_width, self.display_height,
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        self.setFixedSize(self.display_width, self.display_height)
        self.anchor: QPoint | None = None
        self.cursor_point: QPoint | None = None
        self.selection: QRect | None = None

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.drawPixmap(0, 0, self.pixmap)
        if self.anchor is not None and self.cursor_point is not None:
            rect = QRect(self.anchor, self.cursor_point).normalized()
            painter.setPen(QPen(QColor("#f5c451"), 2, Qt.PenStyle.SolidLine))
            painter.setBrush(QColor(245, 196, 81, 45))
            painter.drawRect(rect)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.MouseButton.LeftButton:
            self.anchor = event.position().toPoint()
            self.cursor_point = self.anchor
            self.selection = None
            self.update()

    def mouseMoveEvent(self, event) -> None:
        if self.anchor is not None:
            self.cursor_point = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:
        if self.anchor is not None and event.button() == Qt.MouseButton.LeftButton:
            self.cursor_point = event.position().toPoint()
            rect = QRect(self.anchor, self.cursor_point).normalized().intersected(self.rect())
            if rect.width() >= 5 and rect.height() >= 5:
                self.selection = rect
            self.anchor = None
            self.update()

    def selected_region(self) -> dict[str, int] | None:
        if self.selection is None:
            return None
        r = self.selection
        x1 = max(0, int(r.left() * self.scale_x))
        y1 = max(0, int(r.top() * self.scale_y))
        x2 = min(self.original_width, int((r.right() + 1) * self.scale_x))
        y2 = min(self.original_height, int((r.bottom() + 1) * self.scale_y))
        return {
            "x": x1,
            "y": y1,
            "width": max(1, x2 - x1),
            "height": max(1, y2 - y1),
        }


class RegionPickerDialog(QDialog):
    def __init__(self, capture: ScreenCapture, title: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle(f"Select {title} area")
        self.setModal(True)
        self.selected: dict[str, int] | None = None

        root = QVBoxLayout(self)
        heading = QLabel(
            f"Drag a rectangle around the {title} area. Select only the text or indicator "
            "for individual fields; select the whole minimap for Minimap."
        )
        heading.setWordWrap(True)
        root.addWidget(heading)

        self.canvas = SelectionCanvas(capture.full_screen())
        scroll = QScrollArea()
        scroll.setWidget(self.canvas)
        scroll.setWidgetResizable(False)
        root.addWidget(scroll, 1)

        buttons = QHBoxLayout()
        cancel = QPushButton("Cancel")
        use = QPushButton("Use selected area")
        use.setObjectName("primary")
        cancel.clicked.connect(self.reject)
        use.clicked.connect(self.accept_selection)
        buttons.addStretch(1)
        buttons.addWidget(cancel)
        buttons.addWidget(use)
        root.addLayout(buttons)
        self.resize(min(self.canvas.width() + 50, 1350), min(self.canvas.height() + 130, 850))

    def accept_selection(self) -> None:
        region = self.canvas.selected_region()
        if region is None:
            QMessageBox.information(self, "Select an area", "Drag over the screen to select an area first.")
            return
        self.selected = region
        self.accept()


class CalibrationDialog(QDialog):
    def __init__(self, config: dict[str, Any], capture: ScreenCapture, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Calibrate PTFS screen areas")
        self.setMinimumWidth(560)
        self.config = json.loads(json.dumps(config))
        self.capture = capture

        root = QVBoxLayout(self)
        intro = QLabel(
            "Select each value on your PTFS screen. Keep the game visible while selecting. "
            "Heading may be selected from a compass/HUD outside the Flight Kit."
        )
        intro.setWordWrap(True)
        root.addWidget(intro)

        for key, label_text in REGION_LABELS.items():
            row = QHBoxLayout()
            label = QLabel(label_text)
            label.setMinimumWidth(150)
            state = QLabel("Configured" if key in self.config["regions"] else "Not set")
            state.setObjectName("muted")
            button = QPushButton("Choose area")
            button.clicked.connect(lambda _checked=False, k=key, s=state: self.pick(k, s))
            row.addWidget(label)
            row.addStretch(1)
            row.addWidget(state)
            row.addWidget(button)
            root.addLayout(row)

        note = QLabel(
            "Tip: speed, altitude, heading and flaps should be tight crops around the displayed value. "
            "For gear/Advanced/warnings, select the indicator text. The minimap is saved as a visual crop; "
            "this beta does not yet calculate aircraft coordinates from it."
        )
        note.setWordWrap(True)
        note.setObjectName("muted")
        root.addWidget(note)

        buttons = QHBoxLayout()
        close = QPushButton("Done")
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        buttons.addStretch(1)
        buttons.addWidget(close)
        root.addLayout(buttons)

    def pick(self, key: str, state_label: QLabel) -> None:
        try:
            dialog = RegionPickerDialog(self.capture, REGION_LABELS[key], self)
            if dialog.exec() == QDialog.DialogCode.Accepted and dialog.selected:
                self.config["regions"][key] = dialog.selected
                state_label.setText("Configured")
        except Exception as exc:
            QMessageBox.critical(self, "Capture error", str(exc))


def run_ocr(rgb: np.ndarray, numeric: bool = False) -> tuple[str, float]:
    if rgb.size == 0:
        return "", 0.0

    gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    gray = cv2.resize(gray, None, fx=3, fy=3, interpolation=cv2.INTER_CUBIC)
    gray = cv2.GaussianBlur(gray, (3, 3), 0)
    _, processed = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)

    config = "--oem 3 --psm 7"
    if numeric:
        config += " -c tessedit_char_whitelist=0123456789.,%"

    try:
        data = pytesseract.image_to_data(processed, config=config, output_type=Output.DICT)
        words: list[str] = []
        confidences: list[float] = []
        for word, confidence in zip(data.get("text", []), data.get("conf", [])):
            word = str(word).strip()
            try:
                conf = float(confidence)
            except (TypeError, ValueError):
                conf = -1
            if word and conf >= 0:
                words.append(word)
                confidences.append(conf)
        text = " ".join(words).strip()
        confidence = sum(confidences) / len(confidences) if confidences else 0.0
        return text, round(confidence, 1)
    except pytesseract.TesseractNotFoundError:
        raise RuntimeError(
            "The bundled OCR engine could not be found. Download the standalone tracker EXE again."
        )


def parse_number(raw: str) -> str:
    match = re.search(r"\d{1,4}(?:[.,]\d{1,2})?", raw)
    if not match:
        return "UNKNOWN"
    return match.group(0).replace(",", ".")


def interpret_field(key: str, raw: str) -> str:
    cleaned = raw.strip().upper()
    if not cleaned:
        return "UNKNOWN"

    if key in {"speed", "altitude", "heading", "flaps"}:
        value = parse_number(cleaned)
        if value == "UNKNOWN":
            return value
        try:
            number = float(value)
        except ValueError:
            return "UNKNOWN"
        if key == "heading" and not (0 <= number <= 360):
            return "UNKNOWN"
        if key == "flaps":
            return f"{value}%"
        return value

    if key == "gear":
        if re.search(r"\b(DOWN|DN)\b", cleaned):
            return "DOWN"
        if re.search(r"\b(UP)\b", cleaned):
            return "UP"
        return "UNKNOWN"

    if key == "advanced":
        if "ADVANCED" in cleaned or re.search(r"\b(FULL|ON)\b", cleaned):
            return "ON"
        if "LIMITED" in cleaned or re.search(r"\b(OFF)\b", cleaned):
            return "OFF"
        return "UNKNOWN"

    if key == "warnings":
        warning_words = ("WARNING", "CAUTION", "FIRE", "FAULT", "ENGINE OUT", "STALL")
        return "WARNING VISIBLE" if any(word in cleaned for word in warning_words) else "UNKNOWN"

    return cleaned


class ValueCard(QFrame):
    def __init__(self, title: str, parent=None):
        super().__init__(parent)
        self.setObjectName("valueCard")
        layout = QVBoxLayout(self)
        name = QLabel(title.upper())
        name.setObjectName("cardLabel")
        self.value = QLabel("—")
        self.value.setObjectName("cardValue")
        self.value.setWordWrap(True)
        self.confidence = QLabel("Not calibrated")
        self.confidence.setObjectName("muted")
        layout.addWidget(name)
        layout.addWidget(self.value)
        layout.addWidget(self.confidence)

    def set_value(self, value: str, confidence: float | None = None) -> None:
        self.value.setText(value)
        if confidence is None:
            self.confidence.setText("Not calibrated")
        elif value == "UNKNOWN":
            self.confidence.setText("No readable value")
        else:
            self.confidence.setText(f"OCR confidence: {confidence:.0f}%")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("ATC365 PTFS Flight Tracker — PC Beta")
        self.resize(1040, 720)
        self.config = load_config()
        self.capture: ScreenCapture | None = None
        self.running = False
        self.timer = QTimer(self)
        self.timer.setInterval(1200)
        self.timer.timeout.connect(self.update_telemetry)
        self.cards: dict[str, ValueCard] = {}
        self.last_snapshot: dict[str, Any] = {}

        root_widget = QWidget()
        root = QVBoxLayout(root_widget)
        root.setContentsMargins(22, 18, 22, 18)
        root.setSpacing(14)

        header = QHBoxLayout()
        title_stack = QVBoxLayout()
        title = QLabel("ATC365 FLIGHT TRACKER")
        title.setObjectName("appTitle")
        subtitle = QLabel("PTFS • Windows PC • Local beta")
        subtitle.setObjectName("muted")
        title_stack.addWidget(title)
        title_stack.addWidget(subtitle)
        header.addLayout(title_stack)
        header.addStretch(1)
        self.status = QLabel("● STOPPED")
        self.status.setObjectName("statusOff")
        header.addWidget(self.status)
        root.addLayout(header)

        controls = QHBoxLayout()
        self.calibrate_button = QPushButton("Calibrate screen")
        self.calibrate_button.clicked.connect(self.open_calibration)
        self.start_button = QPushButton("Start capture")
        self.start_button.setObjectName("primary")
        self.start_button.clicked.connect(self.toggle_capture)
        controls.addWidget(self.calibrate_button)
        controls.addWidget(self.start_button)
        controls.addStretch(1)
        root.addLayout(controls)

        grid = QGridLayout()
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(12)
        card_defs = [
            ("speed", "Speed"), ("altitude", "Altitude"),
            ("heading", "Heading"), ("flaps", "Flaps"),
            ("gear", "Landing gear"), ("advanced", "Advanced mode"),
            ("warnings", "Visible warnings"),
        ]
        for index, (key, label_text) in enumerate(card_defs):
            card = ValueCard(label_text)
            self.cards[key] = card
            grid.addWidget(card, index // 3, index % 3)
        root.addLayout(grid)

        map_frame = QFrame()
        map_frame.setObjectName("mapCard")
        map_layout = QVBoxLayout(map_frame)
        map_title = QLabel("MINIMAP PREVIEW")
        map_title.setObjectName("cardLabel")
        self.minimap_preview = QLabel("Calibrate the minimap area to show a live crop here.")
        self.minimap_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.minimap_preview.setMinimumHeight(190)
        self.minimap_preview.setObjectName("mapPreview")
        map_layout.addWidget(map_title)
        map_layout.addWidget(self.minimap_preview)
        root.addWidget(map_frame)

        footer = QLabel(
            "This beta reads selected screen areas locally. It does not upload data. "
            "Minimap coordinates and automatic failure-clear status are not implemented yet."
        )
        footer.setObjectName("muted")
        footer.setWordWrap(True)
        root.addWidget(footer)
        self.setCentralWidget(root_widget)

        self.setStyleSheet("""
            QMainWindow, QWidget { background: #101317; color: #eef1f4; font-family: Segoe UI; }
            QLabel#appTitle { font-size: 23px; font-weight: 700; color: #f5c451; letter-spacing: 1px; }
            QLabel#muted { color: #8d98a5; font-size: 11px; }
            QLabel#statusOff { color: #9da7b2; font-weight: 700; padding: 8px 12px; }
            QLabel#statusOn { color: #69d6a5; font-weight: 700; padding: 8px 12px; }
            QFrame#valueCard, QFrame#mapCard {
                background: #191f26; border: 1px solid #2a333d; border-radius: 10px;
            }
            QLabel#cardLabel { color: #a7b0ba; font-size: 10px; font-weight: 700; letter-spacing: 1px; }
            QLabel#cardValue { color: #f5c451; font-size: 25px; font-weight: 700; }
            QLabel#mapPreview { background: #0c1014; color: #7e8995; border-radius: 6px; }
            QPushButton {
                background: #252d36; color: #eef1f4; border: 1px solid #3a4652;
                padding: 10px 15px; border-radius: 7px; font-weight: 600;
            }
            QPushButton:hover { background: #303b47; }
            QPushButton#primary { background: #d7a93f; color: #17191c; border: 0; }
            QPushButton#primary:hover { background: #edbd4d; }
        """)

    def ensure_capture(self) -> None:
        if self.capture is None:
            self.capture = ScreenCapture()

    def open_calibration(self) -> None:
        try:
            self.ensure_capture()
            dialog = CalibrationDialog(self.config, self.capture, self)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.config = dialog.config
                save_config(self.config)
                self.refresh_unconfigured_cards()
        except Exception as exc:
            QMessageBox.critical(self, "Calibration error", str(exc))

    def refresh_unconfigured_cards(self) -> None:
        for key, card in self.cards.items():
            if key not in self.config.get("regions", {}):
                card.set_value("—")
            else:
                card.confidence.setText("Ready to read")

    def toggle_capture(self) -> None:
        if self.running:
            self.timer.stop()
            self.running = False
            self.start_button.setText("Start capture")
            self.status.setText("● STOPPED")
            self.status.setObjectName("statusOff")
            self.status.style().unpolish(self.status)
            self.status.style().polish(self.status)
            return

        if not self.config.get("regions"):
            QMessageBox.information(self, "Calibration needed", "Choose at least one screen area before starting.")
            self.open_calibration()
            if not self.config.get("regions"):
                return

        try:
            self.ensure_capture()
            # Verify Tesseract before starting the timer.
            pytesseract.get_tesseract_version()
        except Exception as exc:
            QMessageBox.critical(self, "Could not start", str(exc))
            return

        self.running = True
        self.start_button.setText("Stop capture")
        self.status.setText("● LIVE")
        self.status.setObjectName("statusOn")
        self.status.style().unpolish(self.status)
        self.status.style().polish(self.status)
        self.update_telemetry()
        self.timer.start()

    def update_telemetry(self) -> None:
        if self.capture is None:
            return

        snapshot: dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "source": "windows_screen_ocr",
            "fields": {},
            "position": {"status": "NOT_IMPLEMENTED"},
        }

        try:
            for key in ("speed", "altitude", "heading", "flaps", "gear", "advanced", "warnings"):
                region = self.config.get("regions", {}).get(key)
                if not region:
                    snapshot["fields"][key] = {
                        "value": "UNKNOWN", "raw": "", "confidence": 0.0, "status": "NOT_CALIBRATED"
                    }
                    continue

                crop = self.capture.region(region)
                numeric = key in {"speed", "altitude", "heading", "flaps"}
                raw, confidence = run_ocr(crop, numeric=numeric)
                value = interpret_field(key, raw)
                snapshot["fields"][key] = {
                    "value": value,
                    "raw": raw,
                    "confidence": confidence,
                    "status": "DETECTED" if value != "UNKNOWN" else "UNKNOWN",
                }
                self.cards[key].set_value(value, confidence)

            mini_region = self.config.get("regions", {}).get("minimap")
            if mini_region:
                mini = self.capture.region(mini_region)
                pixmap = image_to_qpixmap(mini).scaled(
                    self.minimap_preview.width(), 240,
                    Qt.AspectRatioMode.KeepAspectRatio,
                    Qt.TransformationMode.SmoothTransformation,
                )
                self.minimap_preview.setPixmap(pixmap)
                snapshot["position"] = {"status": "CROP_ONLY", "coordinates": None}
            else:
                self.minimap_preview.setText("Minimap area not calibrated.")

            self.last_snapshot = snapshot
            temp = OUTPUT_PATH.with_suffix(".tmp")
            temp.write_text(json.dumps(snapshot, indent=2), encoding="utf-8")
            temp.replace(OUTPUT_PATH)

        except Exception as exc:
            self.timer.stop()
            self.running = False
            self.start_button.setText("Start capture")
            self.status.setText("● ERROR")
            self.status.setObjectName("statusOff")
            QMessageBox.critical(self, "Capture error", str(exc))

    def closeEvent(self, event) -> None:
        self.timer.stop()
        if self.capture is not None:
            self.capture.close()
        event.accept()


def main() -> int:
    configure_tesseract()
    app = QApplication(sys.argv)
    app.setFont(QFont("Segoe UI", 10))
    try:
        window = MainWindow()
    except Exception as exc:
        QMessageBox.critical(None, "ATC365 Flight Tracker", str(exc))
        return 1
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
