# Student Life Manager

A desktop application built with **Python + PyQt6** that helps students manage
courses, tasks, deadlines, notes, and class conversations — all in one place.

---

## Screenshots

> Place your screenshots in a `screenshots/` folder and update the paths below.

| Welcome screen | Main dashboard | Task manager |
|---|---|---|
| ![welcome](screenshots/welcome.png) | ![dashboard](screenshots/dashboard.png) | ![tasks](screenshots/tasks.png) |

| Tracker | Focus Timer | AI Assistant |
|---|---|---|
| ![tracker](screenshots/tracker.png) | ![timer](screenshots/timer.png) | ![ai](screenshots/ai.png) |

---

## Features

### Pages (8 total)

| # | Page | What you can do |
|---|---|---|
| 1 | **Main / Dashboard** | Class schedule, calendar with tasks pinned to dates, overall completion bar, Notes and Conversations previews, web search bar |
| 2 | **Tasks** | Add, edit, delete, search, and filter tasks; track progress per task; export to CSV |
| 3 | **Courses** | Add, edit, and delete courses with code, title, instructor, and schedule |
| 4 | **Notes** | Write and save notes, export to PDF, sync to Notion |
| 5 | **Conversations** | Local message log with sender name and timestamp |
| 6 | **Tracker** | Live bar charts — tasks by status, priority, and kind; summary stat cards; overall progress bar |
| 7 | **Focus Timer** | Pomodoro-style countdown with adjustable work/break durations and session counter |
| 8 | **AI Assistant** | Priority Suggester, Study Schedule Optimizer, and free-form chat — powered by Ollama or OpenAI |

### Authentication
- Sign up with a username and password (min 6 characters, letters/numbers/`_`/`-` only)
- Passwords hashed with **PBKDF2-HMAC-SHA256** (150 000 iterations, random salt per user)
- Per-user data isolation — all settings and the last-opened file are scoped to each account

### Data persistence
- All data saved to a **JSON file** you choose via File → Save / Open
- Last opened file remembered per user and reloaded automatically on next login
- Unsaved-changes guard prompts before closing, logging out, or opening a new file

### CSV Export
- Export the tasks currently visible in the table (respects active filters) to a `.csv` file
- Headers: Title, Details, Due, Kind, Status, Priority, Progress

### AI Assistant
- **Backend**: Ollama (local, free) or OpenAI (requires API key) — configured in Settings → AI
- **Priority Suggester** — reads your pending tasks and deadlines, returns a numbered priority list with reasoning
- **Schedule Optimizer** — reads your courses and tasks, builds a Mon–Sun study plan with time blocks
- **Free Chat** — open-ended conversation; the AI always has your courses and tasks as context
- All AI calls run on a background thread — the UI never freezes

### Focus Timer (Pomodoro)
- Configurable work duration (default 25 min) and break duration (default 5 min)
- Start / Pause, Reset, and Skip buttons
- Session counter tracks completed focus sessions
- Pop-up notification at the end of each phase
- Press **Space** to start/pause without touching the mouse

### Tracker (Statistics)
- Four summary cards: Total Tasks, Completed, Overdue, Courses
- Three bar charts drawn with `QPainter` (no external charting library):
  - Tasks by Status — grey / amber / green
  - Tasks by Priority — blue / amber / red
  - Tasks by Kind — blue / purple / grey
- Charts update live via `DataStore` signals

### Welcome Tour
- 11-step guided tour shown automatically on first login per account
- Covers every page, feature, and keyboard shortcut
- Stored per-user as `tutorial_completed` in `QSettings` — shows only once
- Re-launchable any time from **Help → Take the Tour…**

### Animated Page Transitions
- Smooth **slide + fade** animation between app pages (280 ms, `OutCubic` easing)
- Direction-aware: navigating forward slides from the right, backward from the left
- Auth pages switch instantly; animation guard prevents queuing on fast clicks

### Appearance & Settings
- Accent colour picker (any hex colour)
- Font size (12 – 22 px)
- Toggle individual dashboard panels on/off
- Notion integration (token + page ID)
- AI backend configuration (Ollama / OpenAI, model name, API key)

### Keyboard Shortcuts

| Shortcut | Action |
|---|---|
| `Ctrl+N` | New file |
| `Ctrl+O` | Open file |
| `Ctrl+S` | Save file / Save notes |
| `Ctrl+Shift+S` | Save As |
| `Ctrl+,` | Open Settings |
| `Ctrl+Q` | Quit |
| `Ctrl+1` | Go to Main |
| `Ctrl+2` | Go to Tasks |
| `Ctrl+3` | Go to Courses |
| `Ctrl+4` | Go to Notes |
| `Ctrl+5` | Go to Conversations |
| `Ctrl+6` | Go to Tracker |
| `Ctrl+7` | Go to Focus Timer |
| `Ctrl+8` | Go to AI Assistant |
| `Delete` | Delete selected task or course |
| `Return` | Edit selected task or course |
| `Space` | Start / pause Focus Timer |

---

## Requirements

- Python 3.11 or later
- PyQt6

```bash
pip install PyQt6
```

### Optional — AI features

**Ollama (free, local):**
```bash
# Install from https://ollama.com, then:
ollama pull llama3
ollama serve        # starts on http://localhost:11434
```

**OpenAI:**
Paste your `sk-…` key in Settings → AI and set backend to `openai`.

