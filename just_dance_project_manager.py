import datetime
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
import re

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "Just Dance Custom Project Manager"
META_FILE = ".jdcp_project.json"

VIDEO_CODECS = {
    "VP9 (.webm — лучший для JD PC, экономия 30–50%)": {
        "ext": ".webm",
        "vcodec": "libvpx-vp9",
        "crf": 28,
        "extra": ["-b:v", "0", "-row-mt", "1"],
        "acodec": "libopus",
    },
    "AV1 (.webm — максимальное сжатие, SVT-AV1)": {
        "ext": ".webm",
        "vcodec": "libsvtav1",
        "crf": 30,
        "extra": ["-preset", "6"],
        "acodec": "libopus",
    },
    "H.265 / HEVC (.mp4 — высокое сжатие)": {
        "ext": ".mp4",
        "vcodec": "libx265",
        "crf": 24,
        "extra": ["-tag:v", "hvc1"],
        "acodec": "aac",
    },
    "H.264 (.mp4 — быстрый и совместимый)": {
        "ext": ".mp4",
        "vcodec": "libx264",
        "crf": 22,
        "extra": [],
        "acodec": "aac",
    },
    "VP8 (.webm — классический кодек JD PC)": {
        "ext": ".webm",
        "vcodec": "libvpx",
        "crf": 12,
        "extra": ["-b:v", "3500k", "-auto-alt-ref", "0"],
        "acodec": "libvorbis",
    },
}


def open_in_explorer(path: Path):
    path = Path(path)
    if not path.exists():
        QMessageBox.warning(None, "Файл не найден", str(path))
        return
    if sys.platform == "win32":
        if path.is_file():
            subprocess.Popen(["explorer", "/select,", str(path)])
        else:
            os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", "-R", str(path)] if path.is_file() else ["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path if path.is_dir() else path.parent)])


def launch_file(path: Path):
    path = Path(path)
    if not path.exists():
        QMessageBox.warning(None, "Файл не найден", str(path))
        return
    if sys.platform == "win32":
        os.startfile(str(path))
    elif sys.platform == "darwin":
        subprocess.Popen(["open", str(path)])
    else:
        subprocess.Popen(["xdg-open", str(path)])


def load_ckd_json(path: Path):
    raw = Path(path).read_bytes().rstrip(b"\x00").decode("utf-8-sig")
    return json.loads(raw)


def save_ckd_json(path: Path, data):
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8") + b"\x00"
    Path(path).write_bytes(payload)


def get_component_class(component: dict) -> str:
    if not isinstance(component, dict):
        return ""
    for key in ("__class", "__class__"):
        val = component.get(key)
        if isinstance(val, str):
            return val
    return ""


def format_mb(size_bytes: int) -> str:
    return f"{size_bytes / (1024 * 1024):.1f} МБ"


class ScriptWorker(QThread):
    log_line = Signal(str)
    finished_job = Signal(bool, str)

    def __init__(self, cmd: list[str], cwd: Path | None = None, parent=None):
        super().__init__(parent)
        self.cmd = [str(x) for x in cmd if x is not None]
        self.cwd = str(cwd) if cwd else None

    def run(self):
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            process = subprocess.Popen(
                self.cmd,
                cwd=self.cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags,
            )
            if process.stdout is not None:
                for line in process.stdout:
                    cleaned = line.strip()
                    if cleaned:
                        self.log_line.emit(cleaned)
            rc = process.wait()
            if rc == 0:
                self.finished_job.emit(True, "Операция успешно завершена.")
            else:
                self.finished_job.emit(False, f"Процесс завершился с кодом {rc}.")
        except Exception as exc:
            self.finished_job.emit(False, f"Ошибка запуска: {exc}")


class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.resize(560, 250)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.unpacker = QLineEdit(str(settings.get("unpacker") or ""))
        self.packer = QLineEdit(str(settings.get("packer") or ""))
        self.karaoke_editor = QLineEdit(str(settings.get("karaoke_editor") or ""))
        self.ffmpeg_path = QLineEdit(str(settings.get("ffmpeg") or "ffmpeg"))

        form.addRow("Скрипт распаковки (.py):", self._path_row(self.unpacker, "Python scripts (*.py)"))
        form.addRow("Скрипт упаковки (.py):", self._path_row(self.packer, "Python scripts (*.py)"))
        form.addRow("Редактор KTape (.py):", self._path_row(self.karaoke_editor, "Python scripts (*.py)"))
        form.addRow("Путь к ffmpeg:", self._path_row(self.ffmpeg_path, "Executable (*.exe);;All files (*)"))
        
        self.encoder_mode = QComboBox()
        self.encoder_mode.addItems([
            "Процессор (CPU — libx264)",
            "NVIDIA (NVENC — h264_nvenc)",
            "AMD (AMF — h264_amf)",
            "Intel (QuickSync — h264_qsv)",
        ])
        mode_map = {"cpu": 0, "nvidia": 1, "amd": 2, "intel": 3}
        self.encoder_mode.setCurrentIndex(mode_map.get(str(settings.get("encoder_mode") or "cpu"), 0))
        form.addRow("Кодировщик видео (Premiere):", self.encoder_mode)
        layout.addLayout(form)

        hint = QLabel(
            "Если ffmpeg добавлен в системную переменную PATH, оставьте просто «ffmpeg» "
            "или укажите полный путь до ffmpeg.exe."
        )
        hint.setWordWrap(True)
        layout.addWidget(hint)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _path_row(self, field: QLineEdit, filter_text: str) -> QWidget:
        row = QWidget()
        layout = QHBoxLayout(row)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(field)
        button = QPushButton("...")
        button.clicked.connect(lambda: self.pick(field, filter_text))
        layout.addWidget(button)
        return row

    def pick(self, field: QLineEdit, filter_text: str):
        path, _ = QFileDialog.getOpenFileName(self, "Выбрать файл", field.text(), filter_text)
        if path:
            field.setText(path)

    def values(self) -> dict:
        modes = ["cpu", "nvidia", "amd", "intel"]
        idx = max(0, min(3, self.encoder_mode.currentIndex()))
        return {
            "unpacker": self.unpacker.text().strip(),
            "packer": self.packer.text().strip(),
            "karaoke_editor": self.karaoke_editor.text().strip(),
            "ffmpeg": self.ffmpeg_path.text().strip() or "ffmpeg",
            "encoder_mode": modes[idx],
        }


