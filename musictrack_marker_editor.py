import json
from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


def load_musictrack(path: Path) -> tuple[dict, list[int], bytes]:
    raw_bytes = path.read_bytes()
    has_null = raw_bytes.endswith(b"\x00")
    text = raw_bytes.rstrip(b"\x00").decode("utf-8-sig")
    data = json.loads(text)
    markers = data["COMPONENTS"][0]["trackData"]["structure"]["markers"]
    suffix = b"\x00" if has_null else b""
    return data, [int(m) for m in markers], suffix


def save_musictrack(path: Path, data: dict, suffix: bytes = b"", make_backup: bool = True):
    if make_backup and path.exists():
        bak = path.with_name(path.name + ".bak")
        if not bak.exists():
            bak.write_bytes(path.read_bytes())
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + suffix
    path.write_bytes(payload)


def smooth_markers_linear(markers: list[int], start_idx: int, end_idx: int) -> list[int]:
    """
    Заменяет markers[start_idx : end_idx + 1] на ровную линейную сетку
    между markers[start_idx] и markers[end_idx] с сохранением длины списка.
    """
    n = len(markers)
    if n < 2:
        return list(markers)
    start_idx = max(0, min(start_idx, n - 2))
    end_idx = max(start_idx + 1, min(end_idx, n - 1))

    result = list(markers)
    v0 = markers[start_idx]
    v1 = markers[end_idx]
    span = end_idx - start_idx

    for i in range(start_idx, end_idx + 1):
        t = (i - start_idx) / span
        result[i] = int(round(v0 + (v1 - v0) * t))

    # Гарантируем строгую неубываемость
    for i in range(start_idx + 1, end_idx + 1):
        if result[i] < result[i - 1]:
            result[i] = result[i - 1]
    return result