---

## Running the app

```bash
python3 main.py
```

`style.qss` must be in the same directory as `main.py`.

---

## Sample data

A sample JSON file `sample_data.json` is included. To load it:

1. Log in or create an account.
2. Go to **File → Open…** and select `sample_data.json`.

---

## Project structure

```
Final Project/
├── main.py           # All application source code (~3 960 lines)
├── style.qss         # Qt stylesheet — full custom theme
├── sample_data.json  # Sample courses, tasks, and notes
├── README.md         # This file
└── screenshots/      # Screenshots for the README
```

---

## PyQt knowledge points used

| Concept | Where it appears |
|---|---|
| `QMainWindow` + `QStatusBar` | `MainWindow` — app frame and status messages |
| `QStackedWidget` (subclassed) | `AnimatedStack` — page navigation with slide-fade transitions |
| `QPropertyAnimation` | `AnimatedStack` — four simultaneous animations per page switch |
| `QGraphicsOpacityEffect` | `AnimatedStack` — fade in/out during transitions |
| `QEasingCurve` | `AnimatedStack` — `OutCubic` deceleration |
| `QDialog` + `QFormLayout` | `TaskDialog`, `CourseDialog`, `SettingsDialog`, `WelcomeTourDialog` |
| `QStandardItemModel` + `QTableView` | Tasks and Courses tables |
| `QSortFilterProxyModel` | `TasksFilterModel` — live search and filter |
| `QSettings` | Per-user persistence (accent, font, panels, Notion, AI config, tutorial flag) |
| `QProgressBar` | Dashboard completion bar and Tracker page |
| `QCalendarWidget` | Date picker on the dashboard |
| `QPainter` | `BarChartWidget` — custom bar charts with no external library |
| `QGraphicsDropShadowEffect` | Card shadows on dashboard panels |
| `pyqtSignal` / slot | `DataStore` signals wired to all UI refresh methods |
| `QTimer.singleShot` | Thread-safe UI updates from background workers |
| `threading.Thread` | Notion sync, AI requests — UI never blocks |
| `QPrinter` + `QTextDocument` | PDF export of notes |
| `QKeySequence` + `QShortcut` | Keyboard shortcuts for all major actions |
| `QColorDialog` | Accent colour picker in Settings |
| `QDesktopServices.openUrl` | Web search via DuckDuckGo |
| `csv` module | CSV export of filtered task list |
| Stylesheet (`style.qss`) | Full custom theme — `primary`, `secondary`, `danger`, `link` variants |

---

## Grading checklist

- [x] `QMainWindow` as the main application frame
- [x] 8 major functional pages (exceeds the 3-page minimum)
- [x] Add / Edit / Delete / View records (tasks and courses)
- [x] Save and load data from JSON files
- [x] Table and list widgets (`QTableView`, `QListWidget`)
- [x] Dialog windows (`TaskDialog`, `CourseDialog`, `SettingsDialog`, `WelcomeTourDialog`)
- [x] User feedback via status bar and `QMessageBox`
- [x] Proper layouts (no fixed coordinates)
- [x] Form input validation (required fields, password rules, username rules)
- [x] Search and filter (Tasks page)
- [x] `QSettings` persistence
- [x] Progress display (`QProgressBar`)
- [x] Signal-slot interaction throughout
- [x] Background task (`threading.Thread` for Notion sync and AI requests)
- [x] Stylesheets and theme switching *(stretch goal)*
- [x] Keyboard shortcuts *(stretch goal)*
- [x] Import / export — JSON open/save, PDF export, CSV export *(stretch goal)*
- [x] Charts / data visualisation — custom `QPainter` bar charts *(stretch goal)*
- [x] Background processing — `threading.Thread` for all network calls *(stretch goal)*
- [x] Animated page transitions *(stretch goal)*
- [x] AI integration — Ollama / OpenAI priority and schedule suggestions *(stretch goal)*
- [x] First-run welcome tour *(stretch goal)*

---

## Short report

The application is structured around three layers:

**Data layer** — `Task` and `Course` are immutable `dataclass` objects.
`DataStore` owns all mutable state and broadcasts fine-grained signals
(`tasks_changed`, `courses_changed`, `notes_changed`, `chat_changed`) so only
the relevant UI sections refresh on each change.

**Auth layer** — `AuthManager` stores PBKDF2-hashed credentials in `QSettings`
and scopes every setting under `users/<username>/` so multiple accounts on the
same machine stay fully isolated.

**UI layer** — Each page is a self-contained `QWidget` that connects to
`DataStore` signals. `MainWindow` owns the `AnimatedStack` and the nav sidebar,
and delegates file I/O, settings, and the welcome tour to dedicated helpers.

All network calls (Notion sync, AI requests) run on daemon `threading.Thread`
instances and post results back to the main thread via `QTimer.singleShot(0, …)`,
which is the correct pattern for thread-safe PyQt UI updates.

The `AnimatedStack` subclass overrides `setCurrentIndex` to play four
simultaneous `QPropertyAnimation` instances (slide + fade in, slide + fade out)
without requiring any changes to the rest of the codebase — every existing
`self.stack.setCurrentIndex(n)` call benefits automatically.

The `BarChartWidget` on the Tracker page uses raw `QPainter` calls to draw
vertical bars, value labels, and category labels — demonstrating custom painting
without any third-party charting library.
# Final-Project
