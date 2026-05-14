import base64
import csv
import hashlib
import io
import json
import os
import sys
import threading
import uuid
from urllib.parse import quote_plus
from urllib.request import Request, urlopen
from dataclasses import dataclass
from datetime import datetime, timezone
from hmac import compare_digest
from pathlib import Path
from typing import Any, Optional

# Application Constants
APP_NAME = "Student Life Manager"
APP_ORG = "StudentLifeManager"
DEFAULT_ACCENT = "#55b7e8"
MIN_FONT_SIZE = 12
MAX_FONT_SIZE = 22
DEFAULT_FONT_SIZE = 14
MIN_PASSWORD_LENGTH = 6
PBKDF2_ITERATIONS = 150_000
MAX_CHAT_DISPLAY = 300
NOTION_API_VERSION = "2022-06-28"
NOTION_TEXT_LIMIT = 1800

from PyQt6.QtCore import (
    QDateTime,
    QEasingCurve,
    QModelIndex,
    QObject,
    QPoint,
    QPropertyAnimation,
    QSignalBlocker,
    QSettings,
    QSortFilterProxyModel,
    QTime,
    QTimer,
    QUrl,
    Qt,
    pyqtSignal,
)
from PyQt6.QtGui import (
    QAction,
    QCloseEvent,
    QColor,
    QDesktopServices,
    QFont,
    QKeySequence,
    QShortcut,
    QStandardItem,
    QStandardItemModel,
    QTextDocument,
)
from PyQt6.QtPrintSupport import QPrinter
from PyQt6.QtWidgets import (
    QApplication,
    QCalendarWidget,
    QCheckBox,
    QComboBox,
    QColorDialog,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGraphicsDropShadowEffect,
    QGraphicsOpacityEffect,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QListWidget,
    QLineEdit,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QStackedWidget,
    QStatusBar,
    QTabWidget,
    QTableView,
    QTextEdit,
    QVBoxLayout,
    QWidget,
)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def parse_iso(dt: Optional[str]) -> Optional[datetime]:
    if not dt:
        return None
    try:
        return datetime.fromisoformat(dt)
    except ValueError:
        return None


def _scoped_key(username: str, suffix: str) -> str:
    username = (username or "").strip()
    if not username:
        return suffix
    return f"users/{username}/{suffix}"


def _clamp_int(value: int, lo: int, hi: int) -> int:
    return max(lo, min(hi, value))


def _darker(hex_color: str, factor: float) -> str:
    color = QColor(hex_color)
    if not color.isValid():
        color = QColor(DEFAULT_ACCENT)
    factor = max(0.0, min(1.0, factor))
    r = _clamp_int(int(color.red() * factor), 0, 255)
    g = _clamp_int(int(color.green() * factor), 0, 255)
    b = _clamp_int(int(color.blue() * factor), 0, 255)
    return QColor(r, g, b).name()


def _build_overrides_qss(*, accent: str, font_size_px: int) -> str:
    pressed = _darker(accent, 0.88)
    hover = _darker(accent, 0.94)
    selection = QColor(accent).lighter(175).name()
    return (
        f"QWidget {{ font-size: {font_size_px}px; }}\n"
        f"QProgressBar::chunk {{ background: {accent}; }}\n"
        f"QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border: 1px solid {accent}; }}\n"
        f"QPushButton[variant=\"primary\"] {{ background: {accent}; }}\n"
        f"QPushButton:hover[variant=\"primary\"] {{ background: {hover}; }}\n"
        f"QPushButton:pressed[variant=\"primary\"] {{ background: {pressed}; }}\n"
        f"QTableView, QListWidget, QCalendarWidget {{ selection-background-color: {selection}; }}\n"
    )


def _read_base_qss() -> str:
    qss_path = Path(__file__).with_name("style.qss")
    if qss_path.exists():
        return qss_path.read_text(encoding="utf-8")
    return ""


@dataclass(frozen=True)
class Task:
    id: str
    title: str
    details: str
    due_at: Optional[str]
    kind: str
    priority: str
    status: str
    progress: int
    created_at: str
    updated_at: str

    @staticmethod
    def new(
        *,
        title: str,
        details: str,
        due_at: Optional[str],
        kind: str,
        priority: str,
        status: str,
        progress: int,
    ) -> "Task":
        now = now_iso()
        return Task(
            id=str(uuid.uuid4()),
            title=title,
            details=details,
            due_at=due_at,
            kind=kind,
            priority=priority,
            status=status,
            progress=progress,
            created_at=now,
            updated_at=now,
        )

    def with_updates(
        self,
        *,
        title: str,
        details: str,
        due_at: Optional[str],
        kind: str,
        priority: str,
        status: str,
        progress: int,
    ) -> "Task":
        return Task(
            id=self.id,
            title=title,
            details=details,
            due_at=due_at,
            kind=kind,
            priority=priority,
            status=status,
            progress=progress,
            created_at=self.created_at,
            updated_at=now_iso(),
        )

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Task":
        task_id = str(d.get("id") or uuid.uuid4())
        title = str(d.get("title") or "").strip()
        details = str(d.get("details") or "")
        due_at = d.get("dueAt")
        due_at = str(due_at) if due_at else None
        kind = str(d.get("kind") or "homework")
        if kind not in ["homework", "project", "other"]:
            kind = "other"
        priority = str(d.get("priority") or "medium")
        status = str(d.get("status") or "todo")
        progress = d.get("progress")
        try:
            progress_int = int(progress)
        except Exception:
            progress_int = 0
        progress_int = max(0, min(100, progress_int))
        created_at = str(d.get("createdAt") or now_iso())
        updated_at = str(d.get("updatedAt") or created_at)
        return Task(
            id=task_id,
            title=title,
            details=details,
            due_at=due_at,
            kind=kind,
            priority=priority,
            status=status,
            progress=progress_int,
            created_at=created_at,
            updated_at=updated_at,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "title": self.title,
            "details": self.details,
            "dueAt": self.due_at,
            "kind": self.kind,
            "priority": self.priority,
            "status": self.status,
            "progress": self.progress,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }


@dataclass(frozen=True)
class Course:
    id: str
    code: str
    title: str
    instructor: str
    schedule: str
    created_at: str
    updated_at: str

    @staticmethod
    def new(*, code: str, title: str, instructor: str, schedule: str) -> "Course":
        now = now_iso()
        return Course(
            id=str(uuid.uuid4()),
            code=code,
            title=title,
            instructor=instructor,
            schedule=schedule,
            created_at=now,
            updated_at=now,
        )

    def with_updates(self, *, code: str, title: str, instructor: str, schedule: str) -> "Course":
        return Course(
            id=self.id,
            code=code,
            title=title,
            instructor=instructor,
            schedule=schedule,
            created_at=self.created_at,
            updated_at=now_iso(),
        )

    @staticmethod
    def from_dict(d: dict[str, Any]) -> "Course":
        course_id = str(d.get("id") or uuid.uuid4())
        code = str(d.get("code") or "").strip()
        title = str(d.get("title") or "").strip()
        instructor = str(d.get("instructor") or "").strip()
        schedule = str(d.get("schedule") or "").strip()
        created_at = str(d.get("createdAt") or now_iso())
        updated_at = str(d.get("updatedAt") or created_at)
        return Course(
            id=course_id,
            code=code,
            title=title,
            instructor=instructor,
            schedule=schedule,
            created_at=created_at,
            updated_at=updated_at,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "code": self.code,
            "title": self.title,
            "instructor": self.instructor,
            "schedule": self.schedule,
            "createdAt": self.created_at,
            "updatedAt": self.updated_at,
        }


class DataStore(QObject):
    """Central data store for the application.

    Owns all mutable application state (tasks, courses, notes, chat messages)
    and emits fine-grained signals whenever data changes so UI components can
    refresh only what they need.  Also handles JSON serialisation/deserialisation
    and tracks whether there are unsaved changes via the ``dirty`` flag.
    """

    status_message = pyqtSignal(str)
    changed = pyqtSignal()
    tasks_changed = pyqtSignal()
    courses_changed = pyqtSignal()
    notes_changed = pyqtSignal()
    chat_changed = pyqtSignal()
    path_changed = pyqtSignal(str)
    dirty_changed = pyqtSignal(bool)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._current_path: Optional[Path] = None
        self._dirty = False
        self.tasks: dict[str, Task] = {}
        self.courses: dict[str, Course] = {}
        self.notes_title: str = ""
        self.notes_text: str = ""
        self.chat_messages: list[dict[str, Any]] = []

    def current_path(self) -> Optional[Path]:
        return self._current_path

    def set_current_path(self, path: Optional[Path]) -> None:
        self._current_path = path
        self.path_changed.emit(str(path) if path else "")

    def is_dirty(self) -> bool:
        return self._dirty

    def set_dirty(self, dirty: bool) -> None:
        if self._dirty == dirty:
            return
        self._dirty = dirty
        self.dirty_changed.emit(dirty)

    def reset(self) -> None:
        self.tasks = {}
        self.courses = {}
        self.notes_title = ""
        self.notes_text = ""
        self.chat_messages = []
        self.set_current_path(None)
        self.set_dirty(False)
        self.tasks_changed.emit()
        self.courses_changed.emit()
        self.notes_changed.emit()
        self.chat_changed.emit()
        self.changed.emit()
        self.status_message.emit("New data set.")

    def upsert_task(self, task: Task) -> None:
        self.tasks[task.id] = task
        self.set_dirty(True)
        self.tasks_changed.emit()
        self.changed.emit()

    def delete_task(self, task_id: str) -> None:
        if task_id in self.tasks:
            self.tasks.pop(task_id, None)
            self.set_dirty(True)
            self.tasks_changed.emit()
            self.changed.emit()

    def upsert_course(self, course: Course) -> None:
        self.courses[course.id] = course
        self.set_dirty(True)
        self.courses_changed.emit()
        self.changed.emit()

    def delete_course(self, course_id: str) -> None:
        if course_id in self.courses:
            self.courses.pop(course_id, None)
            self.set_dirty(True)
            self.courses_changed.emit()
            self.changed.emit()

    def set_notes(self, *, title: str, text: str) -> None:
        self.notes_title = title
        self.notes_text = text
        self.set_dirty(True)
        self.notes_changed.emit()
        self.changed.emit()

    def set_notes_text(self, text: str) -> None:
        self.set_notes(title=self.notes_title, text=text)

    def add_chat_message(self, *, sender: str, text: str) -> None:
        message_text = (text or "").strip()
        if not message_text:
            return
        self.chat_messages.append(
            {
                "id": str(uuid.uuid4()),
                "sender": sender,
                "text": message_text,
                "timestamp": now_iso(),
            }
        )
        self.set_dirty(True)
        self.chat_changed.emit()
        self.changed.emit()

    def load(self, path: Path) -> None:
        raw = path.read_text(encoding="utf-8")
        data = json.loads(raw)

        tasks_raw = data.get("tasks")
        if not isinstance(tasks_raw, list):
            tasks_raw = []
        tasks: dict[str, Task] = {}
        for item in tasks_raw:
            if isinstance(item, dict):
                t = Task.from_dict(item)
                if t.title:
                    tasks[t.id] = t

        courses_raw = data.get("courses")
        if not isinstance(courses_raw, list):
            courses_raw = []
        courses: dict[str, Course] = {}
        for item in courses_raw:
            if isinstance(item, dict):
                c = Course.from_dict(item)
                if c.code and c.title:
                    courses[c.id] = c

        self.tasks = tasks
        self.courses = courses
        self.notes_title = str(data.get("notesTitle") or "")
        self.notes_text = str(data.get("notesText") or "")
        chat_raw = data.get("chatMessages")
        if isinstance(chat_raw, list):
            msgs: list[dict[str, Any]] = []
            for item in chat_raw:
                if isinstance(item, dict) and str(item.get("text") or "").strip():
                    msgs.append(
                        {
                            "id": str(item.get("id") or uuid.uuid4()),
                            "sender": str(item.get("sender") or ""),
                            "text": str(item.get("text") or ""),
                            "timestamp": str(item.get("timestamp") or now_iso()),
                        }
                    )
            self.chat_messages = msgs
        else:
            self.chat_messages = []
        self.set_current_path(path)
        self.set_dirty(False)
        self.tasks_changed.emit()
        self.courses_changed.emit()
        self.notes_changed.emit()
        self.chat_changed.emit()
        self.changed.emit()
        self.status_message.emit(f"Opened {path.name}")

    def serialize(self) -> dict[str, Any]:
        return {
            "version": 1,
            "meta": {"updatedAt": now_iso()},
            "courses": [c.to_dict() for c in self.courses.values()],
            "tasks": [t.to_dict() for t in self.tasks.values()],
            "notesTitle": self.notes_title,
            "notesText": self.notes_text,
            "chatMessages": list(self.chat_messages),
        }

    def save(self, path: Path) -> None:
        payload = self.serialize()
        path.write_text(json.dumps(payload, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        self.set_current_path(path)
        self.set_dirty(False)
        self.status_message.emit(f"Saved {path.name}")


class TaskDialog(QDialog):
    """Modal dialog for creating or editing a Task.

    Pre-populates all fields when an existing ``task`` is supplied.
    Validates that the title is non-empty before accepting.
    """

    def __init__(
        self,
        parent: QWidget,
        *,
        title: str,
        task: Optional[Task] = None,
        initial_due_at: Optional[str] = None,
        initial_kind: Optional[str] = None,
    ) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)

        self.title_input = QLineEdit()
        self.details_input = QTextEdit()
        self.details_input.setAcceptRichText(False)

        self.has_due_checkbox = QCheckBox("Has due date")
        self.due_input = QDateTimeEdit()
        self.due_input.setCalendarPopup(True)
        self.due_input.setDisplayFormat("yyyy-MM-dd HH:mm")
        self.due_input.setEnabled(False)

        self.kind_input = QComboBox()
        self.kind_input.addItems(["homework", "project", "other"])

        self.priority_input = QComboBox()
        self.priority_input.addItems(["low", "medium", "high"])

        self.status_input = QComboBox()
        self.status_input.addItems(["todo", "in_progress", "done"])

        self.progress_input = QSpinBox()
        self.progress_input.setRange(0, 100)
        self.progress_input.setSuffix("%")

        self.error_label = QLabel()
        self.error_label.setObjectName("errorLabel")
        self.error_label.setVisible(False)

        due_row = QWidget()
        due_row_layout = QHBoxLayout(due_row)
        due_row_layout.setContentsMargins(0, 0, 0, 0)
        due_row_layout.addWidget(self.has_due_checkbox)
        due_row_layout.addWidget(self.due_input, 1)

        form = QFormLayout()
        form.addRow("Title", self.title_input)
        form.addRow("Details", self.details_input)
        form.addRow("Due", due_row)
        form.addRow("Kind", self.kind_input)
        form.addRow("Priority", self.priority_input)
        form.addRow("Status", self.status_input)
        form.addRow("Progress", self.progress_input)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error_label)
        layout.addWidget(buttons)

        self.has_due_checkbox.toggled.connect(self.due_input.setEnabled)

        if task:
            self.title_input.setText(task.title)
            self.details_input.setPlainText(task.details)
            if task.due_at and parse_iso(task.due_at):
                self.has_due_checkbox.setChecked(True)
                self.due_input.setEnabled(True)
                self.due_input.setDateTime(QDateTime.fromString(task.due_at, Qt.DateFormat.ISODate))
            else:
                self.has_due_checkbox.setChecked(False)
                self.due_input.setEnabled(False)
            self.kind_input.setCurrentText(task.kind if task.kind in ["homework", "project", "other"] else "other")
            self.priority_input.setCurrentText(task.priority if task.priority in ["low", "medium", "high"] else "medium")
            self.status_input.setCurrentText(
                task.status if task.status in ["todo", "in_progress", "done"] else "todo"
            )
            self.progress_input.setValue(task.progress)
        else:
            if initial_due_at and parse_iso(initial_due_at):
                self.has_due_checkbox.setChecked(True)
                self.due_input.setEnabled(True)
                self.due_input.setDateTime(QDateTime.fromString(initial_due_at, Qt.DateFormat.ISODate))
            if initial_kind in ["homework", "project", "other"]:
                self.kind_input.setCurrentText(initial_kind)

    def values(self) -> dict[str, Any]:
        due_at: Optional[str] = None
        if self.has_due_checkbox.isChecked():
            due_at = self.due_input.dateTime().toString(Qt.DateFormat.ISODate)
        return {
            "title": self.title_input.text().strip(),
            "details": self.details_input.toPlainText().strip(),
            "due_at": due_at,
            "kind": self.kind_input.currentText(),
            "priority": self.priority_input.currentText(),
            "status": self.status_input.currentText(),
            "progress": int(self.progress_input.value()),
        }

    def _set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)

    def _on_accept(self) -> None:
        v = self.values()
        if not v["title"]:
            self._set_error("Title is required.")
            return
        self.accept()