class MusicTrackMarkerEditor(QWidget):
    def __init__(self, initial_file: Path | None = None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Редактор маркеров MusicTrack")
        self.resize(720, 520)

        self.file_path: Path | None = None
        self.data: dict | None = None
        self.suffix: bytes = b""
        self.markers: list[int] = []

        layout = QVBoxLayout(self)

        top_row = QHBoxLayout()
        open_btn = QPushButton("Открыть *_musictrack.tpl.ckd…")
        open_btn.clicked.connect(self.choose_file)
        self.path_label = QLabel("Файл не выбран")
        top_row.addWidget(open_btn)
        top_row.addWidget(self.path_label, 1)
        layout.addLayout(top_row)

        range_row = QHBoxLayout()
        range_row.addWidget(QLabel("Индекс с:"))
        self.from_spin = QSpinBox()
        self.from_spin.setRange(0, 999999)
        self.from_spin.valueChanged.connect(self.refresh_table)

        range_row.addWidget(QLabel("по:"))
        self.to_spin = QSpinBox()
        self.to_spin.setRange(0, 999999)
        self.to_spin.valueChanged.connect(self.refresh_table)

        self.full_track_cb = QCheckBox("Весь трек (0 .. последний)")
        self.full_track_cb.toggled.connect(self.on_full_track_toggled)

        detect_btn = QPushButton("Найти скачки интервалов")
        detect_btn.clicked.connect(self.detect_jump_range)

        apply_smooth_btn = QPushButton("Выровнять диапазон")
        apply_smooth_btn.clicked.connect(self.apply_smoothing)

        range_row.addWidget(self.from_spin)
        range_row.addWidget(self.to_spin)
        range_row.addWidget(self.full_track_cb)
        range_row.addWidget(detect_btn)
        range_row.addWidget(apply_smooth_btn)
        layout.addLayout(range_row)

        self.table = QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(["#", "Маркер (было)", "Маркер (стало)", "Шаг (было -> стало)"])
        layout.addWidget(self.table, 1)

        bottom_row = QHBoxLayout()
        self.backup_cb = QCheckBox("Создать .bak перед сохранением")
        self.backup_cb.setChecked(True)
        save_btn = QPushButton("Сохранить в musictrack.tpl.ckd")
        save_btn.clicked.connect(self.save_changes)
        bottom_row.addWidget(self.backup_cb)
        bottom_row.addStretch()
        bottom_row.addWidget(save_btn)
        layout.addLayout(bottom_row)

        if initial_file and initial_file.exists():
            self.load_file(initial_file)

    def choose_file(self):
        p, _ = QFileDialog.getOpenFileName(
            self, "Выбрать *_musictrack.tpl.ckd", "", "CKD files (*.ckd);;All files (*)"
        )
        if p:
            self.load_file(Path(p))

    def load_file(self, path: Path):
        try:
            data, markers, suffix = load_musictrack(path)
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка чтения", str(exc))
            return

        self.file_path = path
        self.data = data
        self.markers = markers
        self.suffix = suffix
        self.path_label.setText(str(path))

        max_idx = max(0, len(markers) - 1)
        self.from_spin.blockSignals(True)
        self.to_spin.blockSignals(True)
        self.from_spin.setMaximum(max_idx)
        self.to_spin.setMaximum(max_idx)
        self.from_spin.setValue(0)
        self.to_spin.setValue(max_idx)
        self.from_spin.blockSignals(False)
        self.to_spin.blockSignals(False)

        self.refresh_table()

    def on_full_track_toggled(self, checked: bool):
        if checked and self.markers:
            self.from_spin.setValue(0)
            self.to_spin.setValue(len(self.markers) - 1)
        self.from_spin.setEnabled(not checked)
        self.to_spin.setEnabled(not checked)

    def detect_jump_range(self):
        if len(self.markers) < 4:
            return
        diffs = [self.markers[i] - self.markers[i - 1] for i in range(1, len(self.markers))]
        med = sorted(diffs)[len(diffs) // 2]
        outliers = [i for i, d in enumerate(diffs, start=1) if abs(d - med) > med * 0.25]
        if not outliers:
            QMessageBox.information(self, "Анализ", "Резких скачков интервалов не найдено.")
            return
        start_i = max(0, outliers[0] - 1)
        end_i = min(len(self.markers) - 1, outliers[-1] + 1)
        self.full_track_cb.setChecked(False)
        self.from_spin.setValue(start_i)
        self.to_spin.setValue(end_i)

    def apply_smoothing(self):
        if not self.markers:
            return
        self.markers = smooth_markers_linear(self.markers, self.from_spin.value(), self.to_spin.value())
        self.refresh_table()

    def refresh_table(self):
        if not self.data or not self.markers:
            self.table.setRowCount(0)
            return

        orig = self.data["COMPONENTS"][0]["trackData"]["structure"]["markers"]
        preview = smooth_markers_linear(self.markers, self.from_spin.value(), self.to_spin.value())

        self.table.setRowCount(len(preview))
        for i in range(len(preview)):
            old_m = int(orig[i]) if i < len(orig) else self.markers[i]
            new_m = preview[i]
            old_step = (int(orig[i]) - int(orig[i - 1])) if (i > 0 and i < len(orig)) else 0
            new_step = (preview[i] - preview[i - 1]) if i > 0 else 0

            row_vals = [
                str(i),
                str(old_m),
                str(new_m),
                f"{old_step} -> {new_step}",
            ]
            for col, val in enumerate(row_vals):
                item = QTableWidgetItem(val)
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if self.from_spin.value() <= i <= self.to_spin.value():
                    item.setBackground(Qt.cyan)
                self.table.setItem(i, col, item)

    def save_changes(self):
        if not self.file_path or not self.data:
            return
        smoothed = smooth_markers_linear(self.markers, self.from_spin.value(), self.to_spin.value())
        self.data["COMPONENTS"][0]["trackData"]["structure"]["markers"] = smoothed
        try:
            save_musictrack(self.file_path, self.data, self.suffix, make_backup=self.backup_cb.isChecked())
            self.markers = list(smoothed)
            self.refresh_table()
            QMessageBox.information(self, "Сохранено", f"Маркеры обновлены в:\n{self.file_path}")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка сохранения", str(exc))