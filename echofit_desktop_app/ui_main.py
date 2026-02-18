from __future__ import annotations

import datetime as _dt
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from PySide6.QtCore import Qt, Slot
from PySide6.QtGui import QFont, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPushButton,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from pi_client import PiClient, PiMessage
from cv_worker import CVWorker


def _fmt_ts(ts: float) -> str:
    try:
        return _dt.datetime.fromtimestamp(ts).strftime("%H:%M:%S")
    except Exception:
        return "??:??:??"


def _fmt_dt(ts: float) -> str:
    try:
        return _dt.datetime.fromtimestamp(ts).strftime("%b %d %H:%M:%S")
    except Exception:
        return "—"


def _bool_to_mark(v: Optional[bool]) -> str:
    if v is True:
        return "✓"
    if v is False:
        return "✗"
    return "—"


def _get_bool_any(d: Dict, keys: List[str]) -> bool:
    for k in keys:
        if k in d:
            try:
                return bool(d.get(k))
            except Exception:
                return False
    return False


def _get_nested_bool(d: Dict, parent_keys: List[str], child_keys: List[str]) -> Optional[bool]:
    for pk in parent_keys:
        sub = d.get(pk)
        if isinstance(sub, dict):
            for ck in child_keys:
                if ck in sub:
                    try:
                        return bool(sub.get(ck))
                    except Exception:
                        return False
    return None

def _stability_mark(is_unstable: bool) -> str:
    # ✓ means stable, ✗ means unstable
    return "✗" if is_unstable else "✓"


def _lean_mark(is_danger: bool) -> str:
    # ✓ means safe, ✗ means dangerous
    return "✗" if is_danger else "✓"




def _to_bool_strict(v) -> Optional[bool]:
    """Convert common representations to bool.
    Returns None if unknown / missing.
    Accepts: bool, 0/1, floats, 'true'/'false' strings.
    """
    if v is None:
        return None
    if isinstance(v, bool):
        return v
    if isinstance(v, (int, float)):
        # treat 0 as False, non-zero as True
        return bool(v)
    if isinstance(v, str):
        s = v.strip().lower()
        if s in ("true", "t", "yes", "y", "1"):
            return True
        if s in ("false", "f", "no", "n", "0"):
            return False
    return None


def _build_reasons(exercise: Optional[str], payload: Dict, danger_f: bool, danger_b: bool) -> str:
    """Reasons are ONLY:
      - Depth (squat) OR Lockout (deadlift)
      - Dangerous forward lean
      - Dangerous backward lean
    """
    reasons: List[str] = []

    if exercise == "squat":
        if not bool(payload.get("depth_ok", False)):
            reasons.append("Depth")
    elif exercise == "deadlift":
        if not bool(payload.get("lockout_ok", False)):
            reasons.append("Lockout")

    if danger_f:
        reasons.append("Dangerous forward lean")
    if danger_b:
        reasons.append("Dangerous backward lean")

    return ", ".join(reasons) if reasons else ("—" if payload.get("rep_correct", True) else "Unknown")



@dataclass
class RepEntry:
    ts: float
    rep_num: int
    rep_correct: bool
    exercise: str
    depth_ok: Optional[bool] = None
    lockout_ok: Optional[bool] = None
    rise_ok: Optional[bool] = None        # situp: "height" reached
    legs_still: Optional[bool] = None     # situp: legs did not move
    danger_forward: bool = False
    danger_backward: bool = False
    danger_roll_pos: bool = False
    danger_roll_neg: bool = False
    reasons: str = "—"


@dataclass
class SetEntry:
    set_id: int
    exercise: str
    start_ts: float
    end_ts: Optional[float] = None
    reps: List[RepEntry] = field(default_factory=list)

    @property
    def total_reps(self) -> int:
        return len(self.reps)

    @property
    def correct_reps(self) -> int:
        return sum(1 for r in self.reps if r.rep_correct)

    @property
    def stable_roll(self) -> bool:
        """True if no rep had dangerous roll (either direction)."""
        if not self.reps:
            return True
        return all((not r.danger_roll_pos) and (not r.danger_roll_neg) for r in self.reps)


