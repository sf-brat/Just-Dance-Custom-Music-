import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

APP_NAME = "Just Dance Custom Project Manager"
META_FILE = ".jdcp_project.json"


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


class ScriptWorker(QThread):
    log_line = Signal(str)
    finished_job = Signal(bool, str)

    def __init__(self, cmd: list[str], cwd: Path | None = None, parent=None):
        super().__init__(parent)
        self.cmd = [str(x) for x in cmd if x is not None]
        self.cwd = str(cwd) if cwd else None

    def run(self):
        try:
            process = subprocess.Popen(
                self.cmd,
                cwd=self.cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
            )
            if process.stdout is not None:
                for line in process.stdout:
                    cleaned = line.rstrip("\r\n")
                    if cleaned:
                        self.log_line.emit(cleaned)
            rc = process.wait()
            if rc == 0:
                self.finished_job.emit(True, "Операция успешно завершена.")
            else:
                self.finished_job.emit(False, f"Скрипт завершился с кодом {rc}.")
        except Exception as exc:
            self.finished_job.emit(False, f"Ошибка запуска: {exc}")


class SettingsDialog(QDialog):
    def __init__(self, settings: dict, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Настройки")
        self.resize(540, 210)
        layout = QVBoxLayout(self)
        form = QFormLayout()

        self.unpacker = QLineEdit(str(settings.get("unpacker") or ""))
        self.packer = QLineEdit(str(settings.get("packer") or ""))
        self.karaoke_editor = QLineEdit(str(settings.get("karaoke_editor") or ""))

        form.addRow("Скрипт распаковки (.py):", self._path_row(self.unpacker, "Python scripts (*.py)"))
        form.addRow("Скрипт упаковки (.py):", self._path_row(self.packer, "Python scripts (*.py)"))
        form.addRow("Редактор KTape (.py):", self._path_row(self.karaoke_editor, "Python scripts (*.py)"))
        layout.addLayout(form)

        hint = QLabel(
            "При запуске редактора KTape передаются: путь к .ktape.ckd, "
            "а при наличии — пути к _musictrack.tpl.ckd и аудиофайлу."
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
        return {
            "unpacker": self.unpacker.text().strip(),
            "packer": self.packer.text().strip(),
            "karaoke_editor": self.karaoke_editor.text().strip(),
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


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        self.resize(1160, 760)
        self.app_dir = Path(__file__).resolve().parent
        self.settings_file = self.app_dir / "manager_settings.json"
        self.settings = self.load_settings()

        raw_root = self.settings.get("projects_root")
        self.projects_root = Path(raw_root) if raw_root else (self.app_dir / "Projects")
        self.projects_root.mkdir(parents=True, exist_ok=True)

        self.current_project: Path | None = None
        self.worker: ScriptWorker | None = None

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
        self.project_list = QListWidget()
        self.project_list.currentItemChanged.connect(self.select_project)
        left_layout.addWidget(self.project_list, 1)

        buttons = QHBoxLayout()
        new_btn = QPushButton("＋ Новый проект")
        new_btn.clicked.connect(self.create_project)
        refresh_btn = QPushButton("Обновить")
        refresh_btn.clicked.connect(self.refresh_projects)
        buttons.addWidget(new_btn)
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
        self.folder_btn = QPushButton("Открыть папку проекта")
        self.folder_btn.clicked.connect(self.open_project_folder)
        action_row.addWidget(self.unpack_btn)
        action_row.addWidget(self.pack_btn)
        action_row.addWidget(self.folder_btn)
        right_layout.addLayout(action_row)

        self.files_table = QTableWidget(0, 3)
        self.files_table.setHorizontalHeaderLabels(["Тип", "Файл", "Действия"])
        self.files_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeToContents)
        self.files_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.files_table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self.files_table.verticalHeader().setVisible(False)
        self.files_table.setEditTriggers(QTableWidget.NoEditTriggers)
        right_layout.addWidget(self.files_table, 1)

        log_group = QGroupBox("Лог выполнения")
        log_layout = QVBoxLayout(log_group)
        self.log_view = QPlainTextEdit()
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumHeight(120)
        log_layout.addWidget(self.log_view)
        right_layout.addWidget(log_group)

        splitter.addWidget(right)
        splitter.setSizes([300, 860])

        self.refresh_projects()

    def append_log(self, text: str):
        self.log_view.appendPlainText(text)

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

    def refresh_projects(self, select_folder: Path | None = None):
        current_target = select_folder or self.current_project
        self.project_list.blockSignals(True)
        self.project_list.clear()

        selected_row = -1
        for folder in sorted(self.projects_root.iterdir(), key=lambda p: p.name.lower()):
            if folder.is_dir() and (folder / META_FILE).exists():
                meta = self.read_meta(folder)
                unpacked = self.is_project_unpacked(folder, meta)
                title = str(meta.get("name") or folder.name)
                item = QListWidgetItem(("🟢 " if unpacked else "🔴 ") + title)
                item.setData(Qt.UserRole, str(folder))
                self.project_list.addItem(item)
                if current_target and folder.resolve() == current_target.resolve():
                    selected_row = self.project_list.count() - 1

        self.project_list.blockSignals(False)

        if selected_row >= 0:
            self.project_list.setCurrentRow(selected_row)
            self.current_project = Path(self.project_list.item(selected_row).data(Qt.UserRole))
            self.populate_details()
        elif self.project_list.count() > 0:
            self.project_list.setCurrentRow(0)
        else:
            self.current_project = None
            self.clear_details()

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

    def select_project(self, item: QListWidgetItem | None, previous=None):
        if item is None:
            self.current_project = None
            self.clear_details()
            return
        raw_path = item.data(Qt.UserRole)
        if not raw_path:
            self.current_project = None
            self.clear_details()
            return
        self.current_project = Path(raw_path)
        self.populate_details()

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
            if 2 <= count <= 4:
                return f"{count} танцующих"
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

            actions = QWidget()
            layout = QHBoxLayout(actions)
            layout.setContentsMargins(2, 2, 2, 2)

            open_btn = QPushButton("Открыть")
            open_btn.clicked.connect(lambda checked=False, p=path: launch_file(p))
            explorer_btn = QPushButton("Проводник")
            explorer_btn.clicked.connect(lambda checked=False, p=path: open_in_explorer(p))
            layout.addWidget(open_btn)
            layout.addWidget(explorer_btn)

            if kind == "Karaoke KTape":
                edit_btn = QPushButton("Редактор")
                edit_btn.clicked.connect(lambda checked=False, p=path: self.open_karaoke_editor(p))
                layout.addWidget(edit_btn)

            self.files_table.setCellWidget(row, 2, actions)
        self.files_table.resizeRowsToContents()

    def _set_busy(self, busy: bool):
        self.unpack_btn.setEnabled(not busy)
        self.pack_btn.setEnabled(not busy)

    def unpack_project(self):
        if not self.current_project or self.worker is not None:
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
        self._set_busy(True)

        def on_done(ok: bool, msg: str):
            self._set_busy(False)
            self.worker = None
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

        self.worker = ScriptWorker([sys.executable, str(unpacker), str(ipk), str(output)], cwd=unpacker.parent)
        self.worker.log_line.connect(self.append_log)
        self.worker.finished_job.connect(on_done)
        self.worker.start()

    def pack_project(self):
        if not self.current_project or self.worker is not None:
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
        self._set_busy(True)

        def on_done(ok: bool, msg: str):
            self._set_busy(False)
            self.worker = None
            self.append_log(msg)
            if ok:
                QMessageBox.information(self, "Готово", f"IPK запакован:\n{output}")
            else:
                QMessageBox.critical(self, "Ошибка упаковки", msg)

        self.worker = ScriptWorker([sys.executable, str(packer), str(content), output], cwd=packer.parent)
        self.worker.log_line.connect(self.append_log)
        self.worker.finished_job.connect(on_done)
        self.worker.start()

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