class TasksFilterModel(QSortFilterProxyModel):
    """Proxy model that filters the tasks table by search text, status, and priority."""

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._search_text = ""
        self._status = "all"
        self._priority = "all"

    def set_search_text(self, text: str) -> None:
        self._search_text = (text or "").strip().lower()
        self.invalidateFilter()

    def set_status(self, status: str) -> None:
        self._status = status or "all"
        self.invalidateFilter()

    def set_priority(self, priority: str) -> None:
        self._priority = priority or "all"
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()
        if model is None:
            return False

        title_idx = model.index(source_row, 0, source_parent)
        kind_idx = model.index(source_row, 3, source_parent)
        status_idx = model.index(source_row, 4, source_parent)
        priority_idx = model.index(source_row, 5, source_parent)
        details_idx = model.index(source_row, 1, source_parent)
        due_idx = model.index(source_row, 2, source_parent)

        status = (model.data(status_idx) or "").strip()
        priority = (model.data(priority_idx) or "").strip()

        if self._status != "all" and status != self._status:
            return False
        if self._priority != "all" and priority != self._priority:
            return False

        if self._search_text:
            title = (model.data(title_idx) or "").lower()
            details = (model.data(details_idx) or "").lower()
            due = (model.data(due_idx) or "").lower()
            kind = (model.data(kind_idx) or "").lower()
            if (
                self._search_text not in title
                and self._search_text not in details
                and self._search_text not in due
                and self._search_text not in kind
            ):
                return False

        return True


class CourseDialog(QDialog):
    """Modal dialog for creating or editing a Course.

    Validates that both course code and title are non-empty before accepting.
    """

    def __init__(self, parent: QWidget, *, title: str, course: Optional[Course] = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)

        self.code_input = QLineEdit()
        self.title_input = QLineEdit()
        self.instructor_input = QLineEdit()
        self.schedule_input = QLineEdit()

        self.error_label = QLabel()
        self.error_label.setObjectName("errorLabel")
        self.error_label.setVisible(False)

        form = QFormLayout()
        form.addRow("Code", self.code_input)
        form.addRow("Title", self.title_input)
        form.addRow("Instructor", self.instructor_input)
        form.addRow("Schedule", self.schedule_input)

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Ok)
        buttons.accepted.connect(self._on_accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(self.error_label)
        layout.addWidget(buttons)

        if course:
            self.code_input.setText(course.code)
            self.title_input.setText(course.title)
            self.instructor_input.setText(course.instructor)
            self.schedule_input.setText(course.schedule)

    def values(self) -> dict[str, str]:
        return {
            "code": self.code_input.text().strip(),
            "title": self.title_input.text().strip(),
            "instructor": self.instructor_input.text().strip(),
            "schedule": self.schedule_input.text().strip(),
        }

    def _set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(True)

    def _on_accept(self) -> None:
        v = self.values()
        if not v["code"]:
            self._set_error("Course code is required.")
            return
        if not v["title"]:
            self._set_error("Course title is required.")
            return
        self.accept()


class AuthManager(QObject):
    """Manages user accounts and the currently logged-in session.

    Credentials are stored in ``QSettings`` as PBKDF2-HMAC-SHA256 hashes with
    a random per-user salt.  All other per-user settings are namespaced under
    ``users/<username>/`` so multiple accounts on the same machine stay isolated.
    """

    current_user_changed = pyqtSignal(str)

    def __init__(self, settings: QSettings, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.settings = settings
        self._users: dict[str, dict[str, Any]] = {}
        self._load_users()

    def current_user(self) -> str:
        v = self.settings.value("auth/currentUser")
        return v if isinstance(v, str) else ""

    def set_current_user(self, username: str) -> None:
        self.settings.setValue("auth/currentUser", username)
        self.current_user_changed.emit(username)

    def logout(self) -> None:
        self.set_current_user("")

    def _load_users(self) -> None:
        raw = self.settings.value("auth/users")
        if not isinstance(raw, str) or not raw.strip():
            self._users = {}
            return
        try:
            data = json.loads(raw)
            self._users = data if isinstance(data, dict) else {}
        except Exception:
            self._users = {}

    def _save_users(self) -> None:
        self.settings.setValue("auth/users", json.dumps(self._users, ensure_ascii=False))

    def _hash_password(self, *, password: str, salt_b64: str, iterations: int) -> str:
        salt = base64.b64decode(salt_b64.encode("utf-8"))
        dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iterations, dklen=32)
        return base64.b64encode(dk).decode("utf-8")

    def create_user(self, *, username: str, password: str) -> tuple[bool, str]:
        username = username.strip()
        if not username:
            return False, "Username is required."
        if " " in username:
            return False, "Username cannot contain spaces."
        if not username.isalnum() and not all(c.isalnum() or c in "_-" for c in username):
            return False, "Username may only contain letters, numbers, underscores, or hyphens."
        if username in self._users:
            return False, "That username is already taken."
        if len(password) < MIN_PASSWORD_LENGTH:
            return False, f"Password must be at least {MIN_PASSWORD_LENGTH} characters."

        salt = base64.b64encode(os.urandom(16)).decode("utf-8")
        iterations = PBKDF2_ITERATIONS
        pw_hash = self._hash_password(password=password, salt_b64=salt, iterations=iterations)
        self._users[username] = {"salt": salt, "hash": pw_hash, "iterations": iterations, "createdAt": now_iso()}
        self._save_users()
        self.set_current_user(username)
        return True, ""

    def verify_login(self, *, username: str, password: str) -> tuple[bool, str]:
        username = username.strip()
        if not username:
            return False, "Username is required."
        user = self._users.get(username)
        if not user:
            return False, "Invalid username or password."
        try:
            salt = str(user["salt"])
            iterations = int(user["iterations"])
            expected_hash = str(user["hash"])
        except Exception:
            return False, "Invalid username or password."

        actual_hash = self._hash_password(password=password, salt_b64=salt, iterations=iterations)
        if not compare_digest(actual_hash, expected_hash):
            return False, "Invalid username or password."
        self.set_current_user(username)
        return True, ""


class NotionClient:
    """Thin HTTP client for the Notion API.

    Only implements the two operations needed by this app:
    - ``test()``  — verify the token is valid
    - ``append_paragraph()`` — append a text block to a page
    """

    def __init__(self, *, token: str) -> None:
        self.token = token.strip()

    def _request(self, *, method: str, url: str, payload: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.token}",
            "Notion-Version": NOTION_API_VERSION,
            "Content-Type": "application/json",
        }
        data = None
        if payload is not None:
            data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(url, data=data, headers=headers, method=method)
        with urlopen(req, timeout=15) as resp:
            raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else {}

    def test(self) -> tuple[bool, str]:
        try:
            self._request(method="GET", url="https://api.notion.com/v1/users/me")
            return True, ""
        except Exception as e:
            return False, str(e)

    def append_paragraph(self, *, page_id: str, text: str) -> tuple[bool, str]:
        page_id = page_id.strip()
        if not page_id:
            return False, "Missing Notion page ID."
        cleaned = (text or "").strip()
        if not cleaned:
            return False, "Nothing to sync."
        if len(cleaned) > NOTION_TEXT_LIMIT:
            cleaned = cleaned[:NOTION_TEXT_LIMIT - 3] + "…"
        payload = {
            "children": [
                {
                    "object": "block",
                    "type": "paragraph",
                    "paragraph": {"rich_text": [{"type": "text", "text": {"content": cleaned}}]},
                }
            ]
        }
        try:
            self._request(method="PATCH", url=f"https://api.notion.com/v1/blocks/{page_id}/children", payload=payload)
            return True, ""
        except Exception as e:
            return False, str(e)