@dataclass
class UiState:
    connected: bool = False
    desktop_ready: bool = False
    exercise: Optional[str] = None
    set_active: bool = False
    phase: Optional[str] = None
    rep_count: int = 0
    correct_count: int = 0


class Card(QFrame):
    def __init__(self, title: str, value: str) -> None:
        super().__init__()
        self.setObjectName("card")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 10, 12, 10)
        lay.setSpacing(2)

        self.title = QLabel(title)
        self.title.setObjectName("cardTitle")
        self.value = QLabel(value)
        self.value.setObjectName("cardValue")

        lay.addWidget(self.title)
        lay.addWidget(self.value)

    def set_value(self, value: str) -> None:
        self.value.setText(value)


class MainWindow(QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("EchoFit Coach — Desktop UI (Milestone 5)")
        self.resize(1200, 720)

        self.state = UiState()

        self.client = PiClient()
        self.client.connected.connect(self._on_connected)
        self.client.disconnected.connect(self._on_disconnected)
        self.client.message.connect(self._on_message)
        self.client.error.connect(self._on_error)

        # CV worker starts immediately (warm up before Pi connect)
        self.cv: Optional[CVWorker] = None

        # set history
        self._next_set_id = 1
        self.sets: List[SetEntry] = []
        self.current_set: Optional[SetEntry] = None
        self.selected_set: Optional[SetEntry] = None

        # last-rep metrics for the live metric cards
        self._last_metric_a: Optional[bool] = None  # Depth (squat) / Lockout (deadlift) / Height (situp)
        self._last_metric_b: Optional[bool] = None  # Situp only: Legs Still
        self._last_danger_f: bool = False
        self._last_danger_b: bool = False
        self._last_unstable: bool = False

        self._build_ui()
        self._apply_style()
        self._render_state()

        # Start CV immediately (warm-up)
        self._start_cv()

    def _apply_style(self) -> None:
        # Explicit text colors so values are visible in dark-mode palettes
        self.setStyleSheet("""
        QLabel { font-size: 13px; color: #EAEAEA; }
        QMainWindow { background: #2B2B2B; }

        #card {
            border: 1px solid #3A3A3A;
            border-radius: 12px;
            background: #FFFFFF;
        }
        #cardTitle { color: #666; font-size: 12px; }
        #cardValue { color: #111; font-size: 20px; font-weight: 700; }

        QTableWidget {
            border: 1px solid #3A3A3A;
            border-radius: 10px;
            background: #1F1F1F;
            color: #EAEAEA;
            gridline-color: #3A3A3A;
        }
        QHeaderView::section {
            background: #2B2B2B;
            color: #EAEAEA;
            border: 1px solid #3A3A3A;
            padding: 6px;
        }
        """)

        # Make the preview box look consistent
        self.preview_box.setStyleSheet("border: 1px solid #3A3A3A; border-radius: 12px; color: #B0B0B0; background: #1F1F1F;")

    def _build_ui(self) -> None:
        root = QWidget()
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(16, 16, 16, 16)
        outer.setSpacing(10)

        title = QLabel("EchoFit Coach")
        f = QFont()
        f.setPointSize(18)
        f.setBold(True)
        title.setFont(f)
        outer.addWidget(title)

        # Top bar: connection + camera
        top = QHBoxLayout()
        top.setSpacing(10)

        self.status_dot = QLabel("●")
        self.status_dot.setFixedWidth(14)
        self.status_dot.setAlignment(Qt.AlignCenter)
        top.addWidget(self.status_dot)

        self.status_label = QLabel("Disconnected")
        self.status_label.setMinimumWidth(120)
        top.addWidget(self.status_label)

        self.host_in = QLineEdit()
        self.host_in.setPlaceholderText("Pi host")
        self.host_in.setText("10.42.0.1")
        self.host_in.setMinimumWidth(220)
        top.addWidget(QLabel("Host:"))
        top.addWidget(self.host_in)

        self.port_in = QLineEdit()
        self.port_in.setPlaceholderText("9999")
        self.port_in.setText("9999")
        self.port_in.setMaximumWidth(90)
        top.addWidget(QLabel("Port:"))
        top.addWidget(self.port_in)

        self.connect_btn = QPushButton("Connect")
        self.connect_btn.clicked.connect(self._toggle_connect)
        top.addWidget(self.connect_btn)

        top.addStretch(1)

        self.cam_index = QSpinBox()
        self.cam_index.setMinimum(0)
        self.cam_index.setMaximum(10)
        self.cam_index.setValue(0)
        self.cam_index.valueChanged.connect(self._on_cam_index_changed)
        top.addWidget(QLabel("Camera:"))
        top.addWidget(self.cam_index)

        self.preview_toggle = QCheckBox("Video preview")
        self.preview_toggle.setChecked(True)
        self.preview_toggle.stateChanged.connect(self._on_preview_toggle)
        top.addWidget(self.preview_toggle)

        outer.addLayout(top)

        # Cards row
        cards = QHBoxLayout()
        cards.setSpacing(10)

        self.card_workout = Card("Workout", "—")
        self.card_set = Card("Set", "Inactive")
        self.card_ready = Card("Desktop", "Not ready")
        self.card_reps = Card("Reps", "0")
        self.card_correct = Card("Correct", "0")
        self.card_incorrect = Card("Incorrect", "0")

        for c in [self.card_workout, self.card_set, self.card_ready,
                  self.card_reps, self.card_correct, self.card_incorrect]:
            c.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            cards.addWidget(c)

        outer.addLayout(cards)

        # Exercise-specific metric cards row (changes by workout)
        metric_cards = QHBoxLayout()
        metric_cards.setSpacing(10)

        self.card_metric_a = Card("—", "—")
        self.card_metric_b = Card("—", "—")
        self.card_metric_c = Card("—", "—")
        self.card_metric_d = Card("—", "—")

        for c in [self.card_metric_a, self.card_metric_b, self.card_metric_c, self.card_metric_d]:
            c.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            metric_cards.addWidget(c)

        outer.addLayout(metric_cards)

        # Split main area
        split = QSplitter()
        split.setOrientation(Qt.Horizontal)

        # Left: sets history
        left = QWidget()
        llay = QVBoxLayout(left)
        llay.setContentsMargins(0, 0, 0, 0)
        llay.setSpacing(8)

        ltitle = QLabel("Set History")
        ltitle.setFont(QFont("", 13, QFont.Bold))
        llay.addWidget(ltitle)

        self.set_table = QTableWidget(0, 6)
        self.set_table.setHorizontalHeaderLabels(["Set", "Workout", "Start", "End", "Reps", "Correct"])

        self.set_table.horizontalHeader().setStretchLastSection(True)
        self.set_table.setAlternatingRowColors(True)
        self.set_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.set_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.set_table.setSelectionMode(QTableWidget.SingleSelection)
        self.set_table.itemSelectionChanged.connect(self._on_set_selected)
        llay.addWidget(self.set_table, stretch=1)

        self.log_label = QLabel("")
        self.log_label.setWordWrap(True)
        self.log_label.setStyleSheet("color: #B0B0B0;")
        llay.addWidget(self.log_label)

        split.addWidget(left)

        # Right: reps + preview
        right = QWidget()
        rlay = QVBoxLayout(right)
        rlay.setContentsMargins(0, 0, 0, 0)
        rlay.setSpacing(8)

        rtitle = QLabel("Reps (Selected Set)")
        rtitle.setFont(QFont("", 13, QFont.Bold))
        rlay.addWidget(rtitle)

        reps_row = QHBoxLayout()
        reps_row.setSpacing(10)

        self.rep_table = QTableWidget(0, 9)
        
        self.rep_table.setHorizontalHeaderLabels([
            "Time", "Rep #", "Correct",
            "Depth", "Lockout",
            "Forward Lean", "Backward Lean", "Stability",
            "Reasons",
        ])

        self.rep_table.horizontalHeader().setStretchLastSection(True)
        self.rep_table.setAlternatingRowColors(True)
        self.rep_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.rep_table.setSelectionBehavior(QTableWidget.SelectRows)
        self.rep_table.setSelectionMode(QTableWidget.SingleSelection)
        reps_row.addWidget(self.rep_table, stretch=3)

        self.preview_box = QLabel("Video preview")
        self.preview_box.setAlignment(Qt.AlignCenter)
        self.preview_box.setMinimumWidth(360)
        self.preview_box.setScaledContents(True)
        reps_row.addWidget(self.preview_box, stretch=2)

        rlay.addLayout(reps_row, stretch=1)
        split.addWidget(right)

        split.setStretchFactor(0, 2)
        split.setStretchFactor(1, 5)
        outer.addWidget(split, stretch=1)

        # Initial configuration (no workout selected yet)
        self._apply_exercise_ui(None)

    def _render_state(self) -> None:
        if self.state.connected:
            self.status_dot.setStyleSheet("color: #2ecc71;")
            self.status_label.setText("Connected")
            self.connect_btn.setText("Disconnect")
        else:
            self.status_dot.setStyleSheet("color: #e74c3c;")
            self.status_label.setText("Disconnected")
            self.connect_btn.setText("Connect")

        self.card_workout.set_value(self.state.exercise or "—")
        self.card_set.set_value("Active" if self.state.set_active else "Inactive")
        self.card_ready.set_value("Ready" if self.state.desktop_ready else "Not ready")

        reps = int(self.state.rep_count)
        correct = int(self.state.correct_count)
        incorrect = max(0, reps - correct)
        self.card_reps.set_value(str(reps))
        self.card_correct.set_value(str(correct))
        self.card_incorrect.set_value(str(incorrect))

        self.preview_box.setVisible(self.preview_toggle.isChecked())

        # keep exercise-specific cards in sync
        self._update_metric_cards()

    def _apply_exercise_ui(self, exercise: Optional[str]) -> None:
        """Configure which metric cards + rep table columns are visible for a workout."""
        ex = (exercise or "").lower() or None

        # Default: hide everything until a workout is selected
        if ex not in ("squat", "deadlift", "situp"):
            self.card_metric_a.title.setText("—")
            self.card_metric_b.title.setText("—")
            self.card_metric_c.title.setText("—")
            self.card_metric_d.title.setText("—")

            self.card_metric_a.setVisible(False)
            self.card_metric_b.setVisible(False)
            self.card_metric_c.setVisible(False)
            self.card_metric_d.setVisible(False)

            # show all columns by default, then hide exercise-specific ones when chosen
            for i in range(self.rep_table.columnCount()):
                self.rep_table.setColumnHidden(i, False)
            return

        # Metric cards visibility + titles
        if ex == "squat":
            self.card_metric_a.title.setText("Depth")
            self.card_metric_b.title.setText("Forward Lean")
            self.card_metric_c.title.setText("Backward Lean")
            self.card_metric_d.title.setText("Stability")
            self.card_metric_a.setVisible(True)
            self.card_metric_b.setVisible(True)
            self.card_metric_c.setVisible(True)
            self.card_metric_d.setVisible(True)

        elif ex == "deadlift":
            self.card_metric_a.title.setText("Lockout")
            self.card_metric_b.title.setText("Forward Lean")
            self.card_metric_c.title.setText("Backward Lean")
            self.card_metric_d.title.setText("Stability")
            self.card_metric_a.setVisible(True)
            self.card_metric_b.setVisible(True)
            self.card_metric_c.setVisible(True)
            self.card_metric_d.setVisible(True)

        elif ex == "situp":
            self.card_metric_a.title.setText("Height")
            self.card_metric_b.title.setText("Legs Still")
            self.card_metric_c.title.setText("—")
            self.card_metric_d.title.setText("—")
            self.card_metric_a.setVisible(True)
            self.card_metric_b.setVisible(True)
            self.card_metric_c.setVisible(False)
            self.card_metric_d.setVisible(False)

        # Rep table: switch headers + hide irrelevant columns
        # Columns: 0 Time, 1 Rep#, 2 Correct, 3 Depth/Height, 4 Lockout/Legs, 5 FLean, 6 BLean, 7 Stability, 8 Reasons
        if ex == "squat":
            self.rep_table.horizontalHeaderItem(3).setText("Depth")
            self.rep_table.horizontalHeaderItem(4).setText("Lockout")
            self.rep_table.setColumnHidden(3, False)
            self.rep_table.setColumnHidden(4, True)
            self.rep_table.setColumnHidden(5, False)
            self.rep_table.setColumnHidden(6, False)
            self.rep_table.setColumnHidden(7, False)

        elif ex == "deadlift":
            self.rep_table.horizontalHeaderItem(3).setText("Depth")
            self.rep_table.horizontalHeaderItem(4).setText("Lockout")
            self.rep_table.setColumnHidden(3, True)
            self.rep_table.setColumnHidden(4, False)
            self.rep_table.setColumnHidden(5, False)
            self.rep_table.setColumnHidden(6, False)
            self.rep_table.setColumnHidden(7, False)

        elif ex == "situp":
            self.rep_table.horizontalHeaderItem(3).setText("Height")
            self.rep_table.horizontalHeaderItem(4).setText("Legs Still")
            self.rep_table.setColumnHidden(3, False)
            self.rep_table.setColumnHidden(4, False)
            self.rep_table.setColumnHidden(5, True)
            self.rep_table.setColumnHidden(6, True)
            self.rep_table.setColumnHidden(7, True)

        # Always keep these visible
        self.rep_table.setColumnHidden(0, False)
        self.rep_table.setColumnHidden(1, False)
        self.rep_table.setColumnHidden(2, False)
        self.rep_table.setColumnHidden(8, False)

    def _update_metric_cards(self) -> None:
        ex = (self.state.exercise or "").lower() or None
        if ex not in ("squat", "deadlift", "situp"):
            return

        if ex in ("squat", "deadlift"):
            self.card_metric_a.set_value(_bool_to_mark(self._last_metric_a))
            self.card_metric_b.set_value(_lean_mark(self._last_danger_f))
            self.card_metric_c.set_value(_lean_mark(self._last_danger_b))
            self.card_metric_d.set_value(_stability_mark(self._last_unstable))
        else:  # situp
            self.card_metric_a.set_value(_bool_to_mark(self._last_metric_a))
            self.card_metric_b.set_value(_bool_to_mark(self._last_metric_b))

    # ---------- CV ----------
    def _start_cv(self) -> None:
        if self.cv is not None:
            return

        self.state.desktop_ready = False
        self._render_state()

        self.cv = CVWorker(
            model_path="yolov8n-pose.pt",
            camera_index=int(self.cam_index.value()),
            fps_cap=20.0,
            preview_fps=12.0,
        )
        self.cv.log.connect(self._log)
        self.cv.ready.connect(self._on_desktop_ready)
        self.cv.preview_frame.connect(self._on_preview_frame)

        # Always capable of sending keypoints; only enabled during active set
        self.cv.on_keypoints = lambda payload: self.client.send("KEYPOINT_FRAME", payload)

        # We don't send DESKTOP_READY here directly; we send it when:
        #  - CV reports ready, AND
        #  - if connected to Pi (or later upon connect)
        self.cv.start()

        # Set preview state
        self.cv.set_preview(self.preview_toggle.isChecked())

    def _stop_cv(self) -> None:
        if self.cv is None:
            return
        try:
            self.cv.stop()
            self.cv.wait(1500)
        except Exception:
            pass
        self.cv = None
        self.state.desktop_ready = False
        self._render_state()

    @Slot()
    def _on_desktop_ready(self) -> None:
        self.state.desktop_ready = True
        self._render_state()

        # If we are already connected to Pi, announce ready immediately
        if self.client.is_connected():
            self.client.send("DESKTOP_READY", {"model": "yolov8n-pose", "camera_ready": True, "fps_cap": 20.0})

    @Slot(object)
    def _on_preview_frame(self, qimg) -> None:
        if not self.preview_toggle.isChecked():
            return
        try:
            self.preview_box.setPixmap(QPixmap.fromImage(qimg))
        except Exception:
            pass

    @Slot()
    def _on_cam_index_changed(self) -> None:
        if self.cv is not None:
            self.cv.update_camera_index(int(self.cam_index.value()))
            self._log("[UI] Camera index will apply after reopen (disconnect/reconnect is simplest).")

    @Slot()
    def _on_preview_toggle(self) -> None:
        if self.cv is not None:
            self.cv.set_preview(self.preview_toggle.isChecked())
        self._render_state()

    # ---------- Connection ----------
    @Slot()
    def _toggle_connect(self) -> None:
        if self.client.is_connected():
            self.client.disconnect_from_pi()
            return

        host = self.host_in.text().strip()
        try:
            port = int(self.port_in.text().strip())
        except Exception:
            port = 9999
            self.port_in.setText(str(port))

        self.client.connect_to_pi(host, port)

    @Slot()
    def _on_connected(self) -> None:
        self.state.connected = True
        self._log("Connected to Pi.")
        self._render_state()

        # If CV already warmed, tell Pi immediately
        if self.state.desktop_ready:
            self.client.send("DESKTOP_READY", {"model": "yolov8n-pose", "camera_ready": True, "fps_cap": 20.0})

    @Slot(str)
    def _on_disconnected(self, reason: str) -> None:
        self.state.connected = False
        self._log(f"Disconnected: {reason}")
        self._render_state()

    @Slot(str)
    def _on_error(self, text: str) -> None:
        self._log(text)

    def _log(self, text: str) -> None:
        self.log_label.setText(text)

    # ---------- Set history ----------
    def _refresh_set_table(self) -> None:
        self.set_table.setRowCount(0)
        for s in self.sets:
            row = self.set_table.rowCount()
            self.set_table.insertRow(row)
            vals = [
                str(s.set_id),
                s.exercise,
                _fmt_dt(s.start_ts),
                _fmt_dt(s.end_ts) if s.end_ts else "—",
                str(s.total_reps),
                str(s.correct_reps),
            ]

            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (0, 4, 5):
                    it.setTextAlignment(Qt.AlignCenter)
                self.set_table.setItem(row, c, it)

        if self.sets:
            self.set_table.selectRow(len(self.sets) - 1)

    @Slot()
    def _on_set_selected(self) -> None:
        row = self.set_table.currentRow()
        if row < 0 or row >= len(self.sets):
            return
        self.selected_set = self.sets[row]
        self._render_rep_table_for_selected()

    def _render_rep_table_for_selected(self) -> None:
        self.rep_table.setRowCount(0)
        s = self.selected_set
        if s is None:
            return

        # Ensure the table columns match the selected set workout
        self._apply_exercise_ui(s.exercise)

        for r in s.reps:
            row = self.rep_table.rowCount()
            self.rep_table.insertRow(row)

            ex = (r.exercise or "").lower()
            if ex == "situp":
                col3 = _bool_to_mark(r.rise_ok)
                col4 = _bool_to_mark(r.legs_still)
                col5 = "—"
                col6 = "—"
                col7 = "—"
            elif ex == "deadlift":
                col3 = "—"
                col4 = _bool_to_mark(r.lockout_ok)
                col5 = _lean_mark(r.danger_forward)
                col6 = _lean_mark(r.danger_backward)
                col7 = _stability_mark(r.danger_roll_pos or r.danger_roll_neg)
            else:  # squat
                col3 = _bool_to_mark(r.depth_ok)
                col4 = "—"
                col5 = _lean_mark(r.danger_forward)
                col6 = _lean_mark(r.danger_backward)
                col7 = _stability_mark(r.danger_roll_pos or r.danger_roll_neg)

            vals = [
                _fmt_ts(r.ts),
                str(r.rep_num),
                "✓" if r.rep_correct else "✗",
                col3,
                col4,
                col5,
                col6,
                col7,
                r.reasons,
            ]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c in (1, 2, 3, 4, 5, 6, 7):
                    it.setTextAlignment(Qt.AlignCenter)
                self.rep_table.setItem(row, c, it)

        self.rep_table.scrollToBottom()

    # ---------- Incoming Pi messages ----------
    @Slot(object)
    def _on_message(self, msg: PiMessage) -> None:
        mtype = msg.type
        p = msg.payload or {}

        if mtype == "EXERCISE_SELECTED":
            self.state.exercise = (p.get("exercise") or "").lower() or None
            self.state.phase = None
            self._apply_exercise_ui(self.state.exercise)
            self._render_state()

        elif mtype == "SET_STARTED":
            self.state.set_active = True
            if p.get("exercise"):
                self.state.exercise = (p.get("exercise") or "").lower() or None
            self.state.phase = None
            self.state.rep_count = 0
            self.state.correct_count = 0

            # reset last-metric cards for the new set
            self._last_metric_a = None
            self._last_metric_b = None
            self._last_danger_f = False
            self._last_danger_b = False
            self._last_unstable = False

            self._apply_exercise_ui(self.state.exercise)
            self._render_state()

            # start new set entry
            ex = self.state.exercise or "unknown"
            self.current_set = SetEntry(set_id=self._next_set_id, exercise=ex, start_ts=msg.ts)
            self._next_set_id += 1
            self.sets.append(self.current_set)
            self._refresh_set_table()

            if self.cv is not None:
                self.cv.set_streaming(True)

        elif mtype == "SET_ENDED":
            self.state.set_active = False
            self.state.phase = None
            if "total_reps" in p:
                self.state.rep_count = int(p.get("total_reps") or self.state.rep_count)
            if "correct_reps" in p:
                self.state.correct_count = int(p.get("correct_reps") or self.state.correct_count)
            self._render_state()

            if self.current_set is not None:
                self.current_set.end_ts = msg.ts
                self.current_set = None
                self._refresh_set_table()

            if self.cv is not None:
                self.cv.set_streaming(False)

        elif mtype == "WORKOUT_ENDED":
            self.state.set_active = False
            self.state.exercise = None
            self.state.phase = None
            self._render_state()

            if self.current_set is not None:
                self.current_set.end_ts = msg.ts
                self.current_set = None
                self._refresh_set_table()

            if self.cv is not None:
                self.cv.set_streaming(False)

        elif mtype == "PHASE_UPDATE":
            self.state.phase = p.get("phase")
            if p.get("exercise"):
                self.state.exercise = (p.get("exercise") or "").lower() or None
            self._apply_exercise_ui(self.state.exercise)
            self._render_state()

        elif mtype == "REP_RESULT":
            if "rep_count" in p:
                self.state.rep_count = int(p.get("rep_count") or self.state.rep_count)
            if "correct_rep_count" in p:
                self.state.correct_count = int(p.get("correct_rep_count") or self.state.correct_count)

            self._handle_rep_result(msg.ts, p)
            self._render_state()

        elif mtype == "PI_CONNECTED":
            self._log("Pi acknowledged connection.")
        elif mtype == "WORKOUT_READY":
            self._log("Pi ready for workout selection (voice).")

    def _handle_rep_result(self, ts: float, p: Dict) -> None:
        exercise = (self.state.exercise or p.get("exercise") or "—").lower()

        # Rep number
        if self.current_set:
            rep_num = len(self.current_set.reps) + 1
        else:
            rep_num = int(p.get("rep_count", 1))

        rep_correct = bool(p.get("rep_correct", False))

        # CV flags (unchanged)
        depth_ok = p.get("depth_ok", None)
        lockout_ok = p.get("lockout_ok", None)

        # Situp flags
        rise_ok = p.get("rise_ok", None)
        legs_still = p.get("legs_still", None)

        # IMU flags (THIS was the issue)
        danger_forward = bool(p.get("danger_forward", False))
        danger_backward = bool(p.get("danger_backward", False))
        danger_roll_pos = bool(p.get("danger_roll_pos", False))
        danger_roll_neg = bool(p.get("danger_roll_neg", False))

        # Reasons (exercise-specific; keep it simple and relevant)
        reasons: List[str] = []
        if exercise == "squat":
            if depth_ok is False:
                reasons.append("Depth")
            if danger_forward:
                reasons.append("Dangerous forward lean")
            if danger_backward:
                reasons.append("Dangerous backward lean")
            if danger_roll_pos or danger_roll_neg:
                reasons.append("Unstable")

        elif exercise == "deadlift":
            if lockout_ok is False:
                reasons.append("Lockout")
            if danger_forward:
                reasons.append("Dangerous forward lean")
            if danger_backward:
                reasons.append("Dangerous backward lean")
            if danger_roll_pos or danger_roll_neg:
                reasons.append("Unstable")

        elif exercise == "situp":
            if rise_ok is False:
                reasons.append("Height")
            if legs_still is False:
                reasons.append("Legs moving")

        reason_str = ", ".join(reasons) if reasons else "—"

        entry = RepEntry(
            ts=ts,
            rep_num=rep_num,
            rep_correct=rep_correct,
            exercise=exercise,
            depth_ok=depth_ok if exercise == "squat" else None,
            lockout_ok=lockout_ok if exercise == "deadlift" else None,
            rise_ok=_to_bool_strict(rise_ok) if exercise == "situp" else None,
            legs_still=_to_bool_strict(legs_still) if exercise == "situp" else None,
            danger_forward=danger_forward,
            danger_backward=danger_backward,
            danger_roll_pos=danger_roll_pos,
            danger_roll_neg=danger_roll_neg,
            reasons=reason_str,
        )

        # Update live metric cards based on this rep (exercise-specific)
        if exercise == "squat":
            self._last_metric_a = _to_bool_strict(depth_ok)
            self._last_metric_b = None
            self._last_danger_f = danger_forward
            self._last_danger_b = danger_backward
            self._last_unstable = bool(danger_roll_pos or danger_roll_neg)
        elif exercise == "deadlift":
            self._last_metric_a = _to_bool_strict(lockout_ok)
            self._last_metric_b = None
            self._last_danger_f = danger_forward
            self._last_danger_b = danger_backward
            self._last_unstable = bool(danger_roll_pos or danger_roll_neg)
        elif exercise == "situp":
            self._last_metric_a = _to_bool_strict(rise_ok)
            self._last_metric_b = _to_bool_strict(legs_still)
            self._last_danger_f = False
            self._last_danger_b = False
            self._last_unstable = False

        if self.current_set is not None:
            self.current_set.reps.append(entry)
            self.selected_set = self.current_set
        elif self.sets:
            self.sets[-1].reps.append(entry)
            self.selected_set = self.sets[-1]

        self._refresh_set_table()
        self._render_rep_table_for_selected()


    def closeEvent(self, event) -> None:
        # stop streaming
        if self.cv is not None:
            self.cv.set_streaming(False)

        # stop worker + disconnect
        self._stop_cv()
        try:
            self.client.disconnect_from_pi()
        except Exception:
            pass
        event.accept()


def run() -> None:
    app = QApplication([])
    w = MainWindow()
    w.show()
    app.exec()


if __name__ == "__main__":
    run()