class SongDescriptionDialog(QDialog):
    def __init__(self, title: str, artist: str, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Редактирование Song Description")
        self.setMinimumWidth(420)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.title_edit = QLineEdit(title)
        self.artist_edit = QLineEdit(artist)
        form.addRow("Название песни (Title):", self.title_edit)
        form.addRow("Исполнитель (Artist):", self.artist_edit)
        layout.addLayout(form)

        note = QLabel("Изменяются только поля Title и Artist. Остальные поля songdesc.tpl.ckd сохраняются.")
        note.setWordWrap(True)
        note.setStyleSheet("color: #777;")
        layout.addWidget(note)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def values(self) -> tuple[str, str]:
        return self.title_edit.text().strip(), self.artist_edit.text().strip()


class VideoCompressDialog(QDialog):
    def __init__(self, video_path: Path, parent=None):
        super().__init__(parent)
        self.video_path = video_path
        self.setWindowTitle("Сжатие видео (FFmpeg)")
        self.setMinimumWidth(480)
        layout = QVBoxLayout(self)

        size_str = format_mb(video_path.stat().st_size) if video_path.exists() else "—"
        info = QLabel(f"Файл: {video_path.name} ({size_str})")
        info.setStyleSheet("font-weight: bold;")
        layout.addWidget(info)

        form = QFormLayout()
        self.codec_combo = QComboBox()
        self.codec_combo.addItems(list(VIDEO_CODECS.keys()))
        self.codec_combo.currentTextChanged.connect(self._on_codec_changed)
        form.addRow("Кодек сжатия:", self.codec_combo)

        self.crf_spin = QSpinBox()
        self.crf_spin.setRange(14, 42)
        self.crf_spin.setValue(28)
        form.addRow("Качество (CRF, выше = сильнее сжатие):", self.crf_spin)

        self.speed_combo = QComboBox()
        self.speed_combo.addItems(["fast (быстро)", "medium (баланс)", "slow (макс. сжатие)"])
        self.speed_combo.setCurrentIndex(1)
        form.addRow("Скорость кодирования:", self.speed_combo)

        self.keep_audio_cb = QCheckBox("Оставить аудиодорожку без изменений (или перекодировать в Opus/AAC)")
        self.keep_audio_cb.setChecked(True)
        form.addRow("", self.keep_audio_cb)

        self.replace_cb = QCheckBox("Заменить исходный видеофайл в папке проекта")
        self.replace_cb.setChecked(True)
        form.addRow("", self.replace_cb)

        self.backup_cb = QCheckBox("Сохранить резервную копию исходника (.bak)")
        self.backup_cb.setChecked(False)
        form.addRow("", self.backup_cb)

        layout.addLayout(form)

        note = QLabel(
            "Подсказка: для уменьшения объёма на ~30–45% без заметной потери чёткости "
            "оптимальны VP9 (CRF 28–31) или H.265 (CRF 24–27)."
        )
        note.setWordWrap(True)
        note.setStyleSheet("color: #777;")
        layout.addWidget(note)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Сжать")
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addWidget(buttons)

    def _on_codec_changed(self, label: str):
        cfg = VIDEO_CODECS.get(label)
        if cfg:
            self.crf_spin.setValue(cfg["crf"])

    def config(self) -> dict:
        label = self.codec_combo.currentText()
        cfg = VIDEO_CODECS[label].copy()
        speed_idx = self.speed_combo.currentIndex()
        cfg["speed_idx"] = speed_idx
        cfg["crf"] = self.crf_spin.value()
        cfg["keep_audio"] = self.keep_audio_cb.isChecked()
        cfg["replace"] = self.replace_cb.isChecked()
        cfg["backup"] = self.backup_cb.isChecked()
        return cfg


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1180, 770)
        self.app_dir = Path(__file__).resolve().parent
        self.settings_file = self.app_dir / "manager_settings.json"
        self.settings = self.load_settings()

        raw_root = self.settings.get("projects_root")
        self.projects_root = Path(raw_root) if raw_root else (self.app_dir / "Projects")
        self.projects_root.mkdir(parents=True, exist_ok=True)

        self.current_project: Path | None = None
        self.active_workers: list[ScriptWorker] = []

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)

        top = QHBoxLayout()
        self.root_label = QLabel(f"Папка проектов: {self.projects_root}")
        self.root_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        top.addWidget(self.root_label, 1)

        choose_root = QPushButton("Изменить папку")
        choose_root.clicked.connect(self.choose_projects_root)
        settings_btn = QPushButton("Настройки")
        settings_btn.clicked.connect(self.open_settings)
        top.addWidget(choose_root)
        top.addWidget(settings_btn)
        root.addLayout(top)

        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter, 1)

        left = QWidget()
        left_layout = QVBoxLayout(left)
        left_layout.addWidget(QLabel("Мои проекты"))

        left_opts = QHBoxLayout()
        self.group_by_year_cb = QCheckBox("Группировать по году (JDVersion)")
        self.group_by_year_cb.setChecked(bool(self.settings.get("group_by_jdversion", False)))
        self.group_by_year_cb.toggled.connect(self.toggle_group_by_year)
        left_opts.addWidget(self.group_by_year_cb)
        left_layout.addLayout(left_opts)

        tag_filter_row = QHBoxLayout()
        tag_filter_row.addWidget(QLabel("Тег:"))
        self.tag_filter_combo = QComboBox()
        self.tag_filter_combo.currentTextChanged.connect(lambda _=None: self.refresh_projects())
        tag_filter_row.addWidget(self.tag_filter_combo, 1)
        left_layout.addLayout(tag_filter_row)

        self.project_list = QListWidget()
        self.project_list.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self.project_list.itemSelectionChanged.connect(self.on_project_selection_changed)
        left_layout.addWidget(self.project_list, 1)

        tags_box = QGroupBox("Теги проекта")
        tags_layout = QVBoxLayout(tags_box)
        self.project_tags_label = QLabel("Теги: —")
        self.project_tags_label.setWordWrap(True)
        tags_layout.addWidget(self.project_tags_label)

        tags_btns = QHBoxLayout()
        add_tag_btn = QPushButton("＋ Тег")
        add_tag_btn.clicked.connect(self.add_project_tag)
        remove_tag_btn = QPushButton("－ Убрать тег")
        remove_tag_btn.clicked.connect(self.remove_project_tag)
        tags_btns.addWidget(add_tag_btn)
        tags_btns.addWidget(remove_tag_btn)
        tags_layout.addLayout(tags_btns)
        left_layout.addWidget(tags_box)

        buttons = QHBoxLayout()
        new_btn = QPushButton("＋ Новый проект")
        new_btn.clicked.connect(self.create_project)
        
        self.batch_ipk_btn = QPushButton("Папка .ipk…")
        self.batch_ipk_btn.clicked.connect(self.batch_import_ipk_folder)
 
        self.delete_btn = QPushButton("Удалить")
        self.delete_btn.clicked.connect(self.delete_selected_projects)
        refresh_btn = QPushButton("Обновить")
        refresh_btn.clicked.connect(self.refresh_projects)
        buttons.addWidget(new_btn)
        buttons.addWidget(self.batch_ipk_btn)
        buttons.addWidget(self.delete_btn)
        buttons.addWidget(refresh_btn)
        left_layout.addLayout(buttons)
        splitter.addWidget(left)

        right = QWidget()
        right_layout = QVBoxLayout(right)

        self.project_title = QLabel("Выберите проект")
        self.project_title.setStyleSheet("font-size: 20px; font-weight: bold;")
        right_layout.addWidget(self.project_title)

        self.status_label = QLabel("🔴 Проект не выбран")
        right_layout.addWidget(self.status_label)

        self.song_info_group = QGroupBox("Информация о песне (songdesc.tpl.ckd)")
        song_info_layout = QVBoxLayout(self.song_info_group)
        self.song_name_label = QLabel("Название (Title): —")
        self.song_artist_label = QLabel("Автор / Исполнитель (Artist): —")
        self.song_map_label = QLabel("Системное имя (MapName): —")
        song_info_layout.addWidget(self.song_name_label)
        song_info_layout.addWidget(self.song_artist_label)
        song_info_layout.addWidget(self.song_map_label)

        stats_row = QHBoxLayout()
        self.song_coaches_label = QLabel("Танцующие (NumCoach): —")
        self.song_difficulty_label = QLabel("Сложность (Difficulty): —")
        self.song_sweat_label = QLabel("Энергичность (SweatDifficulty): —")
        self.song_version_label = QLabel("JDVersion: —")
        for label in (
            self.song_coaches_label,
            self.song_difficulty_label,
            self.song_sweat_label,
            self.song_version_label,
        ):
            label.setWordWrap(True)
            stats_row.addWidget(label)
        song_info_layout.addLayout(stats_row)

        edit_song_btn = QPushButton("✏ Редактировать Title и Artist")
        edit_song_btn.clicked.connect(self.edit_song_description)
        song_info_layout.addWidget(edit_song_btn)
        right_layout.addWidget(self.song_info_group)

        action_row = QHBoxLayout()
        self.unpack_btn = QPushButton("Распаковать IPK")
        self.unpack_btn.clicked.connect(self.unpack_project)
        self.pack_btn = QPushButton("Запаковать IPK")
        self.pack_btn.clicked.connect(self.pack_project)
        self.premiere_btn = QPushButton("Подготовить файлы для видеоредактора")
        self.premiere_btn.clicked.connect(self.prepare_premiere_assets)
        self.folder_btn = QPushButton("Открыть папку проекта")
        self.folder_btn.clicked.connect(self.open_project_folder)
        
        self.add_files_btn = QPushButton("Добавить файлы…")             #
        self.add_files_btn.clicked.connect(self.add_files_to_project)   #
        action_row.addWidget(self.add_files_btn)                        #
        
        action_row.addWidget(self.unpack_btn)
        action_row.addWidget(self.pack_btn)
        action_row.addWidget(self.premiere_btn)
        action_row.addWidget(self.folder_btn)
        right_layout.addLayout(action_row)

        self.files_table = QTableWidget(0, 4)
        self.files_table.setHorizontalHeaderLabels(["Тип", "Файл", "Размер", "Действия"])
        self.files_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.files_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.files_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.files_table.horizontalHeader().setSectionResizeMode(3, QHeaderView.ResizeToContents)
        self.files_table.verticalHeader().setVisible(False)
        self.files_table.setEditTriggers(QTableWidget.NoEditTriggers)
        right_layout.addWidget(self.files_table, 1)

        log_group = QGroupBox("Лог выполнения")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(130)
        log_layout.addWidget(self.log_view)
        right_layout.addWidget(log_group)

        splitter.addWidget(right)
        splitter.setSizes([300, 880])

        self.refresh_projects()

    def closeEvent(self, event):
        running = [w for w in self.active_workers if w.isRunning()]
        if running:
            reply = QMessageBox.question(
                self,
                "Выполняется задача",
                "Сейчас выполняется фоновая операция (распаковка, упаковка или сжатие видео). Дождаться завершения?",
                QMessageBox.Yes | QMessageBox.No,
            )
            if reply == QMessageBox.Yes:
                event.ignore()
                return
            for w in running:
                w.quit()
                w.wait(2000)
        super().closeEvent(event)

    def append_log(self, text: str):
        self.log_view.appendPlainText(text)

    def _start_worker(self, cmd: list[str], cwd: Path | None, on_finished):
        self._set_busy(True)
        worker = ScriptWorker(cmd, cwd=cwd, parent=self)
        self.active_workers.append(worker)

        def handle_done(ok: bool, msg: str):
            self._set_busy(False)
            on_finished(ok, msg)

        def cleanup():
            if worker in self.active_workers:
                self.active_workers.remove(worker)
            worker.deleteLater()

        worker.log_line.connect(self.append_log, Qt.QueuedConnection)
        worker.finished_job.connect(handle_done, Qt.QueuedConnection)
        worker.finished.connect(cleanup, Qt.QueuedConnection)
        worker.start()

    def _is_busy(self) -> bool:
        return any(w.isRunning() for w in self.active_workers)

    def _set_busy(self, busy: bool):
        self.unpack_btn.setEnabled(not busy)
        self.pack_btn.setEnabled(not busy)
        self.premiere_btn.setEnabled(not busy)
        self.batch_ipk_btn.setEnabled(not busy)
        if hasattr(self, "premiere_btn"):
            self.premiere_btn.setEnabled(not busy)

    def load_settings(self) -> dict:
        if self.settings_file.exists():
            try:
                loaded = json.loads(self.settings_file.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    return loaded
            except Exception:
                pass
        return {}

    def save_settings(self):
        self.settings["projects_root"] = str(self.projects_root)
        self.settings_file.write_text(json.dumps(self.settings, ensure_ascii=False, indent=2), encoding="utf-8")

    def choose_projects_root(self):
        folder = QFileDialog.getExistingDirectory(self, "Выбрать папку для проектов", str(self.projects_root))
        if folder:
            self.projects_root = Path(folder)
            self.projects_root.mkdir(parents=True, exist_ok=True)
            self.save_settings()
            self.root_label.setText(f"Папка проектов: {self.projects_root}")
            self.refresh_projects()

    def open_settings(self):
        dialog = SettingsDialog(self.settings, self)
        if dialog.exec():
            self.settings.update(dialog.values())
            self.save_settings()

    def is_project_unpacked(self, folder: Path, meta: dict) -> bool:
        extracted = folder / "extracted"
        if extracted.exists() and any(extracted.rglob("*")):
            return True
        for p in folder.rglob("*"):
            if p.is_dir() and p.name.lower().endswith("_pc") and any(p.rglob("*")):
                return True
        return bool(meta.get("unpacked", False))

    
    def read_meta(self, folder: Path) -> dict:
        try:
            data = json.loads((folder / META_FILE).read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def write_meta(self, folder: Path, meta: dict):
        (folder / META_FILE).write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")

    def create_project(self):
        ipk, _ = QFileDialog.getOpenFileName(self, "Выбрать исходный IPK", "", "IPK files (*.ipk)")
        if not ipk:
            return
        source = Path(ipk)
        name, ok = self.ask_project_name(source.stem)
        if not ok or not name.strip():
            return
        safe_name = "".join(c for c in name.strip() if c not in '<>:"/\\|?*').strip()
        if not safe_name:
            QMessageBox.warning(self, "Имя проекта", "Введите корректное имя.")
            return
        folder = self.projects_root / safe_name
        if folder.exists():
            QMessageBox.warning(self, "Проект существует", "Папка с таким именем уже существует.")
            return

        folder.mkdir(parents=True, exist_ok=True)
        meta = {
            "name": safe_name,
            "source_ipk": str(source.resolve()),
            "unpacked": False,
            "created": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        self.write_meta(folder, meta)
        self.refresh_projects(select_folder=folder)

        if self.settings.get("unpacker"):
            self.unpack_project()

    def ask_project_name(self, default: str) -> tuple[str, bool]:
        dialog = QDialog(self)
        dialog.setWindowTitle("Имя проекта")
        layout = QVBoxLayout(dialog)
        field = QLineEdit(default)
        layout.addWidget(QLabel("Название проекта:"))
        layout.addWidget(field)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addWidget(buttons)
        accepted = dialog.exec() == QDialog.Accepted
        return field.text(), accepted



    def clear_details(self):
        self.project_title.setText("Выберите проект")
        self.status_label.setText("🔴 Проект не выбран")
        self.song_name_label.setText("Название (Title): —")
        self.song_artist_label.setText("Автор / Исполнитель (Artist): —")
        self.song_map_label.setText("Системное имя (MapName): —")
        self.song_coaches_label.setText("Танцующие (NumCoach): —")
        self.song_difficulty_label.setText("Сложность (Difficulty): —")
        self.song_sweat_label.setText("Энергичность (SweatDifficulty): —")
        self.song_version_label.setText("JDVersion: —")
        self.project_tags_label.setText("Теги: —")
        self.files_table.setRowCount(0)

    def project_root_content(self) -> Path | None:
        if not self.current_project:
            return None
        extracted = self.current_project / "extracted"
        if extracted.exists():
            pc_dirs = [p for p in extracted.rglob("*") if p.is_dir() and p.name.lower().endswith("_pc")]
            if pc_dirs:
                return pc_dirs[0]
            return extracted
        pc_dirs = [p for p in self.current_project.rglob("*") if p.is_dir() and p.name.lower().endswith("_pc")]
        if pc_dirs:
            return pc_dirs[0]
        return self.current_project

    def find_files(self) -> list[tuple[str, Path]]:
        root = self.project_root_content()
        if not root or not root.exists():
            return []
        found: list[tuple[str, Path]] = []
        for p in root.rglob("*"):
            if not p.is_file():
                continue
            lower = p.name.lower()
            kind = None
            if lower.endswith((".webm", ".mp4", ".bik", ".vp8")):
                kind = "Видео"
            elif lower.endswith((".ogg", ".wav")):
                kind = "Аудио"
            elif lower == "songdesc.tpl.ckd":
                kind = "Song Description"
            elif lower.endswith("_main_scene.isc.ckd"):
                kind = "Main Scene"
            elif lower.endswith("_musictrack.tpl.ckd"):
                kind = "Musictrack"
            elif lower.endswith("_tml_karaoke.ktape.ckd") or lower.endswith(".ktape.ckd"):
                kind = "Karaoke KTape"
            elif "audiotape" in lower and lower.endswith(".ckd"):
                kind = "Audiotape"
            if kind:
                found.append((kind, p))

        order = {
            "Видео": 0,
            "Аудио": 1,
            "Song Description": 2,
            "Karaoke KTape": 3,
            "Audiotape": 4,
            "Musictrack": 5,
            "Main Scene": 6,
        }
        return sorted(found, key=lambda x: (order.get(x[0], 99), x[1].name.lower()))

    def song_description_path(self) -> Path | None:
        for kind, path in self.find_files():
            if kind == "Song Description":
                return path
        return None

    def read_song_description(self, show_error: bool = False) -> dict | None:
        path = self.song_description_path()
        if not path or not path.exists():
            return None
        try:
            data = load_ckd_json(path)
            for component in data.get("COMPONENTS", []):
                if get_component_class(component) == "JD_SongDescTemplate":
                    return component
        except Exception as exc:
            if show_error:
                QMessageBox.warning(self, "Song Description", f"Не удалось прочитать songdesc.tpl.ckd:\n{exc}")
        return None
    
    
    @staticmethod
    def _sanitize_project_name(raw_name: str) -> str:
        return "".join(c for c in raw_name.strip() if c not in '<>:"/\\|?*').strip()

    def _create_project_record(self, ipk_path: Path, custom_name: str | None = None) -> Path | None:
        base_name = custom_name if custom_name else ipk_path.stem
        safe_name = self._sanitize_project_name(base_name)
        if not safe_name:
            return None

        folder = self.projects_root / safe_name
        if folder.exists():
            suffix = 2
            while (self.projects_root / f"{safe_name}_{suffix}").exists():
                suffix += 1
            folder = self.projects_root / f"{safe_name}_{suffix}"
            safe_name = folder.name

        folder.mkdir(parents=True, exist_ok=True)
        meta = {
            "name": safe_name,
            "source_ipk": str(ipk_path.resolve()),
            "unpacked": False,
            "created": datetime.datetime.now().isoformat(timespec="seconds"),
        }
        self.write_meta(folder, meta)
        return folder

    def batch_import_ipk_folder(self):
        if self._is_busy():
            QMessageBox.information(self, "Занято", "Дождитесь завершения текущей операции.")
            return

        folder_str = QFileDialog.getExistingDirectory(
            self, "Выбрать папку с .ipk файлами", str(self.projects_root)
        )
        if not folder_str:
            return

        src_dir = Path(folder_str)
        ipk_files = sorted(
            [p for p in src_dir.iterdir() if p.is_file() and p.suffix.lower() == ".ipk"],
            key=lambda p: p.name.lower(),
        )
        if not ipk_files:
            QMessageBox.information(self, "Нет .ipk", "В выбранной папке не найдено файлов *.ipk.")
            return

        unpacker_raw = self.settings.get("unpacker") or ""
        unpacker = Path(unpacker_raw)
        if not unpacker_raw or not unpacker.is_file():
            QMessageBox.warning(self, "Распаковщик", "Укажите корректный путь к скрипту распаковки в Настройках.")
            return

        queue: list[tuple[Path, Path]] = []
        for ipk in ipk_files:
            proj_dir = self._create_project_record(ipk)
            if proj_dir:
                queue.append((ipk, proj_dir))

        if not queue:
            return

        self.refresh_projects(select_folder=queue[0][1])
        self.append_log(f"Пакетная распаковка: найдено {len(queue)} .ipk в «{src_dir.name}».")
        self._run_batch_unpack(queue, 0, unpacker)

    def _run_batch_unpack(self, queue: list[tuple[Path, Path]], index: int, unpacker: Path):
        if index >= len(queue):
            self.refresh_projects()
            self.append_log("Пакетная распаковка всех .ipk завершена.")
            QMessageBox.information(self, "Готово", f"Обработано и распаковано проектов: {len(queue)}.")
            return

        ipk, proj_dir = queue[index]
        out_dir = proj_dir / "extracted"
        out_dir.mkdir(parents=True, exist_ok=True)
        self.append_log(f"[{index + 1}/{len(queue)}] Распаковка {ipk.name}...")

        def on_one_done(ok: bool, msg: str):
            self.append_log(f"[{index + 1}/{len(queue)}] {msg}")
            if ok:
                meta = self.read_meta(proj_dir)
                meta["unpacked"] = True
                meta["extracted_dir"] = str(out_dir)
                self.write_meta(proj_dir, meta)
            self._run_batch_unpack(queue, index + 1, unpacker)

        self._start_worker(
            [sys.executable, str(unpacker), str(ipk), str(out_dir)],
            cwd=unpacker.parent,
            on_finished=on_one_done,
        )
    
    
    @staticmethod
    def extract_jd_year(song_data: dict | None) -> str:
        if not isinstance(song_data, dict):
            return "Без года"
        raw = song_data.get("JDVersion")
        if raw is None or str(raw).strip() == "":
            return "Без года"
        text = str(raw).strip()
        match = re.search(r"(19|20)\d{2}", text)
        if match:
            return match.group(0)
        return text

    def read_song_description_for_folder(self, folder: Path) -> dict | None:
        search_roots = []
        extracted = folder / "extracted"
        if extracted.exists():
            search_roots.append(extracted)
        search_roots.append(folder)

        for root in search_roots:
            for p in root.rglob("songdesc.tpl.ckd"):
                if p.is_file():
                    try:
                        data = load_ckd_json(p)
                        for component in data.get("COMPONENTS", []):
                            if get_component_class(component) == "JD_SongDescTemplate":
                                return component
                    except Exception:
                        pass
        return None

    def get_project_tags(self, folder: Path, meta: dict | None = None) -> list[str]:
        m = meta if meta is not None else self.read_meta(folder)
        tags = m.get("tags")
        if not isinstance(tags, list):
            return []
        cleaned = []
        for t in tags:
            s = str(t).strip()
            if s and s not in cleaned:
                cleaned.append(s)
        return cleaned

    def rebuild_tag_filter(self, all_projects_info: list[dict]):
        current_filter = self.tag_filter_combo.currentText() if hasattr(self, "tag_filter_combo") else "Все теги"
        unique_tags = sorted({tag for info in all_projects_info for tag in info["tags"]}, key=str.lower)

        self.tag_filter_combo.blockSignals(True)
        self.tag_filter_combo.clear()
        self.tag_filter_combo.addItem("Все теги")
        self.tag_filter_combo.addItem("Без тегов")
        for tag in unique_tags:
            self.tag_filter_combo.addItem(tag)

        idx = self.tag_filter_combo.findText(current_filter)
        self.tag_filter_combo.setCurrentIndex(idx if idx >= 0 else 0)
        self.tag_filter_combo.blockSignals(False)

    def toggle_group_by_year(self, checked: bool):
        self.settings["group_by_jdversion"] = bool(checked)
        self.save_settings()
        self.refresh_projects()

    def refresh_projects(self, select_folder: Path | None = None):
        current_target = select_folder or self.current_project

        records = []
        for folder in sorted(self.projects_root.iterdir(), key=lambda p: p.name.lower()):
            if folder.is_dir() and (folder / META_FILE).exists():
                meta = self.read_meta(folder)
                unpacked = self.is_project_unpacked(folder, meta)
                title = str(meta.get("name") or folder.name)
                tags = self.get_project_tags(folder, meta)
                song = self.read_song_description_for_folder(folder)
                year = self.extract_jd_year(song)
                records.append({
                    "folder": folder,
                    "meta": meta,
                    "unpacked": unpacked,
                    "title": title,
                    "tags": tags,
                    "year": year,
                })

        self.rebuild_tag_filter(records)
        selected_tag_filter = self.tag_filter_combo.currentText()
        if selected_tag_filter == "Без тегов":
            filtered = [r for r in records if not r["tags"]]
        elif selected_tag_filter and selected_tag_filter != "Все теги":
            filtered = [r for r in records if selected_tag_filter in r["tags"]]
        else:
            filtered = records

        self.project_list.blockSignals(True)
        self.project_list.clear()

        target_item: QListWidgetItem | None = None

        def append_project_item(rec: dict):
            nonlocal target_item
            tag_suffix = f" [{' , '.join(rec['tags'])}]" if rec["tags"] else ""
            year_suffix = f" ({rec['year']})" if not self.group_by_year_cb.isChecked() and rec["year"] != "Без года" else ""
            label = ("🟢 " if rec["unpacked"] else "🔴 ") + rec["title"] + year_suffix + tag_suffix
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, str(rec["folder"]))
            self.project_list.addItem(item)
            if current_target and rec["folder"].resolve() == current_target.resolve():
                target_item = item

        if self.group_by_year_cb.isChecked():
            groups: dict[str, list[dict]] = {}
            for rec in filtered:
                groups.setdefault(rec["year"], []).append(rec)

            # Годы по убыванию (2025, 2024...), "Без года" в конце
            sorted_years = sorted(
                groups.keys(),
                key=lambda y: (y == "Без года", -(int(y) if y.isdigit() else 0), y.lower()),
            )
            for yr in sorted_years:
                header = QListWidgetItem(f"── {yr} ({len(groups[yr])}) ──")
                header.setFlags(Qt.NoItemFlags)
                header.setData(Qt.UserRole, None)
                font = header.font()
                font.setBold(True)
                header.setFont(font)
                self.project_list.addItem(header)
                for rec in groups[yr]:
                    append_project_item(rec)
        else:
            for rec in filtered:
                append_project_item(rec)

        self.project_list.blockSignals(False)

        if target_item is not None:
            self.project_list.setCurrentItem(target_item)
            self.current_project = Path(target_item.data(Qt.UserRole))
            self.populate_details()
        else:
            first_selectable = None
            for i in range(self.project_list.count()):
                it = self.project_list.item(i)
                if it.data(Qt.UserRole):
                    first_selectable = it
                    break
            if first_selectable is not None:
                self.project_list.setCurrentItem(first_selectable)
                self.current_project = Path(first_selectable.data(Qt.UserRole))
                self.populate_details()
            else:
                self.current_project = None
                self.clear_details()

    def on_project_selection_changed(self):
        selected_folders = []
        for it in self.project_list.selectedItems():
            raw = it.data(Qt.UserRole)
            if raw:
                selected_folders.append(Path(raw))

        if not selected_folders:
            self.current_project = None
            self.clear_details()
            return

        # Если текущий проект остался в выделении — держим его, иначе берём первый выделенный
        if self.current_project and any(p.resolve() == self.current_project.resolve() for p in selected_folders):
            self.populate_details()
        else:
            self.current_project = selected_folders[0]
            self.populate_details()

    def select_project(self, item: QListWidgetItem | None, previous=None):
        if item is None or not item.data(Qt.UserRole):
            return
        self.current_project = Path(item.data(Qt.UserRole))
        self.populate_details()

    def add_project_tag(self):
        if not self.current_project:
            QMessageBox.information(self, "Теги", "Сначала выберите проект.")
            return

        presets = ["сделано", "Не подходит", "В работе", "Проверить звук", "Готово к упаковке"]
        meta = self.read_meta(self.current_project)
        current_tags = self.get_project_tags(self.current_project, meta)
        choices = [p for p in presets if p not in current_tags] + ["Свой тег…"]

        choice, ok = QInputDialog.getItem(self, "Добавить тег", "Выберите или введите тег:", choices, 0, True)
        if not ok or not choice.strip():
            return

        tag = choice.strip()
        if tag == "Свой тег…":
            custom, ok2 = QInputDialog.getText(self, "Новый тег", "Введите название тега:")
            if not ok2 or not custom.strip():
                return
            tag = custom.strip()

        if tag not in current_tags:
            current_tags.append(tag)
            meta["tags"] = current_tags
            self.write_meta(self.current_project, meta)
            self.append_log(f"Добавлен тег «{tag}» для проекта «{meta.get('name', self.current_project.name)}»")
            self.refresh_projects(select_folder=self.current_project)

    def remove_project_tag(self):
        if not self.current_project:
            QMessageBox.information(self, "Теги", "Сначала выберите проект.")
            return

        meta = self.read_meta(self.current_project)
        current_tags = self.get_project_tags(self.current_project, meta)
        if not current_tags:
            QMessageBox.information(self, "Теги", "У этого проекта пока нет тегов.")
            return

        tag, ok = QInputDialog.getItem(self, "Убрать тег", "Выберите тег для удаления:", current_tags, 0, False)
        if not ok or not tag:
            return

        meta["tags"] = [t for t in current_tags if t != tag]
        self.write_meta(self.current_project, meta)
        self.append_log(f"Удалён тег «{tag}» у проекта «{meta.get('name', self.current_project.name)}»")
        self.refresh_projects(select_folder=self.current_project)

    def delete_selected_projects(self):
        if self._is_busy():
            QMessageBox.information(self, "Занято", "Дождитесь завершения текущей операции.")
            return

        targets: list[Path] = []
        for it in self.project_list.selectedItems():
            raw = it.data(Qt.UserRole)
            if raw:
                p = Path(raw)
                if p.exists() and all(p.resolve() != x.resolve() for x in targets):
                    targets.append(p)

        if not targets and self.current_project and self.current_project.exists():
            targets.append(self.current_project)

        if not targets:
            QMessageBox.information(self, "Удаление", "Выберите один или несколько проектов для удаления.")
            return

        names = [self.read_meta(p).get("name") or p.name for p in targets]
        if len(targets) == 1:
            msg = f"Удалить проект «{names[0]}» и все его файлы с диска?"
        else:
            preview = "\n".join(f"• {n}" for n in names[:10])
            extra = f"\n…и ещё {len(names) - 10}" if len(names) > 10 else ""
            msg = f"Удалить выбранные проекты ({len(targets)} шт.) и все их файлы с диска?\n\n{preview}{extra}"

        reply = QMessageBox.question(
            self,
            "Подтверждение удаления",
            msg,
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply != QMessageBox.Yes:
            return

        deleted_count = 0
        for folder in targets:
            try:
                if folder.resolve() == self.projects_root.resolve():
                    continue
                shutil.rmtree(folder)
                self.append_log(f"Удалён проект: {folder.name}")
                deleted_count += 1
            except Exception as exc:
                self.append_log(f"Ошибка удаления {folder.name}: {exc}")
                QMessageBox.warning(self, "Ошибка удаления", f"Не удалось удалить «{folder.name}»:\n{exc}")

        if self.current_project and not self.current_project.exists():
            self.current_project = None

        self.refresh_projects()
        if deleted_count:
            QMessageBox.information(self, "Удалено", f"Удалено проектов: {deleted_count}.")

    def add_files_to_project(self):
        if not self.current_project or self._is_busy():
            QMessageBox.information(self, "Проект не выбран", "Сначала выберите проект.")
            return

        files, _ = QFileDialog.getOpenFileNames(
            self,
            "Добавить файлы в проект",
            str(self.current_project),
            "Все поддерживаемые (*.webm *.mp4 *.bik *.ogg *.wav *.ckd *.ktape.ckd);;Все файлы (*)",
        )
        if not files:
            return

        target_dir = self.project_root_content() or (self.current_project / "extracted")
        target_dir.mkdir(parents=True, exist_ok=True)

        copied = 0
        for raw_src in files:
            src = Path(raw_src)
            if not src.is_file():
                continue
            dest = target_dir / src.name
            try:
                shutil.copy2(src, dest)
                copied += 1
                self.append_log(f"Добавлен файл: {src.name} -> {dest.relative_to(self.current_project)}")
            except Exception as exc:
                self.append_log(f"Ошибка копирования {src.name}: {exc}")

        if copied:
            meta = self.read_meta(self.current_project)
            if not meta.get("unpacked"):
                meta["unpacked"] = True
                self.write_meta(self.current_project, meta)
            self.populate_details()
            QMessageBox.information(self, "Готово", f"Добавлено файлов: {copied}.")
    
    
    @staticmethod
    def difficulty_name(value) -> str:
        try:
            num = int(value)
        except (TypeError, ValueError):
            return str(value) if value is not None else "—"
        return {1: "1 — Легко", 2: "2 — Средне", 3: "3 — Сложно", 4: "4 — Экстремально"}.get(num, f"{num}")

    @staticmethod
    def sweat_name(value) -> str:
        try:
            num = int(value)
        except (TypeError, ValueError):
            return str(value) if value is not None else "—"
        return {1: "1 — Медленная", 2: "2 — Средняя", 3: "3 — Интенсивная"}.get(num, f"{num}")

    @staticmethod
    def coaches_name(value) -> str:
        try:
            count = int(value)
            if count == 1:
                return "1 танцующий"
            return f"{count} танцующих"
        except (TypeError, ValueError):
            return str(value) if value is not None else "—"

    def update_song_info(self):
        song = self.read_song_description(show_error=False)
        if not song:
            self.song_name_label.setText("Название (Title): —")
            self.song_artist_label.setText("Автор / Исполнитель (Artist): —")
            self.song_map_label.setText("Системное имя (MapName): —")
            self.song_coaches_label.setText("Танцующие (NumCoach): —")
            self.song_difficulty_label.setText("Сложность (Difficulty): —")
            self.song_sweat_label.setText("Энергичность (SweatDifficulty): —")
            self.song_version_label.setText("JDVersion: —")
            return

        self.song_name_label.setText(f"Название (Title): {song.get('Title', '—')}")
        self.song_artist_label.setText(f"Автор / Исполнитель (Artist): {song.get('Artist', '—')}")
        self.song_map_label.setText(f"Системное имя (MapName): {song.get('MapName', '—')}")
        self.song_coaches_label.setText(f"Танцующие (NumCoach): {self.coaches_name(song.get('NumCoach'))}")
        self.song_difficulty_label.setText(f"Сложность (Difficulty): {self.difficulty_name(song.get('Difficulty'))}")
        self.song_sweat_label.setText(f"Энергичность (SweatDifficulty): {self.sweat_name(song.get('SweatDifficulty'))}")
        self.song_version_label.setText(f"JDVersion: {song.get('JDVersion', '—')}")

    def edit_song_description(self):
        if not self.current_project:
            QMessageBox.information(self, "Song Description", "Сначала выберите проект.")
            return
        path = self.song_description_path()
        song = self.read_song_description(show_error=True)
        if not path or song is None:
            QMessageBox.warning(
                self,
                "Song Description",
                "Файл songdesc.tpl.ckd не найден или не содержит JD_SongDescTemplate.",
            )
            return

        dialog = SongDescriptionDialog(str(song.get("Title", "")), str(song.get("Artist", "")), self)
        if dialog.exec() != QDialog.Accepted:
            return

        title, artist = dialog.values()
        if not title or not artist:
            QMessageBox.warning(self, "Проверка данных", "Название и исполнитель не должны быть пустыми.")
            return

        try:
            data = load_ckd_json(path)
            updated = False
            for component in data.get("COMPONENTS", []):
                if get_component_class(component) == "JD_SongDescTemplate":
                    component["Title"] = title
                    component["Artist"] = artist
                    updated = True
                    break
            if not updated:
                raise ValueError("Компонент JD_SongDescTemplate не найден.")
            save_ckd_json(path, data)
            self.update_song_info()
            self.append_log(f"Обновлён {path.name}: Title='{title}', Artist='{artist}'")
            QMessageBox.information(self, "Сохранено", "Title и Artist обновлены.")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка сохранения", str(exc))

    def populate_details(self):
        if not self.current_project:
            self.clear_details()
            return
        
        
        meta = self.read_meta(self.current_project)
        self.project_title.setText(str(meta.get("name") or self.current_project.name))
        tags = self.get_project_tags(self.current_project, meta)
        self.project_tags_label.setText("Теги: " + (", ".join(tags) if tags else "—"))
        unpacked = self.is_project_unpacked(self.current_project, meta)
        self.status_label.setText("🟢 IPK распакован" if unpacked else "🔴 IPK не распакован")
        self.update_song_info()

        self.files_table.setRowCount(0)
        for kind, path in self.find_files():
            row = self.files_table.rowCount()
            self.files_table.insertRow(row)
            self.files_table.setItem(row, 0, QTableWidgetItem(kind))

            try:
                rel = str(path.relative_to(self.current_project))
            except ValueError:
                rel = str(path)

            file_item = QTableWidgetItem(rel)
            file_item.setToolTip(str(path))
            self.files_table.setItem(row, 1, file_item)

            size_text = format_mb(path.stat().st_size) if path.exists() else "—"
            self.files_table.setItem(row, 2, QTableWidgetItem(size_text))

            actions = QWidget()
            layout = QHBoxLayout(actions)
            layout.setContentsMargins(2, 2, 2, 2)

            open_btn = QPushButton("Открыть")
            open_btn.clicked.connect(lambda checked=False, p=path: launch_file(p))
            explorer_btn = QPushButton("Проводник")
            explorer_btn.clicked.connect(lambda checked=False, p=path: open_in_explorer(p))
            layout.addWidget(open_btn)
            layout.addWidget(explorer_btn)

            if kind == "Видео":
                compress_btn = QPushButton("Сжать видео")
                compress_btn.clicked.connect(lambda checked=False, p=path: self.compress_video(p))
                layout.addWidget(compress_btn)
            if kind == "Аудио":
                replace_audio_btn = QPushButton("Заменить песню")
                replace_audio_btn.clicked.connect(lambda checked=False, p=path: self.replace_audio_track(p))
                layout.addWidget(replace_audio_btn)
            if kind == "Karaoke KTape":
                edit_btn = QPushButton("Редактор")
                edit_btn.clicked.connect(lambda checked=False, p=path: self.open_karaoke_editor(p))
                layout.addWidget(edit_btn)
            if kind == "Musictrack":
                edit_markers_btn = QPushButton("Маркеры…")
                edit_markers_btn.clicked.connect(lambda checked=False, p=path: self.open_marker_editor(p))
                layout.addWidget(edit_markers_btn)

            self.files_table.setCellWidget(row, 3, actions)
        self.files_table.resizeRowsToContents()
    
    
    def open_marker_editor(self, musictrack_path: Path):
        from musictrack_marker_editor import MusicTrackMarkerEditor

        if not hasattr(self, "_marker_editors"):
            self._marker_editors = []
        dlg = MusicTrackMarkerEditor(initial_file=musictrack_path)
        dlg.setAttribute(Qt.WA_DeleteOnClose, True)
        self._marker_editors.append(dlg)
        dlg.show()

    def replace_audio_track(self, target_audio_path: Path):
        if self._is_busy():
            QMessageBox.information(self, "Занято", "Дождитесь завершения текущей операции.")
            return
        if not target_audio_path.exists():
            QMessageBox.warning(self, "Файл не найден", str(target_audio_path))
            return

        ffmpeg_bin = str(self.settings.get("ffmpeg") or "ffmpeg").strip() or "ffmpeg"
        if Path(ffmpeg_bin).parent != Path(".") and not Path(ffmpeg_bin).is_file():
            QMessageBox.warning(self, "FFmpeg не найден", "Укажите путь к ffmpeg.exe в Настройках.")
            return
        if Path(ffmpeg_bin).parent == Path(".") and shutil.which(ffmpeg_bin) is None:
            QMessageBox.warning(self, "FFmpeg не найден", "FFmpeg не найден в PATH.")
            return

        chosen, _ = QFileDialog.getOpenFileName(
            self,
            "Выбрать новую песню для замены",
            str(self.current_project or target_audio_path.parent),
            "Аудиофайлы (*.mp3 *.wav *.ogg *.flac *.m4a *.aac);;Все файлы (*)",
        )
        if not chosen:
            return

        new_track = Path(chosen)
        final_ogg = target_audio_path.with_suffix(".ogg")
        temp_ogg = final_ogg.with_name(f"{final_ogg.stem}.__tmp_replace.ogg")
        if temp_ogg.exists():
            try:
                temp_ogg.unlink()
            except OSError:
                pass

        cmd = [
            ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(new_track),
            "-vn",
            "-c:a",
            "libvorbis",
            "-b:a",
            "128k",
            str(temp_ogg),
        ]

        old_size = target_audio_path.stat().st_size
        project_dir = self.current_project
        self.append_log(f"Замена аудио {target_audio_path.name} на {new_track.name} (OGG Vorbis 128k)...")

        def on_done(ok: bool, msg: str):
            if not ok or not temp_ogg.exists() or temp_ogg.stat().st_size == 0:
                if temp_ogg.exists():
                    try:
                        temp_ogg.unlink()
                    except OSError:
                        pass
                self.append_log(f"Ошибка замены аудио: {msg}")
                QMessageBox.critical(self, "Ошибка FFmpeg", f"Не удалось перекодировать аудио в OGG 128k.\n{msg}")
                return

            try:
                if target_audio_path.exists():
                    target_audio_path.unlink()
                if final_ogg.exists():
                    final_ogg.unlink()
                temp_ogg.rename(final_ogg)
                new_size = final_ogg.stat().st_size
                log_line = (
                    f"Аудио заменено: {final_ogg.name} (128k OGG) | "
                    f"{format_mb(old_size)} -> {format_mb(new_size)}"
                )
                self.append_log(log_line)
                if project_dir and self.current_project and project_dir.resolve() == self.current_project.resolve():
                    self.populate_details()
                QMessageBox.information(self, "Готово", log_line)
            except Exception as exc:
                QMessageBox.critical(self, "Ошибка сохранения файла", str(exc))

        self._start_worker(cmd, cwd=final_ogg.parent, on_finished=on_done)

    
    def compress_video(self, video_path: Path):
        if self._is_busy():
            QMessageBox.information(self, "Занято", "Дождитесь завершения текущей операции.")
            return
        if not video_path.exists():
            QMessageBox.warning(self, "Файл не найден", str(video_path))
            return

        ffmpeg_bin = str(self.settings.get("ffmpeg") or "ffmpeg").strip() or "ffmpeg"
        if Path(ffmpeg_bin).parent != Path(".") and not Path(ffmpeg_bin).is_file():
            QMessageBox.warning(self, "FFmpeg не найден", "Укажите правильный путь к ffmpeg.exe в Настройках.")
            return
        if Path(ffmpeg_bin).parent == Path(".") and shutil.which(ffmpeg_bin) is None:
            QMessageBox.warning(
                self,
                "FFmpeg не найден",
                "FFmpeg не найден в PATH. Установите FFmpeg или укажите путь к ffmpeg.exe в Настройках.",
            )
            return

        dialog = VideoCompressDialog(video_path, self)
        if dialog.exec() != QDialog.Accepted:
            return

        cfg = dialog.config()
        target_ext = cfg["ext"]
        vcodec = cfg["vcodec"]
        crf = cfg["crf"]
        speed_idx = cfg["speed_idx"]

        if cfg["replace"]:
            final_path = video_path.with_suffix(target_ext)
        else:
            final_path = video_path.with_name(f"{video_path.stem}_compressed{target_ext}")

        temp_output = final_path.with_name(f"{final_path.stem}.__tmp_encode{target_ext}")
        if temp_output.exists():
            try:
                temp_output.unlink()
            except OSError:
                pass

        cmd = [ffmpeg_bin, "-y", "-hide_banner", "-loglevel", "info", "-i", str(video_path), "-c:v", vcodec, "-crf", str(crf)]

        if vcodec == "libvpx-vp9":
            cpu_used = ["4", "2", "1"][speed_idx]
            cmd.extend(["-cpu-used", cpu_used, "-deadline", "good"])
        elif vcodec in ("libx265", "libx264"):
            preset = ["fast", "medium", "slow"][speed_idx]
            cmd.extend(["-preset", preset])
        elif vcodec == "libsvtav1":
            preset = ["8", "6", "4"][speed_idx]
            cmd.extend(["-preset", preset])

        cmd.extend(cfg["extra"])

        if cfg["keep_audio"]:
            # Если исходный контейнер совпадает с целевым и кодек аудио совместим, пробуем copy, иначе перекодируем
            if video_path.suffix.lower() == target_ext.lower():
                cmd.extend(["-c:a", "copy"])
            else:
                cmd.extend(["-c:a", cfg["acodec"], "-b:a", "192k"])
        else:
            cmd.append("-an")

        cmd.append(str(temp_output))

        old_size = video_path.stat().st_size
        project_dir = self.current_project
        self.append_log(f"Сжатие видео ({vcodec}, CRF={crf}): {video_path.name}...")

        def on_done(ok: bool, msg: str):
            if not ok or not temp_output.exists() or temp_output.stat().st_size == 0:
                if temp_output.exists():
                    try:
                        temp_output.unlink()
                    except OSError:
                        pass
                self.append_log(f"Ошибка сжатия: {msg}")
                QMessageBox.critical(self, "Ошибка FFmpeg", f"Не удалось сжать видео.\n{msg}")
                return

            new_size = temp_output.stat().st_size
            try:
                if cfg["replace"]:
                    if cfg["backup"]:
                        bak_path = video_path.with_suffix(video_path.suffix + ".bak")
                        if bak_path.exists():
                            bak_path.unlink()
                        video_path.rename(bak_path)
                    elif video_path != final_path and video_path.exists():
                        video_path.unlink()
                    elif final_path.exists():
                        final_path.unlink()
                    temp_output.rename(final_path)
                else:
                    if final_path.exists():
                        final_path.unlink()
                    temp_output.rename(final_path)

                saved_pct = (1 - new_size / max(1, old_size)) * 100
                summary = (
                    f"Сжатие завершено: {final_path.name}\n"
                    f"Было: {format_mb(old_size)} -> Стало: {format_mb(new_size)} ({saved_pct:+.1f}%)"
                )
                self.append_log(summary.replace("\n", " | "))
                if project_dir and self.current_project and project_dir.resolve() == self.current_project.resolve():
                    self.populate_details()
                QMessageBox.information(self, "Готово", summary)
            except Exception as exc:
                QMessageBox.critical(self, "Ошибка замены файла", str(exc))

        self._start_worker(cmd, cwd=video_path.parent, on_finished=on_done)

    def unpack_project(self):
        if not self.current_project or self._is_busy():
            return
        meta = self.read_meta(self.current_project)
        unpacker_raw = self.settings.get("unpacker") or ""
        unpacker = Path(unpacker_raw)
        if not unpacker_raw or not unpacker.is_file():
            QMessageBox.warning(self, "Распаковщик", "Укажите корректный путь к ipk_unpacker.py в Настройках.")
            return

        ipk_raw = meta.get("source_ipk") or ""
        ipk = Path(ipk_raw) if ipk_raw else Path()
        if not ipk_raw or not ipk.is_file():
            chosen, _ = QFileDialog.getOpenFileName(
                self, "Выбрать IPK для распаковки", str(self.current_project), "IPK files (*.ipk)"
            )
            if not chosen:
                return
            ipk = Path(chosen)
            meta["source_ipk"] = str(ipk.resolve())
            self.write_meta(self.current_project, meta)

        output = self.current_project / "extracted"
        output.mkdir(parents=True, exist_ok=True)
        project_dir = self.current_project

        self.append_log(f"Распаковка {ipk.name} -> {output}")

        def on_done(ok: bool, msg: str):
            self.append_log(msg)
            if ok:
                cur_meta = self.read_meta(project_dir)
                cur_meta["unpacked"] = True
                cur_meta["extracted_dir"] = str(output)
                self.write_meta(project_dir, cur_meta)
                self.refresh_projects(select_folder=project_dir)
                QMessageBox.information(self, "Готово", "IPK распакован.")
            else:
                QMessageBox.critical(self, "Ошибка распаковки", msg)

        self._start_worker(
            [sys.executable, str(unpacker), str(ipk), str(output)],
            cwd=unpacker.parent,
            on_finished=on_done,
        )

    def pack_project(self):
        if not self.current_project or self._is_busy():
            return
        packer_raw = self.settings.get("packer") or ""
        packer = Path(packer_raw)
        if not packer_raw or not packer.is_file():
            QMessageBox.warning(self, "Запаковщик", "Укажите корректный путь к ipk_packer.py в Настройках.")
            return

        content = self.project_root_content()
        if not content or not content.exists():
            QMessageBox.warning(self, "Нет распакованных файлов", "Сначала распакуйте IPK.")
            return

        default_out = str(self.current_project / f"{self.current_project.name}_custom.ipk")
        output, _ = QFileDialog.getSaveFileName(self, "Сохранить IPK", default_out, "IPK files (*.ipk)")
        if not output:
            return

        self.append_log(f"Упаковка {content} -> {output}")

        def on_done(ok: bool, msg: str):
            self.append_log(msg)
            if ok:
                QMessageBox.information(self, "Готово", f"IPK запакован:\n{output}")
            else:
                QMessageBox.critical(self, "Ошибка упаковки", msg)

        self._start_worker(
            [sys.executable, str(packer), str(content), output],
            cwd=packer.parent,
            on_finished=on_done,
        )
    
    def prepare_premiere_assets(self):
        if not self.current_project or self._is_busy():
            return

        ffmpeg_bin = str(self.settings.get("ffmpeg") or "ffmpeg").strip() or "ffmpeg"
        if Path(ffmpeg_bin).parent != Path(".") and not Path(ffmpeg_bin).is_file():
            QMessageBox.warning(self, "FFmpeg не найден", "Укажите путь к ffmpeg.exe в Настройках.")
            return
        if Path(ffmpeg_bin).parent == Path(".") and shutil.which(ffmpeg_bin) is None:
            QMessageBox.warning(self, "FFmpeg не найден", "FFmpeg не найден в PATH.")
            return

        files = self.find_files()
        musictrack = next((p for k, p in files if k == "Musictrack"), None)
        video = next((p for k, p in files if k == "Видео"), None)
        audio = next((p for k, p in files if k == "Аудио"), None)
        if not musictrack:
            p, _ = QFileDialog.getOpenFileName(
                self, "Выбрать *_musictrack.tpl.ckd", str(self.current_project), "CKD files (*.ckd);;All files (*)"
            )
            if not p:
                return
            musictrack = Path(p)

        if not video:
            p, _ = QFileDialog.getOpenFileName(
                self, "Выбрать видеофайл", str(self.current_project), "Video (*.webm *.mp4 *.bik);;All files (*)"
            )
            if not p:
                return
            video = Path(p)

        if not audio:
            p, _ = QFileDialog.getOpenFileName(
                self, "Выбрать аудиофайл", str(self.current_project), "Audio (*.ogg *.wav *.mp3);;All files (*)"
            )
            if not p:
                return
            audio = Path(p)

        # Коренная папка распакованного проекта (или сама папка проекта, если extracted нет)
        extracted_dir = self.current_project #/ "extracted_media"
        target_root = extracted_dir if extracted_dir.exists() else self.current_project
        project_dir = self.current_project

        self.append_log(f"Подготовка под Premiere Pro в: {target_root}")
        self._set_busy(True)

        from premiere_prep import prepare_for_premiere
        encoder_mode = str(self.settings.get("encoder_mode") or "cpu")

        class PremiereWorker(QThread):
            log_line = Signal(str)
            done = Signal(bool, str)

            def run(self):
              try:
                jsx_path = prepare_for_premiere(
                    ffmpeg_bin=ffmpeg_bin,
                    out_dir=target_root,
                    musictrack_path=musictrack,
                    video_path=video,
                    audio_path=audio,
                    encoder_mode=encoder_mode,
                    log_fn=self.log_line.emit,
                )
                self.done.emit(True, str(jsx_path))
              except Exception as exc:
                self.done.emit(False, str(exc))

        worker = PremiereWorker(self)
        self.active_workers.append(worker)

        def on_done(ok: bool, info: str):
         self._set_busy(False)
         if ok:
            self.append_log(f"Готово: {info}")
            if project_dir and self.current_project and project_dir.resolve() == self.current_project.resolve():
                self.populate_details()
            QMessageBox.information(
                self,
                "Готово для Premiere Pro",
                f"Файлы сконвертированы и сохранён скрипт:\n{info}\n\n"
                "В Premiere Pro 2022 отключите привязку (S) при ручной правке и запустите .jsx скрипт.",
            )
         else:
            self.append_log(f"Ошибка подготовки Premiere: {info}")
            QMessageBox.critical(self, "Ошибка", info)

        def cleanup():
         if worker in self.active_workers:
            self.active_workers.remove(worker)
         worker.deleteLater()

        worker.log_line.connect(self.append_log, Qt.QueuedConnection)
        worker.done.connect(on_done, Qt.QueuedConnection)
        worker.finished.connect(cleanup, Qt.QueuedConnection)
        worker.start()


    def open_project_folder(self):
        if self.current_project:
            open_in_explorer(self.current_project)

    def open_karaoke_editor(self, ktape: Path):
        editor_raw = self.settings.get("karaoke_editor") or ""
        editor = Path(editor_raw)
        if not editor_raw or not editor.is_file():
            QMessageBox.warning(self, "Редактор KTape", "Укажите путь к karaoke_maker.py в Настройках.")
            return

        musictrack: Path | None = None
        audio: Path | None = None
        for kind, path in self.find_files():
            if kind == "Musictrack" and musictrack is None:
                musictrack = path
            elif kind == "Аудио" and audio is None:
                audio = path

        args = [sys.executable, str(editor), str(ktape)]
        if musictrack and musictrack.exists():
            args.append(str(musictrack))
        elif audio and audio.exists():
            args.append("")

        if audio and audio.exists():
            args.append(str(audio))

        try:
            subprocess.Popen(args, cwd=str(editor.parent))
            self.append_log(f"Запущен редактор караоке для {ktape.name}")
        except Exception as exc:
            QMessageBox.critical(self, "Ошибка запуска", str(exc))


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MainWindow()
    window.show()
    sys.exit(app.exec())