class AIClient:
    """Backend-agnostic AI client supporting Ollama (local) and OpenAI.

    Backend is selected by the ``backend`` parameter:
    - ``"ollama"``  — talks to a local Ollama server (free, no key needed).
                      Default model: ``llama3``.  Requires Ollama running on
                      http://localhost:11434.
    - ``"openai"``  — talks to the OpenAI Chat Completions API.
                      Requires a valid ``api_key``.

    Both backends expose a single ``chat(prompt)`` method that returns the
    assistant reply as a plain string, or raises on error.
    """

    OLLAMA_URL = "http://localhost:11434/api/chat"
    OPENAI_URL = "https://api.openai.com/v1/chat/completions"

    def __init__(
        self,
        *,
        backend: str = "ollama",
        api_key: str = "",
        model: str = "",
    ) -> None:
        self.backend = backend.strip().lower()
        self.api_key = api_key.strip()
        self.model = model.strip() or ("llama3" if self.backend == "ollama" else "gpt-4o-mini")

    def chat(self, prompt: str, *, system: str = "") -> str:
        """Send a prompt and return the assistant's reply text.

        Args:
            prompt: The user message.
            system: Optional system instruction prepended to the conversation.

        Returns:
            The assistant reply as a plain string.

        Raises:
            RuntimeError: If the request fails or the backend is unknown.
        """
        if self.backend == "ollama":
            return self._ollama_chat(prompt, system=system)
        if self.backend == "openai":
            return self._openai_chat(prompt, system=system)
        raise RuntimeError(f"Unknown AI backend: {self.backend!r}")

    def _build_messages(self, prompt: str, system: str) -> list[dict[str, str]]:
        msgs: list[dict[str, str]] = []
        if system:
            msgs.append({"role": "system", "content": system})
        msgs.append({"role": "user", "content": prompt})
        return msgs

    def _ollama_chat(self, prompt: str, *, system: str) -> str:
        payload = {
            "model": self.model,
            "messages": self._build_messages(prompt, system),
            "stream": False,
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(self.OLLAMA_URL, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        try:
            with urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
            result = json.loads(raw)
            return str(result["message"]["content"]).strip()
        except Exception as exc:
            raise RuntimeError(
                f"Ollama error: {exc}\n\n"
                "Make sure Ollama is running: https://ollama.com"
            ) from exc

    def _openai_chat(self, prompt: str, *, system: str) -> str:
        if not self.api_key:
            raise RuntimeError("OpenAI API key is not set. Add it in Settings → AI.")
        payload = {
            "model": self.model,
            "messages": self._build_messages(prompt, system),
        }
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        req = Request(self.OPENAI_URL, data=data, method="POST")
        req.add_header("Content-Type", "application/json")
        req.add_header("Authorization", f"Bearer {self.api_key}")
        try:
            with urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
            result = json.loads(raw)
            return str(result["choices"][0]["message"]["content"]).strip()
        except Exception as exc:
            raise RuntimeError(f"OpenAI error: {exc}") from exc

    def test(self) -> tuple[bool, str]:
        """Quick connectivity test. Returns (ok, error_message)."""
        try:
            reply = self.chat("Reply with exactly: OK")
            return True, reply
        except RuntimeError as exc:
            return False, str(exc)


class SettingsDialog(QDialog):
    settings_saved = pyqtSignal()

    def __init__(self, parent: QWidget, *, settings: QSettings, username: str) -> None:
        super().__init__(parent)
        self.settings = settings
        self.username = username
        self.setWindowTitle("Settings")
        self.setModal(True)

        self.tabs = QTabWidget()

        appearance = QWidget()
        appearance_form = QFormLayout(appearance)

        self.accent_preview = QLineEdit()
        self.accent_preview.setReadOnly(True)
        self.pick_accent_btn = QPushButton("Choose…")
        self.pick_accent_btn.setProperty("variant", "secondary")
        accent_row = QWidget()
        accent_row_layout = QHBoxLayout(accent_row)
        accent_row_layout.setContentsMargins(0, 0, 0, 0)
        accent_row_layout.addWidget(self.accent_preview, 1)
        accent_row_layout.addWidget(self.pick_accent_btn)

        self.font_size = QSpinBox()
        self.font_size.setRange(MIN_FONT_SIZE, MAX_FONT_SIZE)

        appearance_form.addRow("Accent color", accent_row)
        appearance_form.addRow("Font size", self.font_size)

        main_page = QWidget()
        main_form = QFormLayout(main_page)
        self.show_schedule = QCheckBox("Show My Class Schedule")
        self.show_calendar = QCheckBox("Show Calendar")
        self.show_browser = QCheckBox("Show Search / Web Browser")
        self.show_notes = QCheckBox("Show Notes preview on Main page")
        self.show_chat = QCheckBox("Show Conversations preview on Main page")
        main_form.addRow(self.show_schedule)
        main_form.addRow(self.show_calendar)
        main_form.addRow(self.show_browser)
        main_form.addRow(self.show_notes)
        main_form.addRow(self.show_chat)

        notion = QWidget()
        notion_form = QFormLayout(notion)
        self.notion_token = QLineEdit()
        self.notion_token.setEchoMode(QLineEdit.EchoMode.Password)
        self.notion_page_id = QLineEdit()
        self.notion_test_btn = QPushButton("Test Connection")
        self.notion_test_btn.setProperty("variant", "secondary")
        notion_form.addRow("Notion token", self.notion_token)
        notion_form.addRow("Notion page ID", self.notion_page_id)
        notion_form.addRow("", self.notion_test_btn)

        self.tabs.addTab(appearance, "Appearance")
        self.tabs.addTab(main_page, "Main Page")
        self.tabs.addTab(notion, "Notion")

        # ── AI tab ────────────────────────────────────────────────────────────
        ai_tab = QWidget()
        ai_form = QFormLayout(ai_tab)

        self.ai_backend = QComboBox()
        self.ai_backend.addItems(["ollama", "openai"])

        self.ai_model = QLineEdit()
        self.ai_model.setPlaceholderText("llama3  /  gpt-4o-mini")

        self.ai_api_key = QLineEdit()
        self.ai_api_key.setEchoMode(QLineEdit.EchoMode.Password)
        self.ai_api_key.setPlaceholderText("OpenAI key (sk-…) — leave blank for Ollama")

        self.ai_test_btn = QPushButton("Test Connection")
        self.ai_test_btn.setProperty("variant", "secondary")

        ai_help = QLabel(
            "Ollama: install from ollama.com, run  ollama pull llama3\n"
            "OpenAI: paste your sk-… key above and choose openai."
        )
        ai_help.setObjectName("mainSubtitle")
        ai_help.setWordWrap(True)

        ai_form.addRow("Backend", self.ai_backend)
        ai_form.addRow("Model", self.ai_model)
        ai_form.addRow("API Key", self.ai_api_key)
        ai_form.addRow("", self.ai_test_btn)
        ai_form.addRow(ai_help)

        self.tabs.addTab(ai_tab, "AI")

        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel | QDialogButtonBox.StandardButton.Save)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self.tabs)
        layout.addWidget(buttons)

        self.pick_accent_btn.clicked.connect(self._pick_accent)
        self.notion_test_btn.clicked.connect(self._test_notion)
        self.ai_test_btn.clicked.connect(self._test_ai)

        self._load()

    def _key(self, suffix: str) -> str:
        return _scoped_key(self.username, suffix)

    def _load(self) -> None:
        accent = self.settings.value(self._key("ui/accent"))
        if not isinstance(accent, str) or not accent.strip():
            accent = DEFAULT_ACCENT
        self.accent_preview.setText(accent)

        font_size = self.settings.value(self._key("ui/fontSize"))
        try:
            fs = int(font_size)
        except Exception:
            fs = DEFAULT_FONT_SIZE
        self.font_size.setValue(_clamp_int(fs, MIN_FONT_SIZE, MAX_FONT_SIZE))

        def _get_bool(key: str, default: bool) -> bool:
            v = self.settings.value(self._key(key))
            if isinstance(v, bool):
                return v
            if isinstance(v, str):
                return v.lower() in ["1", "true", "yes", "on"]
            if isinstance(v, int):
                return v != 0
            return default

        self.show_schedule.setChecked(_get_bool("ui/main/showSchedule", True))
        self.show_calendar.setChecked(_get_bool("ui/main/showCalendar", True))
        self.show_browser.setChecked(_get_bool("ui/main/showBrowser", True))
        self.show_notes.setChecked(_get_bool("ui/main/showNotes", True))
        self.show_chat.setChecked(_get_bool("ui/main/showChat", True))

        token = self.settings.value(self._key("notion/token"))
        self.notion_token.setText(token if isinstance(token, str) else "")
        page_id = self.settings.value(self._key("notion/pageId"))
        self.notion_page_id.setText(page_id if isinstance(page_id, str) else "")

        ai_backend = self.settings.value(self._key("ai/backend"))
        self.ai_backend.setCurrentText(ai_backend if isinstance(ai_backend, str) and ai_backend else "ollama")
        ai_model = self.settings.value(self._key("ai/model"))
        self.ai_model.setText(ai_model if isinstance(ai_model, str) else "")
        ai_key = self.settings.value(self._key("ai/apiKey"))
        self.ai_api_key.setText(ai_key if isinstance(ai_key, str) else "")

    def _pick_accent(self) -> None:
        current = QColor(self.accent_preview.text().strip() or DEFAULT_ACCENT)
        picked = QColorDialog.getColor(current, self, "Choose accent color")
        if picked.isValid():
            self.accent_preview.setText(picked.name())

    def _test_notion(self) -> None:
        token = self.notion_token.text().strip()
        if not token:
            QMessageBox.information(self, "Notion", "Enter a token first.")
            return
        ok, msg = NotionClient(token=token).test()
        if ok:
            QMessageBox.information(self, "Notion", "Connection OK.")
        else:
            QMessageBox.critical(self, "Notion", msg)

    def _test_ai(self) -> None:
        """Test the configured AI backend and show the result."""
        backend = self.ai_backend.currentText()
        model   = self.ai_model.text().strip()
        api_key = self.ai_api_key.text().strip()
        client  = AIClient(backend=backend, api_key=api_key, model=model)
        self.ai_test_btn.setEnabled(False)
        self.ai_test_btn.setText("Testing…")

        def _worker() -> None:
            ok, msg = client.test()
            def _done() -> None:
                self.ai_test_btn.setEnabled(True)
                self.ai_test_btn.setText("Test Connection")
                if ok:
                    QMessageBox.information(self, "AI", f"Connection OK.\nModel replied: {msg}")
                else:
                    QMessageBox.critical(self, "AI", msg)
            QTimer.singleShot(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    def _save(self) -> None:
        self.settings.setValue(self._key("ui/accent"), self.accent_preview.text().strip() or DEFAULT_ACCENT)
        self.settings.setValue(self._key("ui/fontSize"), int(self.font_size.value()))
        self.settings.setValue(self._key("ui/main/showSchedule"), bool(self.show_schedule.isChecked()))
        self.settings.setValue(self._key("ui/main/showCalendar"), bool(self.show_calendar.isChecked()))
        self.settings.setValue(self._key("ui/main/showBrowser"), bool(self.show_browser.isChecked()))
        self.settings.setValue(self._key("ui/main/showNotes"), bool(self.show_notes.isChecked()))
        self.settings.setValue(self._key("ui/main/showChat"), bool(self.show_chat.isChecked()))
        self.settings.setValue(self._key("notion/token"), self.notion_token.text().strip())
        self.settings.setValue(self._key("notion/pageId"), self.notion_page_id.text().strip())
        self.settings.setValue(self._key("ai/backend"), self.ai_backend.currentText())
        self.settings.setValue(self._key("ai/model"), self.ai_model.text().strip())
        self.settings.setValue(self._key("ai/apiKey"), self.ai_api_key.text().strip())
        self.settings_saved.emit()
        self.accept()


class WelcomeTourDialog(QDialog):
    """Step-by-step first-run tutorial dialog.

    Walks new users through every major feature of the app.
    Completion is stored per-user in QSettings so the tour only
    auto-launches once.  It can be re-opened any time from Help → Tour.
    """

    # Each step: (emoji_icon, title, description, nav_hint)
    STEPS: list[tuple[str, str, str, str]] = [
        (
            "👋",
            "Welcome to Student Life Manager",
            "This quick tour will show you everything the app can do.\n"
            "Use the arrows below to move between steps, or click Skip to jump straight in.",
            "",
        ),
        (
            "🏠",
            "Main Dashboard",
            "The Main page gives you a bird's-eye view of your day:\n"
            "• Your class schedule\n"
            "• A calendar with tasks pinned to dates\n"
            "• Overall completion progress\n"
            "• Quick previews of your Notes and Conversations\n\n"
            "Use the web search bar at the top to look things up without leaving the app.",
            "Go to Main  →  Ctrl+1",
        ),
        (
            "✅",
            "Task Manager",
            "Add, edit, and delete tasks on the Tasks page.\n\n"
            "Each task has a title, details, due date, kind (homework / project / other), "
            "priority (low / medium / high), status, and a progress percentage.\n\n"
            "Use the search bar and filters to find tasks instantly.\n"
            "Export your task list to CSV any time with the Export CSV button.",
            "Go to Tasks  →  Ctrl+2",
        ),
        (
            "📚",
            "Course Planner",
            "Register all your courses on the Courses page.\n\n"
            "Each course stores a code, title, instructor name, and schedule.\n"
            "Your courses automatically appear in the Main dashboard schedule panel.",
            "Go to Courses  →  Ctrl+3",
        ),
        (
            "📝",
            "Notes",
            "Write and save notes on the Notes page.\n\n"
            "• Save notes locally (they're part of your JSON data file)\n"
            "• Export any note as a PDF\n"
            "• Sync notes to a Notion page (configure token in Settings → Notion)\n\n"
            "Press Ctrl+S to save without clicking the button.",
            "Go to Notes  →  Ctrl+4",
        ),
        (
            "💬",
            "Class Conversations",
            "The Conversations page is a simple message log.\n\n"
            "Type messages and they're saved with your username and a timestamp. "
            "Great for keeping a record of class discussions or study-group notes.",
            "Go to Conversations  →  Ctrl+5",
        ),
        (
            "📊",
            "Tracker",
            "The Tracker page gives you visual charts of your task data:\n\n"
            "• Tasks by Status  (todo / in progress / done)\n"
            "• Tasks by Priority  (low / medium / high)\n"
            "• Tasks by Kind  (homework / project / other)\n"
            "• Overall completion progress bar\n\n"
            "Charts update live as you add or complete tasks.",
            "Go to Tracker  →  Ctrl+6",
        ),
        (
            "⏱",
            "Focus Timer (Pomodoro)",
            "The Focus Timer helps you study in focused sprints.\n\n"
            "• Default: 25-minute work session, 5-minute break\n"
            "• Adjust durations with the spinboxes\n"
            "• Skip or reset any phase\n"
            "• Tracks how many sessions you've completed\n\n"
            "Press Space to start / pause without touching the mouse.",
            "Go to Focus Timer  →  Ctrl+7",
        ),
        (
            "🤖",
            "AI Assistant",
            "The AI Assistant connects to Ollama (local, free) or OpenAI.\n\n"
            "• Priority Suggester — analyses your tasks and deadlines, "
            "then recommends what to tackle first\n"
            "• Schedule Optimizer — builds a personalised weekly study plan\n"
            "• Free Chat — ask anything about your studies\n\n"
            "Configure the backend in Settings → AI.",
            "Go to AI Assistant  →  Ctrl+8",
        ),
        (
            "⚙️",
            "Settings & Personalisation",
            "Open Settings from File → Settings… (Ctrl+,) to:\n\n"
            "• Change the accent colour and font size\n"
            "• Toggle dashboard panels on/off\n"
            "• Connect Notion for note syncing\n"
            "• Configure the AI backend (Ollama or OpenAI)\n\n"
            "All settings are saved per user account.",
            "File → Settings…  (Ctrl+,)",
        ),
        (
            "🎉",
            "You're all set!",
            "That's everything.  Here are a few tips to get started:\n\n"
            "1. Create your first course on the Courses page\n"
            "2. Add a task and set a due date\n"
            "3. Save your data with File → Save (Ctrl+S)\n"
            "4. Come back to this tour any time from Help → Tour\n\n"
            "Good luck with your studies! 🚀",
            "",
        ),
    ]

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Welcome Tour")
        self.setModal(True)
        self.setMinimumWidth(520)
        self.setMinimumHeight(420)

        self._step = 0
        total = len(self.STEPS)

        # ── Progress dots ─────────────────────────────────────────────────────
        self._dots_layout = QHBoxLayout()
        self._dots_layout.setSpacing(6)
        self._dots_layout.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._dot_labels: list[QLabel] = []
        for _ in range(total):
            dot = QLabel("●")
            dot.setObjectName("tourDotInactive")
            self._dots_layout.addWidget(dot)
            self._dot_labels.append(dot)

        # ── Content area ──────────────────────────────────────────────────────
        self._icon_label = QLabel()
        self._icon_label.setObjectName("tourIcon")
        self._icon_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self._title_label = QLabel()
        self._title_label.setObjectName("tourTitle")
        self._title_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._title_label.setWordWrap(True)

        self._desc_label = QLabel()
        self._desc_label.setObjectName("tourDesc")
        self._desc_label.setWordWrap(True)
        self._desc_label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)

        self._hint_label = QLabel()
        self._hint_label.setObjectName("tourHint")
        self._hint_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        content_card = QFrame()
        content_card.setObjectName("tourCard")
        card_layout = QVBoxLayout(content_card)
        card_layout.setContentsMargins(32, 28, 32, 20)
        card_layout.setSpacing(14)
        card_layout.addWidget(self._icon_label)
        card_layout.addWidget(self._title_label)
        card_layout.addWidget(self._desc_label, 1)
        card_layout.addWidget(self._hint_label)

        # ── Buttons ───────────────────────────────────────────────────────────
        self._prev_btn = QPushButton("← Back")
        self._prev_btn.setProperty("variant", "secondary")
        self._prev_btn.setFixedHeight(40)

        self._next_btn = QPushButton("Next →")
        self._next_btn.setProperty("variant", "primary")
        self._next_btn.setFixedHeight(40)
        self._next_btn.setFixedWidth(130)

        self._skip_btn = QPushButton("Skip Tour")
        self._skip_btn.setProperty("variant", "link")

        step_label_wrap = QHBoxLayout()
        step_label_wrap.addLayout(self._dots_layout)

        btn_row = QHBoxLayout()
        btn_row.addWidget(self._skip_btn)
        btn_row.addStretch(1)
        btn_row.addWidget(self._prev_btn)
        btn_row.addWidget(self._next_btn)

        root = QVBoxLayout(self)
        root.setContentsMargins(20, 20, 20, 16)
        root.setSpacing(12)
        root.addLayout(step_label_wrap)
        root.addWidget(content_card, 1)
        root.addLayout(btn_row)

        self._prev_btn.clicked.connect(self._go_prev)
        self._next_btn.clicked.connect(self._go_next)
        self._skip_btn.clicked.connect(self.accept)

        self._render_step()

    # ── Helpers ───────────────────────────────────────────────────────────────

    def _render_step(self) -> None:
        """Update all widgets to reflect the current step."""
        icon, title, desc, hint = self.STEPS[self._step]
        total = len(self.STEPS)

        self._icon_label.setText(icon)
        self._title_label.setText(title)
        self._desc_label.setText(desc)
        self._hint_label.setText(hint)
        self._hint_label.setVisible(bool(hint))

        # Progress dots
        for i, dot in enumerate(self._dot_labels):
            dot.setObjectName("tourDotActive" if i == self._step else "tourDotInactive")
            # Force style refresh
            dot.style().unpolish(dot)
            dot.style().polish(dot)

        self._prev_btn.setEnabled(self._step > 0)

        is_last = self._step == total - 1
        self._next_btn.setText("Finish 🎉" if is_last else "Next →")
        self._skip_btn.setVisible(not is_last)

    def _go_next(self) -> None:
        if self._step < len(self.STEPS) - 1:
            self._step += 1
            self._render_step()
        else:
            self.accept()

    def _go_prev(self) -> None:
        if self._step > 0:
            self._step -= 1
            self._render_step()


class LoginPage(QWidget):
    logged_in = pyqtSignal(str)
    signup_requested = pyqtSignal()
    back_requested = pyqtSignal()

    def __init__(self, auth: AuthManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.auth = auth
        self.setObjectName("auth")

        title = QLabel("Log in")
        title.setObjectName("authTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("Username")

        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Password")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)

        self.error_label = QLabel()
        self.error_label.setObjectName("errorLabel")
        self.error_label.setVisible(False)

        login_btn = QPushButton("Log in")
        login_btn.setProperty("variant", "primary")
        login_btn.setFixedHeight(46)

        signup_btn = QPushButton("Create an account")
        signup_btn.setProperty("variant", "link")

        back_btn = QPushButton("Back")
        back_btn.setProperty("variant", "secondary")
        back_btn.setFixedHeight(40)

        card = QFrame()
        card.setObjectName("authCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(40, 34, 40, 28)
        card_layout.setSpacing(14)
        card_layout.addWidget(title)
        card_layout.addWidget(self.username_input)
        card_layout.addWidget(self.password_input)
        card_layout.addWidget(self.error_label)
        card_layout.addWidget(login_btn)
        card_layout.addWidget(signup_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        card_layout.addSpacing(6)
        card_layout.addWidget(back_btn)

        root = QVBoxLayout(self)
        root.addStretch(1)
        root.addWidget(card, alignment=Qt.AlignmentFlag.AlignHCenter)
        root.addStretch(1)

        login_btn.clicked.connect(self._on_login)
        signup_btn.clicked.connect(self.signup_requested.emit)
        back_btn.clicked.connect(self.back_requested.emit)
        self.password_input.returnPressed.connect(self._on_login)

    def _set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))

    def _on_login(self) -> None:
        ok, msg = self.auth.verify_login(username=self.username_input.text(), password=self.password_input.text())
        if not ok:
            self._set_error(msg)
            return
        self._set_error("")
        self.logged_in.emit(self.auth.current_user())


class SignupPage(QWidget):
    signed_up = pyqtSignal(str)
    login_requested = pyqtSignal()
    back_requested = pyqtSignal()

    def __init__(self, auth: AuthManager, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.auth = auth
        self.setObjectName("auth")

        title = QLabel("Sign up")
        title.setObjectName("authTitle")
        title.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self.username_input = QLineEdit()
        self.username_input.setPlaceholderText("Username")

        self.password_input = QLineEdit()
        self.password_input.setPlaceholderText("Password (min 6 chars)")
        self.password_input.setEchoMode(QLineEdit.EchoMode.Password)

        self.confirm_input = QLineEdit()
        self.confirm_input.setPlaceholderText("Confirm password")
        self.confirm_input.setEchoMode(QLineEdit.EchoMode.Password)

        self.error_label = QLabel()
        self.error_label.setObjectName("errorLabel")
        self.error_label.setVisible(False)

        signup_btn = QPushButton("Create account")
        signup_btn.setProperty("variant", "primary")
        signup_btn.setFixedHeight(46)

        login_btn = QPushButton("I already have an account")
        login_btn.setProperty("variant", "link")

        back_btn = QPushButton("Back")
        back_btn.setProperty("variant", "secondary")
        back_btn.setFixedHeight(40)

        card = QFrame()
        card.setObjectName("authCard")
        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(40, 34, 40, 28)
        card_layout.setSpacing(14)
        card_layout.addWidget(title)
        card_layout.addWidget(self.username_input)
        card_layout.addWidget(self.password_input)
        card_layout.addWidget(self.confirm_input)
        card_layout.addWidget(self.error_label)
        card_layout.addWidget(signup_btn)
        card_layout.addWidget(login_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        card_layout.addSpacing(6)
        card_layout.addWidget(back_btn)

        root = QVBoxLayout(self)
        root.addStretch(1)
        root.addWidget(card, alignment=Qt.AlignmentFlag.AlignHCenter)
        root.addStretch(1)

        signup_btn.clicked.connect(self._on_signup)
        login_btn.clicked.connect(self.login_requested.emit)
        back_btn.clicked.connect(self.back_requested.emit)
        self.confirm_input.returnPressed.connect(self._on_signup)

    def _set_error(self, message: str) -> None:
        self.error_label.setText(message)
        self.error_label.setVisible(bool(message))

    def _on_signup(self) -> None:
        if self.password_input.text() != self.confirm_input.text():
            self._set_error("Passwords do not match.")
            return
        ok, msg = self.auth.create_user(username=self.username_input.text(), password=self.password_input.text())
        if not ok:
            self._set_error(msg)
            return
        self._set_error("")
        self.signed_up.emit(self.auth.current_user())


class WelcomePage(QWidget):
    login_requested = pyqtSignal()
    signup_requested = pyqtSignal()

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self.setObjectName("welcome")
        self.setAutoFillBackground(True)

        monitor = QFrame()
        monitor.setObjectName("monitor")

        inner = QFrame(monitor)
        inner.setObjectName("inner")

        hello = QLabel("Hello Dear")
        hello.setObjectName("helloLabel")
        hello.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        welcome = QLabel("Welcome to your   student life manager!")
        welcome.setObjectName("welcomeLabel")
        welcome.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        login_btn = QPushButton("Log in")
        login_btn.setFixedSize(190, 54)
        login_btn.setProperty("variant", "primary")

        signup_btn = QPushButton("Sign up")
        signup_btn.setFixedSize(190, 54)
        signup_btn.setProperty("variant", "primary")

        get_started = QLabel("Get Started!")
        get_started.setObjectName("getStartedLabel")
        get_started.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        inner_layout = QVBoxLayout(inner)
        inner_layout.setContentsMargins(70, 40, 70, 36)
        inner_layout.setSpacing(18)
        inner_layout.addWidget(hello)
        inner_layout.addWidget(welcome)
        inner_layout.addSpacing(8)
        inner_layout.addWidget(login_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        inner_layout.addWidget(signup_btn, alignment=Qt.AlignmentFlag.AlignHCenter)
        inner_layout.addSpacing(4)
        inner_layout.addWidget(get_started)

        monitor_layout = QVBoxLayout(monitor)
        monitor_layout.setContentsMargins(40, 36, 40, 36)
        monitor_layout.addWidget(inner)

        stand = QFrame()
        stand.setObjectName("stand")
        stand.setFixedSize(260, 44)

        root = QVBoxLayout(self)
        root.addStretch(1)
        root.addWidget(monitor, alignment=Qt.AlignmentFlag.AlignHCenter)
        root.addSpacing(14)
        root.addWidget(stand, alignment=Qt.AlignmentFlag.AlignHCenter)
        root.addStretch(1)

        login_btn.clicked.connect(self.login_requested.emit)
        signup_btn.clicked.connect(self.signup_requested.emit)


class MainPage(QWidget):
    status_message = pyqtSignal(str)
    logout_requested = pyqtSignal()
    open_notes_requested = pyqtSignal()
    open_chat_requested = pyqtSignal()

    def __init__(self, store: DataStore, auth: "AuthManager", settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.auth = auth
        self.settings = settings

        self._last_chat_len = 0

        self.top_bar = QFrame()
        self.top_bar.setObjectName("mainTopBar")
        self.top_bar.setAutoFillBackground(True)

        self.title_label = QLabel("Student Life Manager")
        self.title_label.setObjectName("mainTitle")
        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("mainSubtitle")

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        title_col.addWidget(self.title_label)
        title_col.addWidget(self.subtitle_label)

        self.browser_group = QFrame()
        self.browser_group.setObjectName("browserBar")
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search the web…")
        self.search_btn = QPushButton("Search")
        self.search_btn.setProperty("variant", "secondary")
        browser_row = QHBoxLayout(self.browser_group)
        browser_row.setContentsMargins(0, 0, 0, 0)
        browser_row.setSpacing(8)
        browser_row.addWidget(self.search_input, 1)
        browser_row.addWidget(self.search_btn)

        self.user_label = QLabel()
        self.user_label.setObjectName("userLabel")
        self.logout_btn = QPushButton("Log out")
        self.logout_btn.setProperty("variant", "danger")
        self.logout_btn.setFixedHeight(36)

        top_layout = QHBoxLayout(self.top_bar)
        top_layout.setContentsMargins(16, 14, 16, 14)
        top_layout.setSpacing(12)
        title_wrap = QWidget()
        title_wrap.setLayout(title_col)
        top_layout.addWidget(title_wrap, 0)
        top_layout.addStretch(1)
        top_layout.addWidget(self.browser_group, 2)
        top_layout.addSpacing(8)
        top_layout.addWidget(self.user_label, 0)
        top_layout.addWidget(self.logout_btn, 0)

        self.schedule_group = QFrame()
        self.schedule_group.setObjectName("panelSchedule")
        self._style_card(self.schedule_group)
        schedule_title = QLabel("My Class Schedule")
        schedule_title.setObjectName("cardTitle")
        self.schedule_model = QStandardItemModel(0, 3, self)
        self.schedule_model.setHorizontalHeaderLabels(["Code", "Title", "Schedule"])
        self.schedule_table = QTableView()
        self.schedule_table.setModel(self.schedule_model)
        self.schedule_table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.schedule_table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.schedule_table.setAlternatingRowColors(True)
        self.schedule_table.horizontalHeader().setStretchLastSection(True)
        self.schedule_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.schedule_table.verticalHeader().setVisible(False)
        self.schedule_table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)
        schedule_layout = QVBoxLayout(self.schedule_group)
        schedule_layout.setContentsMargins(14, 12, 14, 14)
        schedule_layout.setSpacing(10)
        schedule_layout.addWidget(schedule_title)
        schedule_layout.addWidget(self.schedule_table, 1)

        self.calendar_group = QFrame()
        self.calendar_group.setObjectName("panelCalendar")
        self._style_card(self.calendar_group)
        calendar_title = QLabel("Calendar")
        calendar_title.setObjectName("cardTitle")
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(True)

        self.completion = QProgressBar()
        self.completion.setRange(0, 100)

        self.projects_list = QListWidget()
        self.homeworks_list = QListWidget()
        self.projects_add_btn = QPushButton("Add Project")
        self.homeworks_add_btn = QPushButton("Add Homework")

        projects_tab = QWidget()
        projects_layout = QVBoxLayout(projects_tab)
        projects_layout.addWidget(self.projects_list, 1)
        projects_layout.addWidget(self.projects_add_btn)

        homeworks_tab = QWidget()
        homeworks_layout = QVBoxLayout(homeworks_tab)
        homeworks_layout.addWidget(self.homeworks_list, 1)
        homeworks_layout.addWidget(self.homeworks_add_btn)

        self.calendar_tabs = QTabWidget()
        self.calendar_tabs.addTab(projects_tab, "My Projects")
        self.calendar_tabs.addTab(homeworks_tab, "My Homeworks")

        calendar_layout = QVBoxLayout(self.calendar_group)
        calendar_layout.setContentsMargins(14, 12, 14, 14)
        calendar_layout.setSpacing(10)
        calendar_layout.addWidget(calendar_title)
        calendar_layout.addWidget(self.calendar)
        calendar_layout.addWidget(QLabel("Overall Completion"))
        calendar_layout.addWidget(self.completion)
        calendar_layout.addWidget(self.calendar_tabs, 1)

        self.notes_preview_group = QFrame()
        self.notes_preview_group.setObjectName("panelNotes")
        self._style_card(self.notes_preview_group)
        notes_title = QLabel("My Notes")
        notes_title.setObjectName("cardTitle")
        self.notes_preview = QLabel()
        self.notes_preview.setObjectName("notesPreview")
        self.notes_preview.setWordWrap(True)
        self.open_notes_btn = QPushButton("Open Notes")
        self.open_notes_btn.setProperty("variant", "secondary")
        notes_layout = QVBoxLayout(self.notes_preview_group)
        notes_layout.setContentsMargins(14, 12, 14, 14)
        notes_layout.setSpacing(10)
        notes_layout.addWidget(notes_title)
        notes_layout.addWidget(self.notes_preview, 1)
        notes_layout.addWidget(self.open_notes_btn, alignment=Qt.AlignmentFlag.AlignRight)

        self.chat_preview_group = QFrame()
        self.chat_preview_group.setObjectName("panelChat")
        self._style_card(self.chat_preview_group)
        chat_title = QLabel("Class Conversations")
        chat_title.setObjectName("cardTitle")
        self.chat_preview = QLabel()
        self.chat_preview.setObjectName("chatPreview")
        self.chat_preview.setWordWrap(True)
        self.open_chat_btn = QPushButton("Open Conversations")
        self.open_chat_btn.setProperty("variant", "secondary")
        chat_layout = QVBoxLayout(self.chat_preview_group)
        chat_layout.setContentsMargins(14, 12, 14, 14)
        chat_layout.setSpacing(10)
        chat_layout.addWidget(chat_title)
        chat_layout.addWidget(self.chat_preview, 1)
        chat_layout.addWidget(self.open_chat_btn, alignment=Qt.AlignmentFlag.AlignRight)

        grid = QHBoxLayout()
        grid.setContentsMargins(16, 16, 16, 16)
        grid.setSpacing(14)

        left_col = QVBoxLayout()
        left_col.setContentsMargins(0, 0, 0, 0)
        left_col.setSpacing(14)
        left_col.addWidget(self.schedule_group, 1)
        left_col.addWidget(self.chat_preview_group, 1)

        right_col = QVBoxLayout()
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(14)
        right_col.addWidget(self.calendar_group, 2)
        right_col.addWidget(self.notes_preview_group, 1)

        left_wrap = QWidget()
        left_wrap.setLayout(left_col)
        right_wrap = QWidget()
        right_wrap.setLayout(right_col)
        grid.addWidget(left_wrap, 2)
        grid.addWidget(right_wrap, 3)

        content = QWidget()
        content.setLayout(grid)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.top_bar)
        root.addWidget(scroll, 1)

        self.calendar.selectionChanged.connect(lambda: self._refresh_calendar_lists())
        self.projects_add_btn.clicked.connect(lambda: self._add_task(kind="project"))
        self.homeworks_add_btn.clicked.connect(lambda: self._add_task(kind="homework"))
        self.search_btn.clicked.connect(self._search_web)
        self.search_input.returnPressed.connect(self._search_web)
        self.open_notes_btn.clicked.connect(self.open_notes_requested.emit)
        self.open_chat_btn.clicked.connect(self.open_chat_requested.emit)
        self.logout_btn.clicked.connect(self.logout_requested.emit)

        self.store.courses_changed.connect(self._refresh_schedule)
        self.store.tasks_changed.connect(self._refresh_tasks_dependent)
        self.store.notes_changed.connect(self._refresh_notes)
        self.store.chat_changed.connect(self._refresh_chat)
        self.auth.current_user_changed.connect(lambda *_: self._refresh_user())
        self._refresh_all()

    def _style_card(self, frame: QFrame) -> None:
        effect = QGraphicsDropShadowEffect(frame)
        effect.setBlurRadius(26)
        effect.setXOffset(0)
        effect.setYOffset(8)
        effect.setColor(QColor(16, 24, 40, 26))
        frame.setGraphicsEffect(effect)

    def _search_web(self) -> None:
        query = self.search_input.text().strip()
        if not query:
            return
        url = QUrl(f"https://duckduckgo.com/?q={quote_plus(query)}")
        QDesktopServices.openUrl(url)

    def _selected_due_iso(self) -> str:
        qd = self.calendar.selectedDate()
        dt = QDateTime(qd, QTime(23, 59))
        return dt.toString(Qt.DateFormat.ISODate)

    def _add_task(self, *, kind: str) -> None:
        dlg = TaskDialog(self, title="Add Task", initial_due_at=self._selected_due_iso(), initial_kind=kind)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.values()
        task = Task.new(
            title=v["title"],
            details=v["details"],
            due_at=v["due_at"],
            kind=v["kind"],
            priority=v["priority"],
            status=v["status"],
            progress=v["progress"],
        )
        self.store.upsert_task(task)
        self.status_message.emit("Task added.")

    def _date_matches(self, task: Task) -> bool:
        selected = self.calendar.selectedDate()
        dt = parse_iso(task.due_at) if task.due_at else None
        if not dt:
            return False
        return dt.date() == datetime(selected.year(), selected.month(), selected.day()).date()

    def _refresh_all(self) -> None:
        self._apply_main_preferences()
        self._refresh_user()
        self._refresh_schedule()
        self._refresh_tasks_dependent()
        self._refresh_notes()
        self._refresh_chat()

    def refresh(self) -> None:
        self._refresh_all()

    def _apply_main_preferences(self) -> None:
        username = self.auth.current_user()

        def _get_bool(suffix: str, default: bool) -> bool:
            v = self.settings.value(_scoped_key(username, suffix))
            if isinstance(v, bool):
                return v
            if isinstance(v, str):
                return v.lower() in ["1", "true", "yes", "on"]
            if isinstance(v, int):
                return v != 0
            return default

        self.schedule_group.setVisible(_get_bool("ui/main/showSchedule", True))
        self.calendar_group.setVisible(_get_bool("ui/main/showCalendar", True))
        self.browser_group.setVisible(_get_bool("ui/main/showBrowser", True))
        self.notes_preview_group.setVisible(_get_bool("ui/main/showNotes", True))
        self.chat_preview_group.setVisible(_get_bool("ui/main/showChat", True))

    def _refresh_user(self) -> None:
        username = self.auth.current_user()
        self.user_label.setText(f"Logged in as {username}" if username else "")
        self.subtitle_label.setText(f"Welcome back, {username}." if username else "")

    def _refresh_schedule(self) -> None:
        self.schedule_model.setRowCount(0)
        for c in self.store.courses.values():
            self.schedule_model.appendRow([QStandardItem(c.code), QStandardItem(c.title), QStandardItem(c.schedule)])

    def _refresh_tasks_dependent(self) -> None:
        tasks = list(self.store.tasks.values())
        total = len(tasks)
        done = sum(1 for t in tasks if t.status == "done")
        percent = int(round((done / total) * 100)) if total else 0
        self.completion.setValue(percent)
        self._refresh_calendar_lists(tasks)

    def _refresh_calendar_lists(self, tasks: Optional[list[Task]] = None) -> None:
        tasks = tasks if tasks is not None else list(self.store.tasks.values())
        self.projects_list.clear()
        self.homeworks_list.clear()
        for t in tasks:
            if not self._date_matches(t):
                continue
            label = f"{t.title} ({t.status}, {t.priority})"
            if t.kind == "project":
                self.projects_list.addItem(label)
            elif t.kind == "homework":
                self.homeworks_list.addItem(label)

    def _refresh_notes(self) -> None:
        title = (self.store.notes_title or "").strip()
        text = (self.store.notes_text or "").strip()
        if not text and not title:
            preview = "No notes yet. Click “Open Notes” to start writing."
        else:
            single_line = " ".join(text.splitlines()).strip()
            base = title if title else "Untitled"
            if single_line:
                preview_text = single_line[:220] + ("…" if len(single_line) > 220 else "")
                preview = f"{base} — {preview_text}"
            else:
                preview = base
        if self.notes_preview.text() != preview:
            self.notes_preview.setText(preview)

    def _refresh_chat(self) -> None:
        msgs = self.store.chat_messages
        if self._last_chat_len == len(msgs) and self.chat_preview.text():
            return
        tail = msgs[-3:]
        if not tail:
            preview = "No messages yet. Open Conversations to start chatting."
        else:
            lines: list[str] = []
            for m in tail:
                sender = str(m.get("sender") or "")
                text = str(m.get("text") or "")
                if len(text) > 80:
                    text = text[:77] + "…"
                lines.append(f"{sender}: {text}")
            preview = "\n".join(lines)
        self.chat_preview.setText(preview)
        self._last_chat_len = len(msgs)


class NotesPage(QWidget):
    status_message = pyqtSignal(str)

    def __init__(self, store: DataStore, auth: "AuthManager", settings: QSettings, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.auth = auth
        self.settings = settings
        self._local_dirty = False

        self.top_bar = QFrame()
        self.top_bar.setObjectName("mainTopBar")
        self.top_bar.setAutoFillBackground(True)

        self.title_label = QLabel("My Notes")
        self.title_label.setObjectName("mainTitle")
        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("mainSubtitle")

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        title_col.addWidget(self.title_label)
        title_col.addWidget(self.subtitle_label)

        title_wrap = QWidget()
        title_wrap.setLayout(title_col)

        top_layout = QHBoxLayout(self.top_bar)
        top_layout.setContentsMargins(16, 14, 16, 14)
        top_layout.setSpacing(12)
        top_layout.addWidget(title_wrap, 0)
        top_layout.addStretch(1)

        self.editor_card = QFrame()
        self.editor_card.setObjectName("panelNotes")
        self.note_title_input = QLineEdit()
        self.note_title_input.setObjectName("noteTitle")
        self.note_title_input.setPlaceholderText("Note title…")
        self.editor = QPlainTextEdit()
        self.save_btn = QPushButton("Save")
        self.save_btn.setProperty("variant", "primary")
        self.sync_btn = QPushButton("Sync to Notion")
        self.sync_btn.setProperty("variant", "primary")
        self.export_pdf_btn = QPushButton("Export PDF")
        self.export_pdf_btn.setProperty("variant", "secondary")
        for b in [self.save_btn, self.sync_btn, self.export_pdf_btn]:
            b.setFixedSize(180, 48)

        editor_layout = QVBoxLayout(self.editor_card)
        editor_layout.setContentsMargins(14, 12, 14, 14)
        editor_layout.setSpacing(12)
        editor_layout.addWidget(self.note_title_input)
        editor_layout.addWidget(self.editor, 1)
        actions = QHBoxLayout()
        actions.addStretch(1)
        actions.addWidget(self.save_btn)
        actions.addWidget(self.sync_btn)
        actions.addWidget(self.export_pdf_btn)
        actions.addStretch(1)
        editor_layout.addLayout(actions)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.editor_card)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.top_bar)
        root.addWidget(scroll, 1)

        self.save_btn.clicked.connect(self._save)
        self.sync_btn.clicked.connect(self._sync_to_notion)
        self.export_pdf_btn.clicked.connect(self._export_pdf)
        self.note_title_input.textChanged.connect(self._on_changed)
        self.editor.textChanged.connect(self._on_changed)
        self.store.notes_changed.connect(self._refresh_from_store)
        self.auth.current_user_changed.connect(lambda *_: self._refresh_user())
        self._refresh_user()
        self._refresh_from_store()

        # Keyboard shortcut: Ctrl+S to save notes
        QShortcut(QKeySequence.StandardKey.Save, self, activated=self._save)

    def _refresh_user(self) -> None:
        username = self.auth.current_user()
        self.subtitle_label.setText(f"Logged in as {username}" if username else "")

    def _on_changed(self) -> None:
        self._local_dirty = True

    def _save(self) -> None:
        self.store.set_notes(title=self.note_title_input.text().strip(), text=self.editor.toPlainText())
        self._local_dirty = False
        self.status_message.emit("Notes saved.")

    def _refresh_from_store(self) -> None:
        if self._local_dirty:
            return
        if self.editor.toPlainText() == self.store.notes_text and self.note_title_input.text() == self.store.notes_title:
            return
        blocker1 = QSignalBlocker(self.note_title_input)
        blocker2 = QSignalBlocker(self.editor)
        self.note_title_input.setText(self.store.notes_title)
        self.editor.setPlainText(self.store.notes_text)
        del blocker1
        del blocker2

    def _sync_to_notion(self) -> None:
        username = self.auth.current_user()
        token = self.settings.value(_scoped_key(username, "notion/token"))
        page_id = self.settings.value(_scoped_key(username, "notion/pageId"))
        token = token if isinstance(token, str) else ""
        page_id = page_id if isinstance(page_id, str) else ""
        title = self.note_title_input.text().strip()
        notes = self.editor.toPlainText()
        if not token or not page_id:
            self.status_message.emit("Set Notion token and page ID in Settings.")
            return

        def _worker() -> None:
            client = NotionClient(token=token)
            header = f"{title or 'Untitled'} — Notes sync ({now_iso()})"
            ok1, msg1 = client.append_paragraph(page_id=page_id, text=header)
            ok2, msg2 = client.append_paragraph(page_id=page_id, text=notes)
            if ok1 and ok2:
                QTimer.singleShot(0, lambda: self.status_message.emit("Synced notes to Notion."))
            else:
                QTimer.singleShot(0, lambda: self.status_message.emit(msg1 or msg2 or "Notion sync failed."))

        threading.Thread(target=_worker, daemon=True).start()

    def _export_pdf(self) -> None:
        file_path, _ = QFileDialog.getSaveFileName(self, "Export Notes as PDF", "", "PDF Files (*.pdf)")
        if not file_path:
            return
        path = Path(file_path)
        if path.suffix.lower() != ".pdf":
            path = path.with_suffix(".pdf")
        title = self.note_title_input.text().strip()
        body = self.editor.toPlainText()
        doc = QTextDocument()
        doc.setPlainText((title + "\n\n" if title else "") + body)
        printer = QPrinter(QPrinter.PrinterMode.HighResolution)
        printer.setOutputFormat(QPrinter.OutputFormat.PdfFormat)
        printer.setOutputFileName(str(path))
        doc.print(printer)
        self.status_message.emit(f"Exported PDF: {path.name}")


class ConversationsPage(QWidget):
    status_message = pyqtSignal(str)

    def __init__(self, store: DataStore, auth: "AuthManager", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store
        self.auth = auth
        self._last_chat_len = 0

        self.top_bar = QFrame()
        self.top_bar.setObjectName("mainTopBar")
        self.top_bar.setAutoFillBackground(True)

        self.title_label = QLabel("Class Conversations")
        self.title_label.setObjectName("mainTitle")
        self.subtitle_label = QLabel()
        self.subtitle_label.setObjectName("mainSubtitle")

        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        title_col.addWidget(self.title_label)
        title_col.addWidget(self.subtitle_label)

        title_wrap = QWidget()
        title_wrap.setLayout(title_col)

        top_layout = QHBoxLayout(self.top_bar)
        top_layout.setContentsMargins(16, 14, 16, 14)
        top_layout.setSpacing(12)
        top_layout.addWidget(title_wrap, 0)
        top_layout.addStretch(1)

        self.card = QFrame()
        self.card.setObjectName("panelChat")

        self.chat_list = QListWidget()
        self.chat_input = QLineEdit()
        self.chat_input.setPlaceholderText("Type a message…")
        self.send_btn = QPushButton("Send")
        self.send_btn.setProperty("variant", "secondary")

        row = QHBoxLayout()
        row.addWidget(self.chat_input, 1)
        row.addWidget(self.send_btn)

        card_layout = QVBoxLayout(self.card)
        card_layout.setContentsMargins(14, 12, 14, 14)
        card_layout.setSpacing(10)
        card_layout.addWidget(self.chat_list, 1)
        card_layout.addLayout(row)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(self.card)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self.top_bar)
        root.addWidget(scroll, 1)

        self.send_btn.clicked.connect(self._send)
        self.chat_input.returnPressed.connect(self._send)
        self.store.chat_changed.connect(self.refresh)
        self.auth.current_user_changed.connect(lambda *_: self._refresh_user())
        self._refresh_user()
        self.refresh()

    def _refresh_user(self) -> None:
        username = self.auth.current_user()
        self.subtitle_label.setText(f"Logged in as {username}" if username else "")

    def _send(self) -> None:
        text = self.chat_input.text().strip()
        if not text:
            return
        sender = self.auth.current_user()
        self.store.add_chat_message(sender=sender, text=text)
        self.chat_input.setText("")
        self.refresh()

    def refresh(self) -> None:
        msgs = self.store.chat_messages
        start = max(0, len(msgs) - MAX_CHAT_DISPLAY)
        if self._last_chat_len == len(msgs) and self.chat_list.count() == len(msgs) - start:
            return
        self.chat_list.clear()
        for m in msgs[start:]:
            sender = str(m.get("sender") or "")
            text = str(m.get("text") or "")
            ts = str(m.get("timestamp") or "")
            self.chat_list.addItem(f"{sender} [{ts}]: {text}")
        self._last_chat_len = len(msgs)


class TasksPage(QWidget):
    status_message = pyqtSignal(str)
    open_requested = pyqtSignal()
    save_requested = pyqtSignal()
    save_as_requested = pyqtSignal()

    def __init__(self, store: DataStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store

        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("Search title/details/due/kind…")

        self.status_filter = QComboBox()
        self.status_filter.addItems(["all", "todo", "in_progress", "done"])

        self.priority_filter = QComboBox()
        self.priority_filter.addItems(["all", "low", "medium", "high"])

        self.clear_filters_btn = QPushButton("Clear")

        filter_row = QHBoxLayout()
        filter_row.addWidget(QLabel("Search"))
        filter_row.addWidget(self.search_input, 1)
        filter_row.addWidget(QLabel("Status"))
        filter_row.addWidget(self.status_filter)
        filter_row.addWidget(QLabel("Priority"))
        filter_row.addWidget(self.priority_filter)
        filter_row.addWidget(self.clear_filters_btn)

        self.add_btn = QPushButton("Add")
        self.edit_btn = QPushButton("Edit")
        self.delete_btn = QPushButton("Delete")
        self.open_btn = QPushButton("Open…")
        self.save_btn = QPushButton("Save")
        self.save_as_btn = QPushButton("Save As…")
        self.export_csv_btn = QPushButton("Export CSV")
        self.export_csv_btn.setProperty("variant", "secondary")

        action_row = QHBoxLayout()
        action_row.addWidget(self.add_btn)
        action_row.addWidget(self.edit_btn)
        action_row.addWidget(self.delete_btn)
        action_row.addStretch(1)
        action_row.addWidget(self.export_csv_btn)
        action_row.addWidget(self.open_btn)
        action_row.addWidget(self.save_btn)
        action_row.addWidget(self.save_as_btn)

        self.model = QStandardItemModel(0, 7, self)
        self.model.setHorizontalHeaderLabels(["Title", "Details", "Due", "Kind", "Status", "Priority", "Progress"])

        self.proxy = TasksFilterModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortCaseSensitivity(Qt.CaseSensitivity.CaseInsensitive)

        self.table = QTableView()
        self.table.setModel(self.proxy)
        self.table.setSortingEnabled(True)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)

        layout = QVBoxLayout(self)
        layout.addLayout(filter_row)
        layout.addLayout(action_row)
        layout.addWidget(self.table, 1)

        self.search_input.textChanged.connect(self.proxy.set_search_text)
        self.status_filter.currentTextChanged.connect(self.proxy.set_status)
        self.priority_filter.currentTextChanged.connect(self.proxy.set_priority)
        self.clear_filters_btn.clicked.connect(self._clear_filters)

        self.add_btn.clicked.connect(self._add_task)
        self.edit_btn.clicked.connect(self._edit_task)
        self.delete_btn.clicked.connect(self._delete_task)
        self.open_btn.clicked.connect(self.open_requested.emit)
        self.save_btn.clicked.connect(self.save_requested.emit)
        self.save_as_btn.clicked.connect(self.save_as_requested.emit)
        self.export_csv_btn.clicked.connect(self._export_csv)

        self.table.doubleClicked.connect(self._edit_task)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_action_states())
        self._update_action_states()
        self._update_save_buttons()
        self.store.path_changed.connect(lambda *_: self._update_save_buttons())
        self.store.tasks_changed.connect(self._rebuild_table)

        # Keyboard shortcuts
        QShortcut(QKeySequence.StandardKey.New, self, activated=self._add_task)
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self, activated=self._delete_task)
        QShortcut(QKeySequence(Qt.Key.Key_Return), self, activated=self._edit_task)

    def _clear_filters(self) -> None:
        self.search_input.setText("")
        self.status_filter.setCurrentText("all")
        self.priority_filter.setCurrentText("all")

    def _update_save_buttons(self) -> None:
        self.save_btn.setEnabled(self.store.current_path() is not None)

    def _selected_task_id(self) -> Optional[str]:
        idxs = self.table.selectionModel().selectedRows()
        if not idxs:
            return None
        proxy_index = idxs[0]
        src_index = self.proxy.mapToSource(proxy_index)
        if not src_index.isValid():
            return None
        title_item = self.model.item(src_index.row(), 0)
        if title_item is None:
            return None
        return str(title_item.data(Qt.ItemDataRole.UserRole) or "")

    def _update_action_states(self) -> None:
        has_selection = self._selected_task_id() is not None
        self.edit_btn.setEnabled(has_selection)
        self.delete_btn.setEnabled(has_selection)

    def _row_items_for_task(self, task: Task) -> list[QStandardItem]:
        title_item = QStandardItem(task.title)
        title_item.setData(task.id, Qt.ItemDataRole.UserRole)

        details_preview = task.details.replace("\n", " ").strip()
        if len(details_preview) > 120:
            details_preview = details_preview[:117] + "…"
        details_item = QStandardItem(details_preview)

        due_item = QStandardItem(task.due_at or "")
        kind_item = QStandardItem(task.kind)
        status_item = QStandardItem(task.status)
        priority_item = QStandardItem(task.priority)
        progress_item = QStandardItem(f"{task.progress}%")
        progress_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        return [title_item, details_item, due_item, kind_item, status_item, priority_item, progress_item]

    def _rebuild_table(self) -> None:
        self.model.setRowCount(0)
        for task in self.store.tasks.values():
            self.model.appendRow(self._row_items_for_task(task))
        self.status_message.emit(f"{len(self.store.tasks)} tasks loaded.")
        self._update_action_states()

    def _add_task(self) -> None:
        dlg = TaskDialog(self, title="Add Task")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.values()
        task = Task.new(
            title=v["title"],
            details=v["details"],
            due_at=v["due_at"],
            kind=v["kind"],
            priority=v["priority"],
            status=v["status"],
            progress=v["progress"],
        )
        self.store.upsert_task(task)
        self.status_message.emit("Task added.")

    def _edit_task(self) -> None:
        task_id = self._selected_task_id()
        if not task_id:
            return
        task = self.store.tasks.get(task_id)
        if not task:
            return
        dlg = TaskDialog(self, title="Edit Task", task=task)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.values()
        updated = task.with_updates(
            title=v["title"],
            details=v["details"],
            due_at=v["due_at"],
            kind=v["kind"],
            priority=v["priority"],
            status=v["status"],
            progress=v["progress"],
        )
        self.store.upsert_task(updated)
        self.status_message.emit("Task updated.")

    def _export_csv(self) -> None:
        """Export all tasks currently visible in the table to a CSV file.

        Respects the active search/filter so the user can export a subset
        (e.g. only high-priority tasks) by filtering first, then exporting.
        """
        if self.proxy.rowCount() == 0:
            QMessageBox.information(self, "Export CSV", "No tasks to export.")
            return

        file_path, _ = QFileDialog.getSaveFileName(
            self, "Export Tasks as CSV", "tasks.csv", "CSV Files (*.csv)"
        )
        if not file_path:
            return
        path = Path(file_path)
        if path.suffix.lower() != ".csv":
            path = path.with_suffix(".csv")

        headers = ["Title", "Details", "Due", "Kind", "Status", "Priority", "Progress"]
        try:
            with path.open("w", newline="", encoding="utf-8") as fh:
                writer = csv.writer(fh)
                writer.writerow(headers)
                for proxy_row in range(self.proxy.rowCount()):
                    src_row = self.proxy.mapToSource(
                        self.proxy.index(proxy_row, 0)
                    ).row()
                    row_data = []
                    for col in range(self.model.columnCount()):
                        item = self.model.item(src_row, col)
                        row_data.append(item.text() if item else "")
                    writer.writerow(row_data)
            self.status_message.emit(
                f"Exported {self.proxy.rowCount()} tasks → {path.name}"
            )
        except OSError as exc:
            QMessageBox.critical(self, "Export Failed", str(exc))

    def _delete_task(self) -> None:
        task_id = self._selected_task_id()
        if not task_id:
            return
        task = self.store.tasks.get(task_id)
        if not task:
            return
        resp = QMessageBox.question(
            self,
            "Delete Task",
            f"Delete task “{task.title}”?",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Delete,
            QMessageBox.StandardButton.Cancel,
        )
        if resp != QMessageBox.StandardButton.Delete:
            return
        self.store.delete_task(task_id)
        self.status_message.emit("Task deleted.")


class CoursesPage(QWidget):
    status_message = pyqtSignal(str)

    def __init__(self, store: DataStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store

        self.add_btn = QPushButton("Add")
        self.edit_btn = QPushButton("Edit")
        self.delete_btn = QPushButton("Delete")

        action_row = QHBoxLayout()
        action_row.addWidget(self.add_btn)
        action_row.addWidget(self.edit_btn)
        action_row.addWidget(self.delete_btn)
        action_row.addStretch(1)

        self.model = QStandardItemModel(0, 4, self)
        self.model.setHorizontalHeaderLabels(["Code", "Title", "Instructor", "Schedule"])

        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QTableView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QTableView.SelectionMode.SingleSelection)
        self.table.setAlternatingRowColors(True)
        self.table.horizontalHeader().setStretchLastSection(True)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QTableView.EditTrigger.NoEditTriggers)

        layout = QVBoxLayout(self)
        layout.addLayout(action_row)
        layout.addWidget(self.table, 1)

        self.add_btn.clicked.connect(self._add_course)
        self.edit_btn.clicked.connect(self._edit_course)
        self.delete_btn.clicked.connect(self._delete_course)
        self.table.doubleClicked.connect(self._edit_course)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_action_states())

        self.store.courses_changed.connect(self._rebuild_table)
        self._rebuild_table()
        self._update_action_states()

        # Keyboard shortcuts
        QShortcut(QKeySequence(Qt.Key.Key_Delete), self, activated=self._delete_course)
        QShortcut(QKeySequence(Qt.Key.Key_Return), self, activated=self._edit_course)

    def _selected_course_id(self) -> Optional[str]:
        idxs = self.table.selectionModel().selectedRows()
        if not idxs:
            return None
        row = idxs[0].row()
        item = self.model.item(row, 0)
        if not item:
            return None
        return str(item.data(Qt.ItemDataRole.UserRole) or "")

    def _update_action_states(self) -> None:
        has_selection = self._selected_course_id() is not None
        self.edit_btn.setEnabled(has_selection)
        self.delete_btn.setEnabled(has_selection)

    def _row_items_for_course(self, course: Course) -> list[QStandardItem]:
        code_item = QStandardItem(course.code)
        code_item.setData(course.id, Qt.ItemDataRole.UserRole)
        title_item = QStandardItem(course.title)
        instructor_item = QStandardItem(course.instructor)
        schedule_item = QStandardItem(course.schedule)
        return [code_item, title_item, instructor_item, schedule_item]

    def _rebuild_table(self) -> None:
        self.model.setRowCount(0)
        for course in self.store.courses.values():
            self.model.appendRow(self._row_items_for_course(course))
        self.status_message.emit(f"{len(self.store.courses)} courses loaded.")
        self._update_action_states()

    def _add_course(self) -> None:
        dlg = CourseDialog(self, title="Add Course")
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.values()
        course = Course.new(code=v["code"], title=v["title"], instructor=v["instructor"], schedule=v["schedule"])
        self.store.upsert_course(course)
        self.status_message.emit("Course added.")

    def _edit_course(self) -> None:
        course_id = self._selected_course_id()
        if not course_id:
            return
        course = self.store.courses.get(course_id)
        if not course:
            return
        dlg = CourseDialog(self, title="Edit Course", course=course)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return
        v = dlg.values()
        updated = course.with_updates(code=v["code"], title=v["title"], instructor=v["instructor"], schedule=v["schedule"])
        self.store.upsert_course(updated)
        self.status_message.emit("Course updated.")

    def _delete_course(self) -> None:
        course_id = self._selected_course_id()
        if not course_id:
            return
        course = self.store.courses.get(course_id)
        if not course:
            return
        resp = QMessageBox.question(
            self,
            "Delete Course",
            f"Delete course “{course.code} — {course.title}”?",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Delete,
            QMessageBox.StandardButton.Cancel,
        )
        if resp != QMessageBox.StandardButton.Delete:
            return
        self.store.delete_course(course_id)
        self.status_message.emit("Course deleted.")


class BarChartWidget(QWidget):
    """A lightweight bar chart drawn with QPainter — no external dependencies.

    Accepts a list of ``(label, value, color_hex)`` tuples and renders them
    as vertical bars with labels and value annotations.
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._bars: list[tuple[str, float, str]] = []
        self.setMinimumHeight(220)

    def set_data(self, bars: list[tuple[str, float, str]]) -> None:
        """Update chart data and trigger a repaint.

        Args:
            bars: list of (label, value, hex_color) tuples.
        """
        self._bars = bars
        self.update()

    def paintEvent(self, event: Any) -> None:  # type: ignore[override]
        from PyQt6.QtGui import QPainter, QPen, QBrush, QFontMetrics
        if not self._bars:
            return

        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        w = self.width()
        h = self.height()
        pad_left, pad_right, pad_top, pad_bottom = 40, 20, 20, 50

        chart_w = w - pad_left - pad_right
        chart_h = h - pad_top - pad_bottom

        max_val = max((v for _, v, _ in self._bars), default=1) or 1

        # Draw baseline
        painter.setPen(QPen(QColor("#e6e9f0"), 1))
        painter.drawLine(pad_left, pad_top + chart_h, pad_left + chart_w, pad_top + chart_h)

        n = len(self._bars)
        bar_w = max(8, int(chart_w / (n * 1.6)))
        gap = (chart_w - bar_w * n) // (n + 1)

        fm = QFontMetrics(self.font())

        for i, (label, value, color) in enumerate(self._bars):
            bar_h = int((value / max_val) * chart_h)
            x = pad_left + gap + i * (bar_w + gap)
            y = pad_top + chart_h - bar_h

            # Bar fill
            painter.setBrush(QBrush(QColor(color)))
            painter.setPen(QPen(QColor(color).darker(115), 1))
            painter.drawRoundedRect(x, y, bar_w, bar_h, 4, 4)

            # Value label above bar
            val_text = str(int(value))
            val_x = x + bar_w // 2 - fm.horizontalAdvance(val_text) // 2
            painter.setPen(QPen(QColor("#344054"), 1))
            painter.drawText(val_x, max(pad_top + 14, y - 4), val_text)

            # Category label below baseline
            lbl_x = x + bar_w // 2 - fm.horizontalAdvance(label) // 2
            painter.drawText(lbl_x, pad_top + chart_h + 18, label)

        painter.end()


class StatsPage(QWidget):
    """Statistics page — visual summary of task and course data.

    Displays three charts drawn with a custom QPainter-based bar chart widget:
    - Tasks by status  (todo / in_progress / done)
    - Tasks by priority (low / medium / high)
    - Tasks by kind    (homework / project / other)

    Also shows key summary numbers at the top.
    """

    status_message = pyqtSignal(str)

    def __init__(self, store: DataStore, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.store = store

        # ── Top bar ──────────────────────────────────────────────────────────
        top_bar = QFrame()
        top_bar.setObjectName("mainTopBar")
        top_bar.setAutoFillBackground(True)
        title_lbl = QLabel("Tracker")
        title_lbl.setObjectName("mainTitle")
        subtitle_lbl = QLabel("A visual overview of your tasks and progress.")
        subtitle_lbl.setObjectName("mainSubtitle")
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        title_col.addWidget(title_lbl)
        title_col.addWidget(subtitle_lbl)
        title_wrap = QWidget()
        title_wrap.setLayout(title_col)
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(16, 14, 16, 14)
        top_layout.addWidget(title_wrap)
        top_layout.addStretch(1)

        # ── Summary numbers ───────────────────────────────────────────────────
        self._total_lbl   = self._make_stat_card("Total Tasks",    "0", "#175cd3")
        self._done_lbl    = self._make_stat_card("Completed",      "0", "#027a48")
        self._overdue_lbl = self._make_stat_card("Overdue",        "0", "#b54708")
        self._courses_lbl = self._make_stat_card("Courses",        "0", "#0b4a6b")

        summary_row = QHBoxLayout()
        summary_row.setSpacing(14)
        for card in (self._total_lbl, self._done_lbl, self._overdue_lbl, self._courses_lbl):
            summary_row.addWidget(card, 1)

        # ── Charts ────────────────────────────────────────────────────────────
        self._status_chart   = BarChartWidget()
        self._priority_chart = BarChartWidget()
        self._kind_chart     = BarChartWidget()

        charts_row = QHBoxLayout()
        charts_row.setSpacing(14)
        charts_row.addWidget(self._make_chart_card("Tasks by Status",   self._status_chart),   1)
        charts_row.addWidget(self._make_chart_card("Tasks by Priority", self._priority_chart), 1)
        charts_row.addWidget(self._make_chart_card("Tasks by Kind",     self._kind_chart),     1)

        # ── Overall progress bar ──────────────────────────────────────────────
        progress_card = QFrame()
        progress_card.setObjectName("panelNotes")
        self._overall_bar = QProgressBar()
        self._overall_bar.setRange(0, 100)
        self._overall_bar.setFixedHeight(22)
        self._overall_bar.setFormat("%p% complete")
        self._overall_bar.setTextVisible(True)
        prog_lbl = QLabel("Overall Completion")
        prog_lbl.setObjectName("cardTitle")
        prog_layout = QVBoxLayout(progress_card)
        prog_layout.setContentsMargins(18, 14, 18, 14)
        prog_layout.setSpacing(10)
        prog_layout.addWidget(prog_lbl)
        prog_layout.addWidget(self._overall_bar)

        content = QWidget()
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(16, 16, 16, 16)
        content_layout.setSpacing(16)
        content_layout.addLayout(summary_row)
        content_layout.addLayout(charts_row)
        content_layout.addWidget(progress_card)
        content_layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(content)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(top_bar)
        root.addWidget(scroll, 1)

        self.store.tasks_changed.connect(self.refresh)
        self.store.courses_changed.connect(self.refresh)
        self.refresh()

    # ── Helpers ───────────────────────────────────────────────────────────────

    @staticmethod
    def _make_stat_card(label: str, value: str, color: str) -> QFrame:
        """Create a small summary card with a big number and a label."""
        card = QFrame()
        card.setObjectName("statCard")
        val_lbl = QLabel(value)
        val_lbl.setObjectName("statValue")
        val_lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        val_lbl.setStyleSheet(f"color: {color}; font-size: 36px; font-weight: 700;")
        lbl = QLabel(label)
        lbl.setObjectName("statLabel")
        lbl.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 14, 14, 14)
        layout.setSpacing(4)
        layout.addWidget(val_lbl)
        layout.addWidget(lbl)
        # Store reference to value label for updates
        card._value_label = val_lbl  # type: ignore[attr-defined]
        return card

    @staticmethod
    def _make_chart_card(title: str, chart: BarChartWidget) -> QFrame:
        """Wrap a BarChartWidget in a styled card with a title."""
        card = QFrame()
        card.setObjectName("panelSchedule")
        title_lbl = QLabel(title)
        title_lbl.setObjectName("cardTitle")
        layout = QVBoxLayout(card)
        layout.setContentsMargins(14, 12, 14, 14)
        layout.setSpacing(8)
        layout.addWidget(title_lbl)
        layout.addWidget(chart, 1)
        return card

    def refresh(self) -> None:
        """Recompute all statistics from the store and repaint charts."""
        tasks = list(self.store.tasks.values())
        total = len(tasks)
        done  = sum(1 for t in tasks if t.status == "done")
        now   = datetime.now(timezone.utc)

        overdue = sum(
            1 for t in tasks
            if t.status != "done" and t.due_at and
            (parse_iso(t.due_at) or now) < now
        )

        # Summary cards
        self._total_lbl._value_label.setText(str(total))        # type: ignore[attr-defined]
        self._done_lbl._value_label.setText(str(done))          # type: ignore[attr-defined]
        self._overdue_lbl._value_label.setText(str(overdue))    # type: ignore[attr-defined]
        self._courses_lbl._value_label.setText(str(len(self.store.courses)))  # type: ignore[attr-defined]

        # Overall progress bar
        pct = int(round(done / total * 100)) if total else 0
        self._overall_bar.setValue(pct)

        # Status chart
        status_counts = {"todo": 0, "in_progress": 0, "done": 0}
        for t in tasks:
            if t.status in status_counts:
                status_counts[t.status] += 1
        self._status_chart.set_data([
            ("todo",        status_counts["todo"],        "#667085"),
            ("in progress", status_counts["in_progress"], "#f79009"),
            ("done",        status_counts["done"],        "#12b76a"),
        ])

        # Priority chart
        priority_counts = {"low": 0, "medium": 0, "high": 0}
        for t in tasks:
            if t.priority in priority_counts:
                priority_counts[t.priority] += 1
        self._priority_chart.set_data([
            ("low",    priority_counts["low"],    "#55b7e8"),
            ("medium", priority_counts["medium"], "#f79009"),
            ("high",   priority_counts["high"],   "#f04438"),
        ])

        # Kind chart
        kind_counts = {"homework": 0, "project": 0, "other": 0}
        for t in tasks:
            if t.kind in kind_counts:
                kind_counts[t.kind] += 1
        self._kind_chart.set_data([
            ("homework", kind_counts["homework"], "#175cd3"),
            ("project",  kind_counts["project"],  "#7a5af8"),
            ("other",    kind_counts["other"],     "#667085"),
        ])


class AIAssistantPage(QWidget):
    """AI Assistant page — task priority suggestions and study schedule optimizer.

    Connects to either a local Ollama server or the OpenAI API (configured in
    Settings → AI).  All network calls run on a daemon thread so the UI stays
    fully responsive.  The page has three modes selectable via tabs:

    1. Priority Suggester — analyses your pending tasks and their deadlines,
       then recommends which to tackle first and why.
    2. Schedule Optimizer — looks at your courses and tasks and proposes a
       weekly study plan.
    3. Free Chat — open-ended conversation with the AI about anything.
    """

    status_message = pyqtSignal(str)

    _SYSTEM_PROMPT = (
        "You are a helpful academic assistant for a student life manager app. "
        "Be concise, practical, and encouraging. Use plain text — no markdown."
    )

    def __init__(
        self,
        store: DataStore,
        auth: "AuthManager",
        settings: QSettings,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.store    = store
        self.auth     = auth
        self.settings = settings

        # ── Top bar ──────────────────────────────────────────────────────────
        top_bar = QFrame()
        top_bar.setObjectName("mainTopBar")
        top_bar.setAutoFillBackground(True)
        title_lbl = QLabel("AI Assistant")
        title_lbl.setObjectName("mainTitle")
        self._subtitle_lbl = QLabel("Powered by Ollama (local) or OpenAI")
        self._subtitle_lbl.setObjectName("mainSubtitle")
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        title_col.addWidget(title_lbl)
        title_col.addWidget(self._subtitle_lbl)
        title_wrap = QWidget()
        title_wrap.setLayout(title_col)
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(16, 14, 16, 14)
        top_layout.addWidget(title_wrap)
        top_layout.addStretch(1)

        # ── Tabs ─────────────────────────────────────────────────────────────
        self._tabs = QTabWidget()
        self._tabs.addTab(self._build_priority_tab(),  "📋  Priority Suggester")
        self._tabs.addTab(self._build_schedule_tab(),  "📅  Schedule Optimizer")
        self._tabs.addTab(self._build_chat_tab(),      "💬  Free Chat")

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(top_bar)
        root.addWidget(self._tabs, 1)

    # ── Tab builders ─────────────────────────────────────────────────────────

    def _build_priority_tab(self) -> QWidget:
        """Build the Priority Suggester tab."""
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        info = QLabel(
            "Analyses your pending tasks and deadlines, then suggests which "
            "to prioritise and why."
        )
        info.setWordWrap(True)
        info.setObjectName("mainSubtitle")

        self._priority_output = QPlainTextEdit()
        self._priority_output.setReadOnly(True)
        self._priority_output.setPlaceholderText("Suggestions will appear here…")

        self._priority_btn = QPushButton("✨  Suggest Priorities")
        self._priority_btn.setProperty("variant", "primary")
        self._priority_btn.setFixedHeight(46)
        self._priority_btn.clicked.connect(self._run_priority)

        layout.addWidget(info)
        layout.addWidget(self._priority_output, 1)
        layout.addWidget(self._priority_btn)
        return w

    def _build_schedule_tab(self) -> QWidget:
        """Build the Schedule Optimizer tab."""
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(12)

        info = QLabel(
            "Looks at your courses and upcoming tasks, then proposes a "
            "practical weekly study schedule."
        )
        info.setWordWrap(True)
        info.setObjectName("mainSubtitle")

        self._schedule_output = QPlainTextEdit()
        self._schedule_output.setReadOnly(True)
        self._schedule_output.setPlaceholderText("Your study schedule will appear here…")

        self._schedule_btn = QPushButton("📅  Optimise My Schedule")
        self._schedule_btn.setProperty("variant", "primary")
        self._schedule_btn.setFixedHeight(46)
        self._schedule_btn.clicked.connect(self._run_schedule)

        layout.addWidget(info)
        layout.addWidget(self._schedule_output, 1)
        layout.addWidget(self._schedule_btn)
        return w

    def _build_chat_tab(self) -> QWidget:
        """Build the free-form chat tab."""
        w = QWidget()
        layout = QVBoxLayout(w)
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)

        self._chat_display = QPlainTextEdit()
        self._chat_display.setReadOnly(True)
        self._chat_display.setPlaceholderText("Start a conversation with the AI…")

        self._chat_input = QLineEdit()
        self._chat_input.setPlaceholderText("Ask anything about your studies…")

        self._chat_send_btn = QPushButton("Send")
        self._chat_send_btn.setProperty("variant", "primary")
        self._chat_send_btn.setFixedHeight(40)

        input_row = QHBoxLayout()
        input_row.addWidget(self._chat_input, 1)
        input_row.addWidget(self._chat_send_btn)

        layout.addWidget(self._chat_display, 1)
        layout.addLayout(input_row)

        self._chat_send_btn.clicked.connect(self._send_chat)
        self._chat_input.returnPressed.connect(self._send_chat)
        return w

    # ── AI helpers ────────────────────────────────────────────────────────────

    def _get_client(self) -> AIClient:
        """Build an AIClient from the current user's settings."""
        username = self.auth.current_user()
        backend = self.settings.value(_scoped_key(username, "ai/backend")) or "ollama"
        model   = self.settings.value(_scoped_key(username, "ai/model"))   or ""
        api_key = self.settings.value(_scoped_key(username, "ai/apiKey"))  or ""
        return AIClient(
            backend=str(backend),
            api_key=str(api_key),
            model=str(model),
        )

    def _task_summary(self) -> str:
        """Serialise pending tasks into a compact text block for the prompt."""
        now = datetime.now(timezone.utc)
        lines: list[str] = []
        for t in sorted(
            self.store.tasks.values(),
            key=lambda x: parse_iso(x.due_at) or datetime.max.replace(tzinfo=timezone.utc),
        ):
            if t.status == "done":
                continue
            due = ""
            if t.due_at:
                dt = parse_iso(t.due_at)
                if dt:
                    delta = (dt - now).days
                    due = f", due in {delta} day(s)" if delta >= 0 else f", OVERDUE by {-delta} day(s)"
            lines.append(
                f"- [{t.priority.upper()}] {t.title} ({t.kind}{due}, {t.progress}% done)"
            )
        return "\n".join(lines) if lines else "No pending tasks."

    def _course_summary(self) -> str:
        """Serialise courses into a compact text block for the prompt."""
        lines = [
            f"- {c.code}: {c.title} — {c.schedule}"
            for c in self.store.courses.values()
        ]
        return "\n".join(lines) if lines else "No courses registered."

    def _run_in_thread(
        self,
        prompt: str,
        *,
        output_widget: QPlainTextEdit,
        button: QPushButton,
        busy_text: str,
    ) -> None:
        """Run an AI request on a background thread and update the UI safely."""
        client = self._get_client()
        button.setEnabled(False)
        original_text = button.text()
        button.setText(busy_text)
        output_widget.setPlainText("Thinking…")
        self._subtitle_lbl.setText(f"Using {client.backend} / {client.model or 'default'}")

        def _worker() -> None:
            try:
                reply = client.chat(prompt, system=self._SYSTEM_PROMPT)
            except RuntimeError as exc:
                reply = f"⚠ Error: {exc}"

            def _done() -> None:
                output_widget.setPlainText(reply)
                button.setEnabled(True)
                button.setText(original_text)
                self.status_message.emit("AI response received.")

            QTimer.singleShot(0, _done)

        threading.Thread(target=_worker, daemon=True).start()

    # ── Slots ─────────────────────────────────────────────────────────────────

    def _run_priority(self) -> None:
        """Ask the AI to suggest task priorities based on deadlines."""
        tasks = self._task_summary()
        prompt = (
            "Here are my current pending tasks:\n"
            f"{tasks}\n\n"
            "Please suggest which tasks I should tackle first and why, "
            "taking deadlines and priority levels into account. "
            "Give a numbered list with a brief reason for each."
        )
        self._run_in_thread(
            prompt,
            output_widget=self._priority_output,
            button=self._priority_btn,
            busy_text="⏳  Analysing…",
        )

    def _run_schedule(self) -> None:
        """Ask the AI to build an optimised weekly study schedule."""
        tasks   = self._task_summary()
        courses = self._course_summary()
        prompt = (
            "Here are my courses:\n"
            f"{courses}\n\n"
            "Here are my pending tasks:\n"
            f"{tasks}\n\n"
            "Please create a practical weekly study schedule (Mon–Sun) that "
            "allocates study time for each course and leaves room to complete "
            "the tasks before their deadlines. Be specific about time blocks."
        )
        self._run_in_thread(
            prompt,
            output_widget=self._schedule_output,
            button=self._schedule_btn,
            busy_text="⏳  Building schedule…",
        )

    def _send_chat(self) -> None:
        """Send a free-form message to the AI."""
        text = self._chat_input.text().strip()
        if not text:
            return
        self._chat_input.clear()
        self._chat_display.appendPlainText(f"You: {text}\n")
        self._chat_send_btn.setEnabled(False)

        context = (
            f"Student's courses:\n{self._course_summary()}\n\n"
            f"Student's pending tasks:\n{self._task_summary()}"
        )
        prompt = f"{context}\n\nStudent asks: {text}"
        client = self._get_client()

        def _worker() -> None:
            try:
                reply = client.chat(prompt, system=self._SYSTEM_PROMPT)
            except RuntimeError as exc:
                reply = f"⚠ Error: {exc}"

            def _done() -> None:
                self._chat_display.appendPlainText(f"AI: {reply}\n")
                self._chat_send_btn.setEnabled(True)
                self.status_message.emit("AI replied.")

            QTimer.singleShot(0, _done)

        threading.Thread(target=_worker, daemon=True).start()


class PomodoroPage(QWidget):
    """Focus Timer page — a Pomodoro-style countdown timer.

    Cycles through work sessions (default 25 min) and short breaks (5 min).
    Tracks how many sessions the user has completed in the current sitting.
    Uses QTimer for the countdown so the UI stays fully responsive.
    """

    status_message = pyqtSignal(str)

    # Default durations in minutes
    DEFAULT_WORK_MIN = 25
    DEFAULT_BREAK_MIN = 5

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)

        self._work_minutes = self.DEFAULT_WORK_MIN
        self._break_minutes = self.DEFAULT_BREAK_MIN
        self._seconds_left = self._work_minutes * 60
        self._is_running = False
        self._is_break = False
        self._sessions_done = 0

        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)

        # ── Top bar ──────────────────────────────────────────────────────────
        top_bar = QFrame()
        top_bar.setObjectName("mainTopBar")
        top_bar.setAutoFillBackground(True)
        title_lbl = QLabel("Focus Timer")
        title_lbl.setObjectName("mainTitle")
        subtitle_lbl = QLabel("Stay focused. Take breaks. Get things done.")
        subtitle_lbl.setObjectName("mainSubtitle")
        title_col = QVBoxLayout()
        title_col.setContentsMargins(0, 0, 0, 0)
        title_col.setSpacing(2)
        title_col.addWidget(title_lbl)
        title_col.addWidget(subtitle_lbl)
        title_wrap = QWidget()
        title_wrap.setLayout(title_col)
        top_layout = QHBoxLayout(top_bar)
        top_layout.setContentsMargins(16, 14, 16, 14)
        top_layout.addWidget(title_wrap)
        top_layout.addStretch(1)

        # ── Timer card ───────────────────────────────────────────────────────
        card = QFrame()
        card.setObjectName("pomodoroCard")
        effect = QGraphicsDropShadowEffect(card)
        effect.setBlurRadius(26)
        effect.setXOffset(0)
        effect.setYOffset(8)
        effect.setColor(QColor(16, 24, 40, 26))
        card.setGraphicsEffect(effect)

        self._mode_label = QLabel("FOCUS SESSION")
        self._mode_label.setObjectName("pomodoroMode")
        self._mode_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self._clock_label = QLabel(self._format_time(self._seconds_left))
        self._clock_label.setObjectName("pomodoroClock")
        self._clock_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        self._progress = QProgressBar()
        self._progress.setRange(0, self._work_minutes * 60)
        self._progress.setValue(self._work_minutes * 60)
        self._progress.setTextVisible(False)
        self._progress.setFixedHeight(10)

        self._sessions_label = QLabel("Sessions completed today: 0")
        self._sessions_label.setObjectName("pomodoroSessions")
        self._sessions_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)

        # Controls
        self._start_btn = QPushButton("▶  Start")
        self._start_btn.setProperty("variant", "primary")
        self._start_btn.setFixedSize(160, 52)

        self._reset_btn = QPushButton("↺  Reset")
        self._reset_btn.setProperty("variant", "secondary")
        self._reset_btn.setFixedSize(120, 52)

        self._skip_btn = QPushButton("⏭  Skip")
        self._skip_btn.setProperty("variant", "secondary")
        self._skip_btn.setFixedSize(120, 52)

        btn_row = QHBoxLayout()
        btn_row.addStretch(1)
        btn_row.addWidget(self._reset_btn)
        btn_row.addWidget(self._start_btn)
        btn_row.addWidget(self._skip_btn)
        btn_row.addStretch(1)

        # Duration settings
        settings_row = QHBoxLayout()
        settings_row.addStretch(1)
        settings_row.addWidget(QLabel("Work (min):"))
        self._work_spin = QSpinBox()
        self._work_spin.setRange(1, 90)
        self._work_spin.setValue(self._work_minutes)
        self._work_spin.setFixedWidth(70)
        settings_row.addWidget(self._work_spin)
        settings_row.addSpacing(20)
        settings_row.addWidget(QLabel("Break (min):"))
        self._break_spin = QSpinBox()
        self._break_spin.setRange(1, 30)
        self._break_spin.setValue(self._break_minutes)
        self._break_spin.setFixedWidth(70)
        settings_row.addWidget(self._break_spin)
        settings_row.addStretch(1)

        card_layout = QVBoxLayout(card)
        card_layout.setContentsMargins(40, 36, 40, 36)
        card_layout.setSpacing(18)
        card_layout.addWidget(self._mode_label)
        card_layout.addWidget(self._clock_label)
        card_layout.addWidget(self._progress)
        card_layout.addWidget(self._sessions_label)
        card_layout.addSpacing(8)
        card_layout.addLayout(btn_row)
        card_layout.addSpacing(8)
        card_layout.addLayout(settings_row)

        scroll_content = QWidget()
        scroll_layout = QVBoxLayout(scroll_content)
        scroll_layout.addStretch(1)
        scroll_layout.addWidget(card, alignment=Qt.AlignmentFlag.AlignHCenter)
        scroll_layout.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(scroll_content)

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(top_bar)
        root.addWidget(scroll, 1)

        # Connections
        self._start_btn.clicked.connect(self._toggle)
        self._reset_btn.clicked.connect(self._reset)
        self._skip_btn.clicked.connect(self._skip)
        self._work_spin.valueChanged.connect(self._on_settings_changed)
        self._break_spin.valueChanged.connect(self._on_settings_changed)

        # Space bar shortcut to start/pause
        QShortcut(QKeySequence(Qt.Key.Key_Space), self, activated=self._toggle)

    # ── Helpers ──────────────────────────────────────────────────────────────

    @staticmethod
    def _format_time(seconds: int) -> str:
        """Convert a raw second count to MM:SS display string."""
        m, s = divmod(max(0, seconds), 60)
        return f"{m:02d}:{s:02d}"

    def _total_seconds(self) -> int:
        """Return the total seconds for the current phase (work or break)."""
        return (self._break_minutes if self._is_break else self._work_minutes) * 60

    def _update_display(self) -> None:
        """Refresh clock label, progress bar, and mode label."""
        self._clock_label.setText(self._format_time(self._seconds_left))
        total = self._total_seconds()
        self._progress.setRange(0, total)
        self._progress.setValue(self._seconds_left)
        if self._is_break:
            self._mode_label.setText("☕  SHORT BREAK")
        else:
            self._mode_label.setText("🎯  FOCUS SESSION")
        self._sessions_label.setText(f"Sessions completed today: {self._sessions_done}")

    # ── Slots ─────────────────────────────────────────────────────────────────

    def _tick(self) -> None:
        """Called every second by QTimer. Counts down and switches phases."""
        self._seconds_left -= 1
        self._update_display()
        if self._seconds_left <= 0:
            self._timer.stop()
            self._is_running = False
            if not self._is_break:
                self._sessions_done += 1
                self.status_message.emit(
                    f"Focus session complete! Session #{self._sessions_done}. Take a break."
                )
                QMessageBox.information(
                    self,
                    "Session Complete",
                    f"Great work! Focus session #{self._sessions_done} done.\n"
                    "Time for a short break.",
                )
                self._is_break = True
            else:
                self.status_message.emit("Break over — ready for the next session!")
                QMessageBox.information(
                    self,
                    "Break Over",
                    "Break finished. Ready for the next focus session?",
                )
                self._is_break = False
            self._seconds_left = self._total_seconds()
            self._start_btn.setText("▶  Start")
            self._update_display()

    def _toggle(self) -> None:
        """Start or pause the timer."""
        if self._is_running:
            self._timer.stop()
            self._is_running = False
            self._start_btn.setText("▶  Resume")
            self.status_message.emit("Timer paused.")
        else:
            self._timer.start()
            self._is_running = True
            self._start_btn.setText("⏸  Pause")
            phase = "break" if self._is_break else "focus session"
            self.status_message.emit(f"Timer started — {phase}.")

    def _reset(self) -> None:
        """Stop and reset the current phase back to full duration."""
        self._timer.stop()
        self._is_running = False
        self._is_break = False
        self._seconds_left = self._work_minutes * 60
        self._start_btn.setText("▶  Start")
        self._update_display()
        self.status_message.emit("Timer reset.")

    def _skip(self) -> None:
        """Skip the current phase and move to the next one immediately."""
        self._timer.stop()
        self._is_running = False
        if not self._is_break:
            self._sessions_done += 1
            self._is_break = True
        else:
            self._is_break = False
        self._seconds_left = self._total_seconds()
        self._start_btn.setText("▶  Start")
        self._update_display()
        self.status_message.emit("Skipped to next phase.")

    def _on_settings_changed(self) -> None:
        """Apply new work/break durations (only takes effect after a reset)."""
        self._work_minutes = self._work_spin.value()
        self._break_minutes = self._break_spin.value()
        if not self._is_running:
            self._seconds_left = self._total_seconds()
            self._update_display()


class AnimatedStack(QStackedWidget):
    """QStackedWidget with a smooth cross-fade transition between app pages.

    Uses a single full-size overlay widget that fades out after the underlying
    stack has already switched — this avoids the two crash causes of the
    previous approach:
      1. super() inside a nested closure (RuntimeError in Python)
      2. QGraphicsEffect on stacked child widgets (macOS crash when dialogs open)

    Auth pages (indices 0-2) switch instantly.
    """

    DURATION_MS   = 260
    EASING        = QEasingCurve.Type.OutCubic
    AUTH_BOUNDARY = 3

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._animating = False

        # Solid overlay the same colour as the app background.
        # We fade it from opaque → transparent to reveal the new page.
        self._overlay = QWidget(self)
        self._overlay.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self._overlay.setStyleSheet("background: #f6f7fb;")
        self._overlay.hide()

        self._overlay_effect = QGraphicsOpacityEffect(self._overlay)
        self._overlay.setGraphicsEffect(self._overlay_effect)

        self._fade_anim = QPropertyAnimation(self._overlay_effect, b"opacity", self)
        self._fade_anim.setDuration(self.DURATION_MS)
        self._fade_anim.setEasingCurve(self.EASING)
        self._fade_anim.finished.connect(self._on_fade_done)

    def resizeEvent(self, event: Any) -> None:  # type: ignore[override]
        super().resizeEvent(event)
        self._overlay.setGeometry(0, 0, self.width(), self.height())

    def setCurrentIndex(self, index: int) -> None:  # type: ignore[override]
        current = self.currentIndex()

        # Skip animation: same page, already animating, or auth boundary
        if (
            self._animating
            or index == current
            or index < self.AUTH_BOUNDARY
            or current < self.AUTH_BOUNDARY
        ):
            super().setCurrentIndex(index)
            return

        self._animating = True

        # 1. Cover the outgoing page with an opaque overlay instantly
        self._overlay.setGeometry(0, 0, self.width(), self.height())
        self._overlay_effect.setOpacity(1.0)
        self._overlay.show()
        self._overlay.raise_()

        # 2. Switch the page underneath (invisible while overlay is opaque)
        super().setCurrentIndex(index)

        # 3. Fade the overlay away to reveal the new page
        self._fade_anim.setStartValue(1.0)
        self._fade_anim.setEndValue(0.0)
        self._fade_anim.start()

    def _on_fade_done(self) -> None:
        """Hide the overlay and release the animation lock."""
        self._overlay.hide()
        self._animating = False


class MainWindow(QMainWindow):
    """Top-level application window.

    Owns the navigation sidebar, the ``QStackedWidget`` page container, the
    menu bar, and all file I/O operations.  Delegates data management to
    ``DataStore`` and authentication to ``AuthManager``.
    """

    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("Student Life Manager")
        self.resize(1100, 650)

        self.status = QStatusBar()
        self.setStatusBar(self.status)

        self.settings = QSettings()
        self.auth = AuthManager(self.settings, self)
        self.store = DataStore(self)
        self.store.status_message.connect(lambda m: self.status.showMessage(m, 5000))
        self.store.path_changed.connect(self._on_current_file_changed)
        self.store.dirty_changed.connect(lambda *_: self._on_current_file_changed(str(self.store.current_path() or "")))
        self.auth.current_user_changed.connect(lambda *_: self._update_ui_state())

        self.nav = QListWidget()
        self.nav.addItems([
            "Main", "Tasks", "Courses", "Notes",
            "Conversations", "Tracker", "Focus Timer", "AI Assistant",
        ])
        self.nav.setFixedWidth(180)

        self.stack = AnimatedStack()
        self.welcome_page = WelcomePage(self)
        self.login_page = LoginPage(self.auth, self)
        self.signup_page = SignupPage(self.auth, self)
        self.main_page = MainPage(self.store, self.auth, self.settings, self)
        self.tasks_page = TasksPage(self.store, self)
        self.courses_page = CoursesPage(self.store, self)
        self.notes_page = NotesPage(self.store, self.auth, self.settings, self)
        self.conversations_page = ConversationsPage(self.store, self.auth, self)
        self.stats_page = StatsPage(self.store, self)
        self.pomodoro_page = PomodoroPage(self)
        self.ai_page = AIAssistantPage(self.store, self.auth, self.settings, self)
        self.stack.addWidget(self.welcome_page)
        self.stack.addWidget(self.login_page)
        self.stack.addWidget(self.signup_page)
        self.stack.addWidget(self.main_page)
        self.stack.addWidget(self.tasks_page)
        self.stack.addWidget(self.courses_page)
        self.stack.addWidget(self.notes_page)
        self.stack.addWidget(self.conversations_page)
        self.stack.addWidget(self.stats_page)
        self.stack.addWidget(self.pomodoro_page)
        self.stack.addWidget(self.ai_page)
        self._main_page_base = 3

        container = QWidget()
        container_layout = QHBoxLayout(container)
        container_layout.setContentsMargins(8, 8, 8, 8)
        container_layout.addWidget(self.nav)
        container_layout.addWidget(self.stack, 1)
        self.setCentralWidget(container)

        self.tasks_page.status_message.connect(lambda m: self.status.showMessage(m, 5000))
        self.courses_page.status_message.connect(lambda m: self.status.showMessage(m, 5000))
        self.main_page.status_message.connect(lambda m: self.status.showMessage(m, 5000))
        self.notes_page.status_message.connect(lambda m: self.status.showMessage(m, 5000))
        self.conversations_page.status_message.connect(lambda m: self.status.showMessage(m, 5000))
        self.stats_page.status_message.connect(lambda m: self.status.showMessage(m, 5000))
        self.pomodoro_page.status_message.connect(lambda m: self.status.showMessage(m, 5000))
        self.ai_page.status_message.connect(lambda m: self.status.showMessage(m, 5000))
        self.main_page.logout_requested.connect(self._logout)
        self.main_page.open_notes_requested.connect(lambda: self.nav.setCurrentRow(3))
        self.main_page.open_chat_requested.connect(lambda: self.nav.setCurrentRow(4))
        self.tasks_page.open_requested.connect(self.open_file)
        self.tasks_page.save_requested.connect(self.save_file)
        self.tasks_page.save_as_requested.connect(self.save_file_as)

        self.nav.currentRowChanged.connect(self._on_nav_changed)
        self.stack.currentChanged.connect(self._on_page_changed)
        self.welcome_page.login_requested.connect(lambda: self.stack.setCurrentIndex(1))
        self.welcome_page.signup_requested.connect(lambda: self.stack.setCurrentIndex(2))
        self.login_page.signup_requested.connect(lambda: self.stack.setCurrentIndex(2))
        self.signup_page.login_requested.connect(lambda: self.stack.setCurrentIndex(1))
        self.login_page.back_requested.connect(lambda: self.stack.setCurrentIndex(0))
        self.signup_page.back_requested.connect(lambda: self.stack.setCurrentIndex(0))
        self.login_page.logged_in.connect(lambda _: self._enter_app())
        self.signup_page.signed_up.connect(lambda _: self._enter_app())

        self._build_menu()
        self._restore_settings()
        self.tasks_page._rebuild_table()
        self._update_ui_state()
        self._apply_ui_settings()

    def _build_menu(self) -> None:
        file_menu = self.menuBar().addMenu("File")

        new_action = QAction("New", self)
        new_action.setShortcut(QKeySequence.StandardKey.New)
        new_action.triggered.connect(self.new_file)
        file_menu.addAction(new_action)

        open_action = QAction("Open…", self)
        open_action.setShortcut(QKeySequence.StandardKey.Open)
        open_action.triggered.connect(self.open_file)
        file_menu.addAction(open_action)

        save_action = QAction("Save", self)
        save_action.setShortcut(QKeySequence.StandardKey.Save)
        save_action.triggered.connect(self.save_file)
        file_menu.addAction(save_action)

        save_as_action = QAction("Save As…", self)
        save_as_action.setShortcut(QKeySequence.StandardKey.SaveAs)
        save_as_action.triggered.connect(self.save_file_as)
        file_menu.addAction(save_as_action)

        file_menu.addSeparator()

        logout_action = QAction("Log out", self)
        logout_action.triggered.connect(self._logout)
        file_menu.addAction(logout_action)

        settings_action = QAction("Settings…", self)
        settings_action.setShortcut(QKeySequence("Ctrl+,"))
        settings_action.triggered.connect(self._open_settings)
        file_menu.addAction(settings_action)

        exit_action = QAction("Quit", self)
        exit_action.setShortcut(QKeySequence.StandardKey.Quit)
        exit_action.triggered.connect(self.close)
        file_menu.addAction(exit_action)

        # Navigation menu with keyboard shortcuts
        nav_menu = self.menuBar().addMenu("Go")
        nav_items = [
            ("Main",          "Ctrl+1"),
            ("Tasks",         "Ctrl+2"),
            ("Courses",       "Ctrl+3"),
            ("Notes",         "Ctrl+4"),
            ("Conversations", "Ctrl+5"),
            ("Tracker",       "Ctrl+6"),
            ("Focus Timer",   "Ctrl+7"),
            ("AI Assistant",  "Ctrl+8"),
        ]
        for i, (label, shortcut) in enumerate(nav_items):
            act = QAction(label, self)
            act.setShortcut(QKeySequence(shortcut))
            act.triggered.connect(lambda checked=False, row=i: self._go_to_page(row))
            nav_menu.addAction(act)

        # Help menu
        help_menu = self.menuBar().addMenu("Help")
        tour_action = QAction("Take the Tour…", self)
        tour_action.triggered.connect(self._show_tour)
        help_menu.addAction(tour_action)

        self._file_actions = {
            "new": new_action,
            "open": open_action,
            "save": save_action,
            "save_as": save_as_action,
            "logout": logout_action,
            "settings": settings_action,
        }

    def _go_to_page(self, row: int) -> None:
        """Navigate to a main-app page by nav index (0–7). No-op when not logged in."""
        if not self.auth.current_user():
            return
        row = max(0, min(7, row))
        self.nav.setCurrentRow(row)
        self.stack.setCurrentIndex(self._main_page_base + row)

    def _open_settings(self) -> None:
        username = self.auth.current_user()
        if not username:
            self.stack.setCurrentIndex(1)
            return
        dlg = SettingsDialog(self, settings=self.settings, username=username)
        dlg.settings_saved.connect(self._apply_ui_settings)
        dlg.exec()

    def _apply_ui_settings(self) -> None:
        username = self.auth.current_user()
        accent = self.settings.value(_scoped_key(username, "ui/accent"))
        accent = accent if isinstance(accent, str) and accent.strip() else DEFAULT_ACCENT
        font_size = self.settings.value(_scoped_key(username, "ui/fontSize"))
        try:
            font_size_int = int(font_size)
        except Exception:
            font_size_int = DEFAULT_FONT_SIZE
        font_size_int = _clamp_int(font_size_int, MIN_FONT_SIZE, MAX_FONT_SIZE)

        base = _read_base_qss()
        overrides = _build_overrides_qss(accent=accent, font_size_px=font_size_int)
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(base + "\n" + overrides)
            current_font = app.font()
            current_font.setPointSize(font_size_int)
            app.setFont(QFont(current_font.family(), font_size_int))
        self.main_page.refresh()

    def _logout(self) -> None:
        if not self._maybe_save():
            return
        self.store.reset()
        self.auth.logout()
        self.stack.setCurrentIndex(0)
        self._update_ui_state()
        self._apply_ui_settings()

    def _enter_app(self) -> None:
        self.stack.setCurrentIndex(self._main_page_base)
        username = self.auth.current_user()
        if username:
            self.status.showMessage(f"Logged in as {username}", 5000)
        self._update_ui_state()
        self._apply_ui_settings()
        self._load_last_file_for_user()
        # Show tour for first-time users (per account)
        QTimer.singleShot(300, self._maybe_show_tour)

    def _maybe_show_tour(self) -> None:
        """Show the welcome tour if this user has not completed it yet."""
        username = self.auth.current_user()
        key = _scoped_key(username, "tutorial_completed")
        completed = self.settings.value(key)
        if completed in (True, "true", "1", 1):
            return
        self._show_tour()

    def _show_tour(self) -> None:
        """Launch the welcome tour dialog and mark it completed on close."""
        dlg = WelcomeTourDialog(self)
        dlg.exec()
        username = self.auth.current_user()
        self.settings.setValue(_scoped_key(username, "tutorial_completed"), True)

    def _on_nav_changed(self, row: int) -> None:
        if not self.auth.current_user():
            return
        row = max(0, min(7, row))
        self.stack.setCurrentIndex(self._main_page_base + row)

    def _maybe_save(self) -> bool:
        if not self.store.is_dirty():
            return True
        resp = QMessageBox.question(
            self,
            "Unsaved Changes",
            "Save changes before continuing?",
            QMessageBox.StandardButton.Cancel | QMessageBox.StandardButton.Discard | QMessageBox.StandardButton.Save,
            QMessageBox.StandardButton.Save,
        )
        if resp == QMessageBox.StandardButton.Cancel:
            return False
        if resp == QMessageBox.StandardButton.Save:
            return self.save_file()
        return True

    def new_file(self) -> None:
        if not self._maybe_save():
            return
        self.store.reset()
        self._on_current_file_changed("")

    def open_file(self) -> None:
        if not self.auth.current_user():
            self.stack.setCurrentIndex(1)
            return
        if not self._maybe_save():
            return
        file_path, _ = QFileDialog.getOpenFileName(self, "Open JSON", "", "JSON Files (*.json)")
        if not file_path:
            return
        try:
            self.store.load(Path(file_path))
            self._set_last_file_for_user(file_path)
        except Exception as e:
            QMessageBox.critical(self, "Open Failed", str(e))

    def save_file(self) -> bool:
        if not self.auth.current_user():
            self.stack.setCurrentIndex(1)
            return False
        path = self.store.current_path()
        if not path:
            return self.save_file_as()
        try:
            self.store.save(path)
            self._set_last_file_for_user(str(path))
            return True
        except Exception as e:
            QMessageBox.critical(self, "Save Failed", str(e))
            return False

    def save_file_as(self) -> bool:
        if not self.auth.current_user():
            self.stack.setCurrentIndex(1)
            return False
        file_path, _ = QFileDialog.getSaveFileName(self, "Save JSON", "", "JSON Files (*.json)")
        if not file_path:
            return False
        path = Path(file_path)
        if path.suffix.lower() != ".json":
            path = path.with_suffix(".json")
        try:
            self.store.save(path)
            self._set_last_file_for_user(str(path))
            return True
        except Exception as e:
            QMessageBox.critical(self, "Save Failed", str(e))
            return False

    def _on_current_file_changed(self, path: str) -> None:
        suffix = Path(path).name if path else "Untitled"
        dirty = " *" if self.store.is_dirty() else ""
        self.setWindowTitle(f"Student Life Manager — {suffix}{dirty}")

    def _restore_settings(self) -> None:
        geometry = self.settings.value("windowGeometry")
        if geometry:
            try:
                self.restoreGeometry(geometry)
            except Exception:
                pass
        state = self.settings.value("windowState")
        if state:
            try:
                self.restoreState(state)
            except Exception:
                pass
        self.nav.setCurrentRow(0)
        if self.auth.current_user():
            self._enter_app()
            main_page = self.settings.value("lastMainPage")
            try:
                main_row = int(main_page)
            except Exception:
                main_row = 0
            main_row = max(0, min(7, main_row))
            self.nav.setCurrentRow(main_row)
            self.stack.setCurrentIndex(self._main_page_base + main_row)
        else:
            self.stack.setCurrentIndex(0)

    def _on_page_changed(self, index: int) -> None:
        self._update_ui_state()

    def closeEvent(self, event: QCloseEvent) -> None:
        if not self._maybe_save():
            event.ignore()
            return
        self.settings.setValue("windowGeometry", self.saveGeometry())
        self.settings.setValue("windowState", self.saveState())
        if self.stack.currentIndex() >= self._main_page_base:
            self.settings.setValue("lastMainPage", self.stack.currentIndex() - self._main_page_base)
        event.accept()

    def _update_ui_state(self) -> None:
        logged_in = bool(self.auth.current_user())
        idx = self.stack.currentIndex()
        self.nav.setVisible(logged_in and idx >= self._main_page_base)
        if logged_in and idx < self._main_page_base:
            self.stack.setCurrentIndex(self._main_page_base)
        if hasattr(self, "_file_actions"):
            self._file_actions["new"].setEnabled(logged_in)
            self._file_actions["open"].setEnabled(logged_in)
            self._file_actions["save"].setEnabled(logged_in)
            self._file_actions["save_as"].setEnabled(logged_in)
            self._file_actions["logout"].setEnabled(logged_in)
            self._file_actions["settings"].setEnabled(logged_in)
        if logged_in:
            self._on_current_file_changed(str(self.store.current_path() or ""))
        else:
            self.setWindowTitle("Student Life Manager")

    def _user_key(self, suffix: str) -> str:
        username = self.auth.current_user()
        return f"users/{username}/{suffix}" if username else suffix

    def _set_last_file_for_user(self, path: str) -> None:
        self.settings.setValue(self._user_key("lastFile"), path)

    def _load_last_file_for_user(self) -> None:
        last_file = self.settings.value(self._user_key("lastFile"))
        if isinstance(last_file, str) and last_file.strip() and Path(last_file).exists():
            try:
                self.store.load(Path(last_file))
            except Exception:
                pass


def main() -> int:
    app = QApplication(sys.argv)
    QApplication.setOrganizationName(APP_ORG)
    QApplication.setApplicationName(APP_ORG)
    qss_path = Path(__file__).with_name("style.qss")
    if qss_path.exists():
        app.setStyleSheet(qss_path.read_text(encoding="utf-8"))
    win = MainWindow()
    win.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
