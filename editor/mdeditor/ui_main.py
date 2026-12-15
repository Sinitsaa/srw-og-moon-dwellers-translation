"""Main window of the Moon Dwellers translation workbench."""
import os
import re
import threading
import time

from PySide6.QtCore import QAbstractTableModel, QModelIndex, QObject, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QBrush, QColor, QFont, QKeySequence, QShortcut
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDockWidget,
                               QFileDialog, QFormLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel,
                               QLineEdit, QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPlainTextEdit,
                               QProgressBar, QPushButton, QScrollArea, QSplitter, QStatusBar, QTableView,
                               QTableWidget, QTableWidgetItem, QTabWidget, QTreeWidget, QTreeWidgetItem,
                               QVBoxLayout, QWidget)

from . import builder as BLD
from . import checks, fontcache, glossary, project, settings as S, story
from .ui_map import MissionMap
from .ui_widgets import Preview, TagHighlighter, WidthBars, progress_color

FORMAT_NOTES = {
    "LDBI": "диалог сцены · перенос строки = @ · до 3 строк, 832 px",
    "BMD": "боевая реплика · перенос = «/　» · до 3 строк, 800 px",
    "FIXH": "таблица данных / библиотека · перенос = новая строка",
    "LOGO": "скрипт карты · перенос = @",
    "ELF": "строка EBOOT · перенос = @",
    "MTI": "название местности · «название@заметка», не длиннее 63 байт",
    "CSB": "титры / прокрутка",
    "WTD": "надписи на карте",
}


# ----------------------------------------------------------------------------- background work
class Worker(QThread):
    progress = Signal(int, int, str)
    message = Signal(str)
    done = Signal(object)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args
        self.result = None

    def run(self):
        try:
            self.result = self.fn(self, *self.args)
        except Exception as ex:  # reported to the user
            import traceback
            self.message.emit("ОШИБКА: %s\n%s" % (ex, traceback.format_exc(limit=3)))
            self.result = ex
        self.done.emit(self.result)


class LogBridge(QObject):
    message = Signal(str)


# ----------------------------------------------------------------------------- table model
COLS = ["№", "Кто / где", "JP · оригинал", "EN · основа", "RU · перевод", "!"]


class Row:
    __slots__ = ("e", "speaker", "status")

    def __init__(self, e, speaker):
        self.e, self.speaker, self.status = e, speaker, None


class EntryModel(QAbstractTableModel):
    def __init__(self, main):
        super().__init__()
        self.main = main
        self.sheet = None
        self.rows = []

    def load(self, sheet, rows):
        self.beginResetModel()
        self.sheet, self.rows = sheet, rows
        self.endResetModel()

    def rowCount(self, parent=QModelIndex()):
        return 0 if parent.isValid() else len(self.rows)

    def columnCount(self, parent=QModelIndex()):
        return len(COLS)

    def headerData(self, s, o, role=Qt.DisplayRole):
        if o == Qt.Horizontal and role == Qt.DisplayRole:
            return COLS[s]
        return None

    def status(self, row):
        if row.status is None:
            sh, e = self.sheet, row.e
            if e.get("keep"):
                row.status = ("keep", [])
            elif not sh.is_ru(e):
                row.status = ("ok", []) if sh.done(e) else ("todo", [])
            else:
                m = self.main.checker.measure(sh, e, e["en"])
                row.status = ("bad" if m.problems else ("warn" if m.warnings else "ok"), m.problems + m.warnings)
        return row.status

    def data(self, idx, role=Qt.DisplayRole):
        row = self.rows[idx.row()]
        sh, e, c = self.sheet, row.e, idx.column()
        if role in (Qt.DisplayRole, Qt.ToolTipRole):
            if c == 0:
                return str(e["id"])
            if c == 1:
                return row.speaker
            if c == 2:
                return project.to_edit(sh.fmt, sh.jp(e)).replace("\n", " ⏎ ") if role == Qt.DisplayRole else sh.jp(e)
            if c == 3:
                t = sh.en(e)
                return project.to_edit(sh.fmt, t).replace("\n", " ⏎ ") if role == Qt.DisplayRole else t
            if c == 4:
                t = sh.ru(e)
                return project.to_edit(sh.fmt, t).replace("\n", " ⏎ ") if role == Qt.DisplayRole else t
            if c == 5:
                st, probs = self.status(row)
                if role == Qt.ToolTipRole:
                    return "\n".join(probs) or {"ok": "переведено", "todo": "нет перевода",
                                                "keep": "не переводится (keep)"}.get(st, "")
                return {"ok": "✓", "todo": "", "bad": "⛔", "warn": "⚠", "keep": "—"}[st]
        if role == Qt.ForegroundRole:
            st = self.status(row)[0]
            if c == 5:
                return QBrush({"ok": QColor(40, 150, 60), "bad": QColor(210, 40, 40),
                               "warn": QColor(210, 140, 0)}.get(st, QColor(120, 120, 120)))
            if st == "keep":
                return QBrush(QColor(150, 150, 150))
        if role == Qt.BackgroundRole and c == 4:
            st = self.status(row)[0]
            if st == "todo":
                return QBrush(QColor(255, 248, 225))
            if st == "bad":
                return QBrush(QColor(255, 228, 228))
        return None

    def refresh_row(self, r):
        self.rows[r].status = None
        self.dataChanged.emit(self.index(r, 0), self.index(r, len(COLS) - 1))


# ----------------------------------------------------------------------------- settings dialog
class SettingsDialog(QDialog):
    def __init__(self, parent, settings):
        super().__init__(parent)
        self.setWindowTitle("Настройки путей")
        self.s = settings
        form = QFormLayout(self)
        self.fields = {}
        for key, label, is_dir in (("repo", "Папка проекта перевода", True),
                                   ("work", "Рабочая папка srwmd-work", True),
                                   ("rpcs3", "Папка RPCS3", True),
                                   ("game_usrdir", "Игра: PS3_GAME\\USRDIR", True),
                                   ("font", "Шрифт font.bin (пусто — из srwmd-work)", False)):
            row = QHBoxLayout()
            ed = QLineEdit(settings.get(key, ""))
            b = QPushButton("…")
            b.clicked.connect(lambda _=False, ed=ed, d=is_dir: self.pick(ed, d))
            row.addWidget(ed)
            row.addWidget(b)
            form.addRow(label, row)
            self.fields[key] = ed
        find = QPushButton("Найти игру по настройкам RPCS3")
        find.clicked.connect(self.find_game)
        form.addRow("", find)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        form.addRow(bb)
        self.resize(760, 260)

    def pick(self, ed, is_dir):
        p = QFileDialog.getExistingDirectory(self, "Папка", ed.text()) if is_dir else \
            QFileDialog.getOpenFileName(self, "Файл", ed.text())[0]
        if p:
            ed.setText(os.path.normpath(p))

    def find_game(self):
        g = S.game_from_rpcs3(self.fields["rpcs3"].text())
        if g:
            self.fields["game_usrdir"].setText(g)
        else:
            QMessageBox.information(self, "Игра", "В настройках RPCS3 игра %s не найдена." % S.SERIAL)

    def apply(self):
        for k, ed in self.fields.items():
            self.s[k] = ed.text().strip()
        self.s.save()


# ----------------------------------------------------------------------------- main window
class Main(QMainWindow):
    def __init__(self, settings):
        super().__init__()
        self.settings = settings
        self.prefs = QSettings("SRWMD", "TranslationWorkbench")
        self.project = project.Project(settings)
        self.checker = checks.Checker(self.project)
        self.glossary = glossary.Glossary(settings["repo"])
        self.memory = glossary.Memory(self.project)
        self.gamefont = fontcache.GameFont(settings, settings.state_dir)
        self.story = story.Story(self.project)
        self.log_bridge = LogBridge()
        self.builder = BLD.Builder(settings, self.project, log=self.log_bridge.message.emit)
        self.sheet = None
        self.row = None
        self.loading = False
        self.dirty = False
        self.workers = []
        self.setWindowTitle("SRW OG Moon Dwellers · мастерская перевода")
        self.resize(1650, 980)
        self.setDockOptions(QMainWindow.AllowNestedDocks | QMainWindow.AllowTabbedDocks | QMainWindow.AnimatedDocks)
        self._make_center()
        self._make_files_dock()
        self._make_editor_dock()
        self._make_glossary_dock()
        self._make_search_dock()
        self._make_build_dock()
        self._make_menu()
        self.setStatusBar(QStatusBar())
        self.progress = QProgressBar()
        self.progress.setMaximumWidth(260)
        self.progress.hide()
        self.statusBar().addPermanentWidget(self.progress)
        self.measure_timer = QTimer(self, singleShot=True, interval=150, timeout=self.update_measure)
        self.filter_timer = QTimer(self, singleShot=True, interval=250, timeout=self.apply_filter)
        g, st = self.prefs.value("geometry"), self.prefs.value("dock-state")
        if g is not None:
            self.restoreGeometry(g)
        if st is not None:
            self.restoreState(st)
        else:
            QTimer.singleShot(0, self.default_layout)
        self.fill_file_trees()
        self.start_background()
        probs = settings.problems()
        if probs:
            QTimer.singleShot(300, lambda: self.statusBar().showMessage("Настройки: " + "; ".join(probs), 15000))

    # ------------------------------------------------------------------ layout
    def default_layout(self):
        self.resizeDocks([self.files_dock, self.editor_dock], [320, 540], Qt.Horizontal)
        self.resizeDocks([self.search_dock], [200], Qt.Vertical)

    def _dock(self, title, name, widget, area):
        d = QDockWidget(title, self)
        d.setObjectName(name)
        d.setWidget(widget)
        self.addDockWidget(area, d)
        return d

    def _make_center(self):
        self.tabs = QTabWidget()
        table_page = QWidget()
        v = QVBoxLayout(table_page)
        v.setContentsMargins(4, 4, 4, 4)
        self.file_label = QLabel("Откройте файл слева: вкладка «По сюжету» или «Все файлы»")
        self.file_label.setTextFormat(Qt.RichText)
        self.file_label.setWordWrap(True)
        v.addWidget(self.file_label)
        bar = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Фильтр в этом файле: JP / EN / RU / номер  (Ctrl+F)")
        self.filter_edit.textChanged.connect(lambda: self.filter_timer.start())
        bar.addWidget(self.filter_edit, 1)
        self.status_filter = QComboBox()
        for label, v_ in (("Все строки", "all"), ("Без перевода", "todo"), ("С ошибками", "bad"),
                          ("С ошибками и замечаниями", "warn"), ("Переведённые", "ok")):
            self.status_filter.addItem(label, v_)
        self.status_filter.currentIndexChanged.connect(self.apply_filter)
        bar.addWidget(self.status_filter)
        self.speaker_filter = QComboBox()
        self.speaker_filter.setMinimumWidth(140)
        self.speaker_filter.currentIndexChanged.connect(self.apply_filter)
        bar.addWidget(self.speaker_filter)
        self.show_internal = QCheckBox("служебные")
        self.show_internal.setToolTip("Показывать строки, которые не выводятся (keep, пустые)")
        self.show_internal.setChecked(bool(self.settings.get("show_internal")))
        self.show_internal.toggled.connect(lambda: self.open_sheet(self.sheet.rel) if self.sheet else None)
        bar.addWidget(self.show_internal)
        v.addLayout(bar)
        self.model = EntryModel(self)
        self.table = QTableView()
        self.table.setModel(self.model)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.setWordWrap(False)
        self.table.verticalHeader().setDefaultSectionSize(22)
        self.table.verticalHeader().hide()
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.Interactive)
        for i, w in enumerate((48, 110, 330, 330, 420, 28)):
            self.table.setColumnWidth(i, w)
        h.setStretchLastSection(False)
        self.table.selectionModel().currentRowChanged.connect(self.on_row)
        v.addWidget(self.table)
        self.tabs.addTab(table_page, "Таблица")
        self.map = MissionMap(self)
        self.map.open_file.connect(self.open_sheet)
        self.tabs.addTab(self.map, "Карта миссий")
        self.tabs.currentChanged.connect(lambda i: self.map.rebuild() if i == 1 else None)
        self.setCentralWidget(self.tabs)

    def _make_files_dock(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        self.file_find = QLineEdit()
        self.file_find.setPlaceholderText("Найти файл…")
        self.file_find.textChanged.connect(self.filter_files)
        v.addWidget(self.file_find)
        self.file_tabs = QTabWidget()
        self.story_tree = QTreeWidget()
        self.story_tree.setHeaderLabels(["Сюжет", "Готово"])
        self.story_tree.itemActivated.connect(self.on_tree_item)
        self.story_tree.itemClicked.connect(self.on_tree_item)
        self.files_tree = QTreeWidget()
        self.files_tree.setHeaderLabels(["Файл", "Готово"])
        self.files_tree.itemActivated.connect(self.on_tree_item)
        self.files_tree.itemClicked.connect(self.on_tree_item)
        for t in (self.story_tree, self.files_tree):
            t.header().setSectionResizeMode(0, QHeaderView.Stretch)
            t.header().setSectionResizeMode(1, QHeaderView.ResizeToContents)
        self.file_tabs.addTab(self.story_tree, "По сюжету")
        self.file_tabs.addTab(self.files_tree, "Все файлы")
        v.addWidget(self.file_tabs)
        w.setMinimumWidth(270)
        self.files_dock = self._dock("Файлы и сюжет", "files-dock", w, Qt.LeftDockWidgetArea)

    def _make_editor_dock(self):
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(8, 8, 8, 8)
        self.entry_title = QLabel("Выберите строку в таблице")
        self.entry_title.setWordWrap(True)
        self.entry_title.setTextFormat(Qt.RichText)
        v.addWidget(self.entry_title)
        mono = QFont("Consolas")
        mono.setStyleHint(QFont.Monospace)
        mono.setPointSize(10)
        self.jp_text = QPlainTextEdit(readOnly=True)
        self.en_text = QPlainTextEdit(readOnly=True)
        self.ru_text = QPlainTextEdit()
        for lab, ed, hgt in (("JP · оригинал", self.jp_text, 78), ("EN · основа", self.en_text, 78),
                             ("RU · перевод  (Enter — новая строка в игре)", self.ru_text, 96)):
            v.addWidget(QLabel(lab))
            ed.setFont(mono)
            ed.setFixedHeight(hgt)
            v.addWidget(ed)
        self.hl = TagHighlighter(self.ru_text.document())
        TagHighlighter(self.jp_text.document())
        TagHighlighter(self.en_text.document())
        self.ru_text.textChanged.connect(self.on_ru_changed)
        self.bars = WidthBars()
        v.addWidget(self.bars)
        self.preview = Preview(self.gamefont)
        self.preview.setToolTip("Предпросмотр шрифтом игры. Ctrl+колесо — масштаб.")
        v.addWidget(self.preview)
        row = QHBoxLayout()
        self.save_btn = QPushButton("Сохранить · Ctrl+S")
        self.save_btn.clicked.connect(lambda: self.save_current(False))
        self.next_btn = QPushButton("Сохранить и далее · Ctrl+Enter")
        self.next_btn.clicked.connect(lambda: self.save_current(True))
        self.revert_btn = QPushButton("Отменить правку")
        self.revert_btn.clicked.connect(self.revert_current)
        self.clear_btn = QPushButton("Вернуть EN…")
        self.clear_btn.setToolTip("Убрать перевод этой строки (в игре снова будет английский)")
        self.clear_btn.clicked.connect(self.clear_current)
        for b in (self.save_btn, self.next_btn, self.revert_btn, self.clear_btn):
            row.addWidget(b)
        v.addLayout(row)
        self.autosave = QCheckBox("Сохранять при переходе к другой строке")
        self.autosave.setChecked(self.prefs.value("autosave", True, type=bool))
        v.addWidget(self.autosave)
        v.addWidget(QLabel("Тот же японский текст в других местах · двойной щелчок — подставить"))
        self.tm_list = QListWidget()
        self.tm_list.setMaximumHeight(110)
        self.tm_list.itemDoubleClicked.connect(self.use_tm)
        v.addWidget(self.tm_list)
        v.addWidget(QLabel("Термины в этой строке · двойной щелчок — вставить"))
        self.term_list = QListWidget()
        self.term_list.setMaximumHeight(120)
        self.term_list.itemDoubleClicked.connect(self.insert_term_item)
        v.addWidget(self.term_list)
        v.addStretch()
        scroll.setWidget(w)
        self.editor_dock = self._dock("Редактор строки", "editor-dock", scroll, Qt.RightDockWidgetArea)
        self.editor_dock.setMinimumWidth(470)

    def _make_glossary_dock(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        self.g_search = QLineEdit()
        self.g_search.setPlaceholderText("Поиск термина: JP / EN / RU")
        self.g_search.textChanged.connect(self.show_glossary)
        v.addWidget(self.g_search)
        self.g_table = QTableWidget(0, 4)
        self.g_table.setHorizontalHeaderLabels(["JP", "EN", "RU", "Примечание"])
        self.g_table.horizontalHeader().setStretchLastSection(True)
        self.g_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.g_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.g_table.verticalHeader().hide()
        self.g_table.cellDoubleClicked.connect(lambda r, c: self.insert_text(self.g_table.item(r, 2).text()))
        v.addWidget(self.g_table)
        add = QPushButton("Добавить термин…")
        add.clicked.connect(self.add_term)
        v.addWidget(add)
        self.glossary_dock = self._dock("Глоссарий", "glossary-dock", w, Qt.RightDockWidgetArea)
        self.tabifyDockWidget(self.editor_dock, self.glossary_dock)
        self.editor_dock.raise_()
        self.show_glossary()

    def _make_search_dock(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        row = QHBoxLayout()
        self.gs_edit = QLineEdit()
        self.gs_edit.setPlaceholderText("Поиск во всех файлах (Ctrl+Shift+F)")
        self.gs_edit.returnPressed.connect(self.global_search)
        row.addWidget(self.gs_edit, 1)
        self.gs_field = QComboBox()
        for label, v_ in (("везде", "all"), ("JP", "jp"), ("EN", "en"), ("RU", "ru")):
            self.gs_field.addItem(label, v_)
        row.addWidget(self.gs_field)
        self.gs_regex = QCheckBox("рег. выражение")
        row.addWidget(self.gs_regex)
        b = QPushButton("Найти")
        b.clicked.connect(self.global_search)
        row.addWidget(b)
        v.addLayout(row)
        self.gs_table = QTableWidget(0, 4)
        self.gs_table.setHorizontalHeaderLabels(["Файл", "№", "Поле", "Текст"])
        self.gs_table.horizontalHeader().setStretchLastSection(True)
        self.gs_table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.gs_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.gs_table.verticalHeader().hide()
        self.gs_table.setColumnWidth(0, 330)
        self.gs_table.cellDoubleClicked.connect(self.open_search_result)
        v.addWidget(self.gs_table)
        self.search_dock = self._dock("Поиск по проекту", "search-dock", w, Qt.BottomDockWidgetArea)

    def _make_build_dock(self):
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        split = QSplitter()
        left = QWidget()
        lv = QVBoxLayout(left)
        lv.setContentsMargins(0, 0, 0, 0)
        self.changed_label = QLabel("Изменённые с последней установки:")
        lv.addWidget(self.changed_label)
        self.changed_list = QListWidget()
        lv.addWidget(self.changed_list)
        row = QHBoxLayout()
        for text, fn in (("Обновить", self.refresh_changed), ("Проверить", self.check_changed),
                         ("Собрать и установить", self.build_install), ("Только собрать", self.build_only)):
            b = QPushButton(text)
            b.clicked.connect(fn)
            row.addWidget(b)
        lv.addLayout(row)
        row = QHBoxLayout()
        b = QPushButton("Откатить последнюю установку…")
        b.clicked.connect(self.rollback)
        row.addWidget(b)
        b = QPushButton("Считать текущее установленным…")
        b.setToolTip("Если файлы уже собраны и установлены вручную")
        b.clicked.connect(self.mark_installed)
        row.addWidget(b)
        lv.addLayout(row)
        split.addWidget(left)
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(5000)
        self.log_bridge.message.connect(self.append_log)
        split.addWidget(self.log)
        split.setStretchFactor(1, 2)
        v.addWidget(split)
        self.build_dock = self._dock("Сборка и установка", "build-dock", w, Qt.BottomDockWidgetArea)
        self.tabifyDockWidget(self.search_dock, self.build_dock)
        self.search_dock.raise_()

    def _make_menu(self):
        mb = self.menuBar()
        m = mb.addMenu("Файл")
        self._act(m, "Сохранить строку", "Ctrl+S", lambda: self.save_current(False))
        self._act(m, "Сохранить и к следующей", "Ctrl+Return", lambda: self.save_current(True))
        m.addSeparator()
        self._act(m, "Настройки путей…", None, self.edit_settings)
        self._act(m, "Открыть папку проекта", None, lambda: self._open_folder(self.settings["repo"]))
        self._act(m, "Открыть резервные копии", None,
                  lambda: self._open_folder(os.path.join(S.EDITOR_DIR, "backups")))
        m.addSeparator()
        self._act(m, "Выход", "Ctrl+Q", self.close)
        m = mb.addMenu("Правка")
        self._act(m, "Фильтр в файле", "Ctrl+F", lambda: (self.filter_edit.setFocus(), self.filter_edit.selectAll()))
        self._act(m, "Поиск во всех файлах", "Ctrl+Shift+F", self.focus_global_search)
        self._act(m, "Следующая без перевода", "F3", lambda: self.goto_next(lambda r: self.model.status(r)[0] == "todo"))
        self._act(m, "Следующая с ошибкой", "F4", lambda: self.goto_next(lambda r: self.model.status(r)[0] == "bad"))
        self._act(m, "Предыдущая строка", "Ctrl+Up", lambda: self.step(-1))
        self._act(m, "Следующая строка", "Ctrl+Down", lambda: self.step(1))
        self._act(m, "Заменить в RU этого файла…", "Ctrl+H", self.replace_in_file)
        m = mb.addMenu("Вид")
        for d in (self.files_dock, self.editor_dock, self.glossary_dock, self.search_dock, self.build_dock):
            m.addAction(d.toggleViewAction())
        self._act(m, "Карта миссий", "Ctrl+M", lambda: self.tabs.setCurrentIndex(1))
        self._act(m, "Таблица", "Ctrl+T", lambda: self.tabs.setCurrentIndex(0))
        m = mb.addMenu("Сборка")
        self._act(m, "Показать изменённые", None, lambda: (self.build_dock.raise_(), self.refresh_changed()))
        self._act(m, "Проверить изменённые", None, self.check_changed)
        self._act(m, "Собрать и установить", "Ctrl+B", self.build_install)
        self._act(m, "Откатить последнюю установку…", None, self.rollback)
        m = mb.addMenu("Справка")
        self._act(m, "Как пользоваться", "F1", self.help)

    def _act(self, menu, text, key, fn):
        a = QAction(text, self)
        if key:
            a.setShortcut(QKeySequence(key))
        a.triggered.connect(fn)
        menu.addAction(a)
        return a

    # ------------------------------------------------------------------ background start-up
    def start_background(self):
        def load_font(worker):
            self.gamefont.load()

        def scan(worker):
            sheets = self.project.sheets
            open_rel = self.sheet.rel if self.sheet else None
            idx = {}
            for n, sh in enumerate(sheets):
                try:
                    sh.compute_stats()
                    for e in sh.strings:
                        if sh.is_ru(e):
                            key = glossary.norm_jp(sh.jp(e))
                            if key:
                                idx.setdefault(key, []).append((sh.rel, e["id"], e["en"]))
                except Exception:
                    sh.stats = (0, 0)
                if sh is not self.sheet and sh.rel != open_rel:
                    sh.unload()
                worker.progress.emit(n + 1, len(sheets), "Подсчёт готовности и память переводов")
            with self.memory.lock:
                self.memory.index, self.memory.ready = idx, True

        self.run_bg(load_font, on_done=lambda r: self.preview.update())
        self.run_bg(scan, on_done=lambda r: (self.update_tree_stats(), self.refresh_changed(),
                                               self.map.rebuild() if self.tabs.currentIndex() == 1 else None))

    def run_bg(self, fn, *args, on_done=None):
        w = Worker(fn, *args)
        w.progress.connect(self.on_progress)
        w.message.connect(self.append_log)
        if on_done:
            w.done.connect(on_done)
        w.done.connect(lambda _: (self.workers.remove(w) if w in self.workers else None, self.progress.hide()))
        self.workers.append(w)
        w.start()
        return w

    def on_progress(self, n, total, text):
        self.progress.show()
        self.progress.setMaximum(total)
        self.progress.setValue(n)
        self.progress.setFormat("%s %%v/%%m" % text)

    # ------------------------------------------------------------------ file trees
    def fill_file_trees(self):
        self.tree_items = {}
        P = self.project
        # by story
        self.story_tree.clear()
        st_root = self.story_tree.invisibleRootItem()
        if self.story.error:
            st_root.addChild(QTreeWidgetItem(["Сюжет недоступен: " + self.story.error, ""]))
        current_route = None
        group = None
        groups = []
        for st in self.story.stages:
            route = "Общая часть" if self.story.common(st) else "Маршрут «%s»" % st.route
            if route != current_route:
                group = QTreeWidgetItem([route, ""])
                groups.append((group, route, []))
                group.setFirstColumnSpanned(True)
                f = group.font(0)
                f.setBold(True)
                group.setFont(0, f)
                st_root.addChild(group)
                current_route = route
            it = QTreeWidgetItem(["%s · %s" % (st.label, st.title), ""])
            it.setData(0, Qt.UserRole, ("stage", st.id))
            it.setToolTip(0, "%s\n%s" % (st.title, st.subtitle))
            group.addChild(it)
            groups[-1][2].append(st)
            for rel, label in ((st.scene, "Сцена"), (st.script, "Скрипт карты")):
                if P.sheet(rel):
                    c = QTreeWidgetItem(["%s %s" % (label, rel.split("/")[-1][:-9]), ""])
                    c.setData(0, Qt.UserRole, ("sheet", rel))
                    it.addChild(c)
                    self.tree_items.setdefault(rel, []).append(c)
            for ch in self.story.characters_of(st):
                for rel in ch.get("battle_files", []):
                    if P.sheet(rel):
                        c = QTreeWidgetItem(["Бой: %s · %s" % (ch.get("ru", ""), rel.split("/")[-1][:4]), ""])
                        c.setData(0, Qt.UserRole, ("sheet", rel))
                        it.addChild(c)
                        self.tree_items.setdefault(rel, []).append(c)
        for g, route, sts in groups:
            ids = [x.id for x in sts if not x.branch] or [x.id for x in sts]
            g.setText(0, "%s · %s" % (route, ("этап %d" % ids[0]) if len(ids) == 1 else "этапы %d–%d" % (ids[0], ids[-1])))
        other = QTreeWidgetItem(["Особые сцены", ""])
        st_root.addChild(other)
        for st in self.story.special:
            if P.sheet(st.scene):
                c = QTreeWidgetItem(["%s · %s (%s)" % (st.id, st.title, st.scene.split("/")[-1][:-9]), ""])
                c.setData(0, Qt.UserRole, ("sheet", st.scene))
                other.addChild(c)
                self.tree_items.setdefault(st.scene, []).append(c)
        # battle: characters registry
        if self.story.characters:
            bt = QTreeWidgetItem(["Боевые реплики по персонажам", ""])
            st_root.addChild(bt)
            for ch in self.story.characters:
                ci = QTreeWidgetItem(["%s (%s)" % (ch.get("ru", ""), ch.get("first_story_file", "")), ""])
                bt.addChild(ci)
                for rel in ch.get("battle_files", []):
                    if P.sheet(rel):
                        c = QTreeWidgetItem([rel.split("/")[-1][:-5], ""])
                        c.setData(0, Qt.UserRole, ("sheet", rel))
                        ci.addChild(c)
                        self.tree_items.setdefault(rel, []).append(c)
        # all files
        self.files_tree.clear()
        folders = {}
        for sh in P.sheets:
            parts = sh.rel.split("/")
            parent = self.files_tree.invisibleRootItem()
            path = ""
            for part in parts[:-1]:
                path += part + "/"
                if path not in folders:
                    f = QTreeWidgetItem([part, ""])
                    f.setData(0, Qt.UserRole, ("folder", path))
                    parent.addChild(f)
                    folders[path] = f
                parent = folders[path]
            it = QTreeWidgetItem([parts[-1][:-5], ""])
            it.setData(0, Qt.UserRole, ("sheet", sh.rel))
            parent.addChild(it)
            self.tree_items.setdefault(sh.rel, []).append(it)
        self.folder_items = folders
        self.update_tree_stats()

    def update_tree_stats(self):
        totals = {}
        for sh in self.project.sheets:
            if not sh.stats:
                continue
            total, done = sh.stats
            for it in self.tree_items.get(sh.rel, []):
                it.setText(1, "%d/%d" % (done, total) if total else "—")
                it.setForeground(1, progress_color(done, total))
            parts = sh.rel.split("/")
            for i in range(1, len(parts)):
                k = "/".join(parts[:i]) + "/"
                a = totals.setdefault(k, [0, 0])
                a[0] += total
                a[1] += done
        for k, (total, done) in totals.items():
            it = self.folder_items.get(k)
            if it:
                it.setText(1, "%d%%" % (100 * done // total) if total else "—")
                it.setForeground(1, progress_color(done, total))
        # stage items: progress of the scene
        for i in range(self.story_tree.topLevelItemCount()):
            g = self.story_tree.topLevelItem(i)
            for j in range(g.childCount()):
                it = g.child(j)
                d = it.data(0, Qt.UserRole)
                if d and d[0] == "stage":
                    st = next((s for s in self.story.stages if s.id == d[1]), None)
                    sh = self.project.sheet(st.scene) if st else None
                    if sh and sh.stats:
                        it.setText(1, "%d/%d" % (sh.stats[1], sh.stats[0]))
                        it.setForeground(1, progress_color(sh.stats[1], sh.stats[0]))

    def filter_files(self, text):
        q = text.strip().lower()
        for tree in (self.story_tree, self.files_tree):
            def walk(item):
                any_child = False
                for i in range(item.childCount()):
                    any_child |= walk(item.child(i))
                me = not q or q in item.text(0).lower()
                item.setHidden(not (me or any_child))
                if q and any_child:
                    item.setExpanded(True)
                return me or any_child
            root = tree.invisibleRootItem()
            for i in range(root.childCount()):
                walk(root.child(i))

    def on_tree_item(self, item, col=0):
        d = item.data(0, Qt.UserRole)
        if not d:
            return
        if d[0] == "sheet":
            self.open_sheet(d[1])
        elif d[0] == "stage":
            st = next((s for s in self.story.stages if s.id == d[1]), None)
            if st:
                self.map.current = st
                self.map.show_stage(st)
                self.map.view.focus(st.id)

    # ------------------------------------------------------------------ opening a sheet
    def open_sheet(self, rel, select_id=None):
        if not self.maybe_save():
            return
        sh = self.project.sheet(rel)
        if not sh:
            return
        if self.sheet and self.sheet is not sh:
            old = self.sheet
            self.sheet = None
            old.unload()
        self.sheet = sh
        try:
            sh.data
        except ValueError as ex:
            QMessageBox.critical(self, "Файл", "Не читается JSON %s:\n%s" % (rel, ex))
            return
        show_internal = self.show_internal.isChecked()
        names = {e["id"]: (e.get("en") if sh.is_ru(e) else (sh.jp(e) or e.get("en", "")))
                 for e in sh.strings if e.get("kind") == "name"}
        rows = []
        seq = self.story.scene_sequence(sh) if sh.fmt == "LDBI" else None
        if seq:
            placed = set()
            by = {e["id"]: e for e in sh.strings}
            for spk, line in seq:
                e = by.get(line)
                if e is None or line in placed or not sh.visible(e, show_internal):
                    continue
                placed.add(line)
                rows.append(Row(e, (names.get(spk) or "").replace("\n", " ")))
            for e in sh.strings:
                if e["id"] not in placed and sh.visible(e, show_internal):
                    rows.append(Row(e, "имя" if e.get("kind") == "name" else ""))
        else:
            for e in sh.strings:
                if not sh.visible(e, show_internal):
                    continue
                if sh.fmt == "BMD":
                    who = ", ".join(self.story.speaker_name(s) for s in e.get("speakers", []))
                elif sh.fmt == "FIXH":
                    refs = e.get("refs") or []
                    who = (refs[0] if refs else e.get("kind", "")) + (" +%d" % (len(refs) - 1) if len(refs) > 1 else "")
                else:
                    who = e.get("kind", "")
                rows.append(Row(e, who))
        self.all_rows = rows
        speakers = sorted({r.speaker for r in rows if r.speaker})
        self.speaker_filter.blockSignals(True)
        self.speaker_filter.clear()
        self.speaker_filter.addItem("Все говорящие", None)
        for s_ in speakers[:400]:
            self.speaker_filter.addItem(s_, s_)
        self.speaker_filter.blockSignals(False)
        stats = sh.compute_stats()
        stage = self.story.stage_of_file(rel)
        self.file_label.setText("<b>%s</b> · %s · %d/%d переведено%s" % (
            rel, FORMAT_NOTES.get(sh.fmt, sh.fmt), stats[1], stats[0],
            (" · <i>%s — %s</i>" % (stage.label, stage.title)) if stage else ""))
        self.tabs.setCurrentIndex(0)
        self.apply_filter(select_id=select_id)
        self.update_tree_stats()

    def apply_filter(self, *_, select_id=None):
        if not self.sheet:
            return
        q = self.filter_edit.text().strip().lower()
        status = self.status_filter.currentData()
        spk = self.speaker_filter.currentData()
        keep_id = select_id if select_id is not None else (self.row.e["id"] if self.row else None)
        tmp = EntryModel(self)
        tmp.sheet = self.sheet
        rows = []
        for r in self.all_rows:
            if spk and r.speaker != spk:
                continue
            if q:
                sh, e = self.sheet, r.e
                hay = " ".join((str(e["id"]), sh.jp(e), sh.en(e), sh.ru(e), r.speaker)).lower()
                if q not in hay:
                    continue
            if status != "all":
                st = tmp.status(r)[0]
                if status == "warn" and st not in ("bad", "warn"):
                    continue
                if status in ("todo", "bad", "ok") and st != status:
                    continue
            rows.append(r)
        self.loading = True
        self.model.load(self.sheet, rows)
        self.loading = False
        target = 0
        if keep_id is not None:
            for i, r in enumerate(rows):
                if r.e["id"] == keep_id:
                    target = i
                    break
        if rows:
            self.table.selectRow(target)
            self.table.scrollTo(self.model.index(target, 0), QAbstractItemView.PositionAtCenter)
        else:
            self.row = None
            self.show_entry(None)
        self.statusBar().showMessage("Строк: %d из %d" % (len(rows), len(self.all_rows)), 4000)

    # ------------------------------------------------------------------ editing an entry
    def on_row(self, cur, prev):
        if self.loading:
            if cur.isValid():
                self.row = self.model.rows[cur.row()]
                self.show_entry(self.row)
            return
        if not cur.isValid():
            return
        if self.dirty and self.row is not None:
            if self.autosave.isChecked():
                self.save_current(False, keep_row=True)
            else:
                a = QMessageBox.question(self, "Несохранённая правка", "Сохранить правку строки №%s?" % self.row.e["id"],
                                         QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
                if a == QMessageBox.Cancel:
                    return
                if a == QMessageBox.Save:
                    self.save_current(False, keep_row=True)
        self.row = self.model.rows[cur.row()]
        self.show_entry(self.row)

    def show_entry(self, row):
        self.loading = True
        sh = self.sheet
        if row is None:
            self.entry_title.setText("Нет строки")
            for ed in (self.jp_text, self.en_text, self.ru_text):
                ed.setPlainText("")
            self.bars.show_measure(None)
            self.preview.set_text([], [], 800, 3)
            self.tm_list.clear()
            self.term_list.clear()
            self.loading = False
            self.dirty = False
            return
        e = row.e
        fmt = sh.fmt
        self.entry_title.setText("<b>№%s</b> · %s · %s%s" % (
            e["id"], row.speaker or e.get("kind", ""), FORMAT_NOTES.get(fmt, fmt),
            " · <span style='color:#999'>не переводится (keep)</span>" if e.get("keep") else ""))
        self.jp_text.setPlainText(project.to_edit(fmt, sh.jp(e)))
        self.en_text.setPlainText(project.to_edit(fmt, sh.en(e)))
        self.ru_text.setPlainText(project.to_edit(fmt, sh.ru(e)))
        self.ru_text.setReadOnly(not sh.editable(e))
        for b in (self.save_btn, self.next_btn, self.clear_btn):
            b.setEnabled(sh.editable(e))
        self.loading = False
        self.dirty = False
        self.update_measure()
        self.fill_tm(row)
        self.fill_terms(row)

    def on_ru_changed(self):
        if self.loading:
            return
        self.dirty = True
        self.measure_timer.start()

    def current_stored(self):
        return project.from_edit(self.sheet.fmt, self.ru_text.toPlainText())

    def update_measure(self):
        if not self.row or not self.sheet:
            return
        sh, e = self.sheet, self.row.e
        ru = self.current_stored()
        try:
            m = self.checker.measure(sh, e, ru)
        except Exception as ex:
            self.bars.setText("проверка недоступна: %s" % ex)
            return
        self.bars.show_measure(m if ru else None)
        if ru:
            self.preview.set_text(m.lines, m.widths, m.max_w, m.max_lines)
        else:
            jl = self.checker.fc.split_lines(sh.fmt, sh.jp(e) or sh.en(e))
            ml, mw = self.checker.limits(sh, e, jl)
            en_lines = self.checker.fc.split_lines(sh.fmt, sh.en(e)) if sh.en(e) else []
            self.preview.set_text(en_lines, [self.checker.font.width(l) for l in en_lines], mw, ml)

    def save_current(self, go_next=False, keep_row=False):
        if not self.row or not self.sheet or not self.sheet.editable(self.row.e):
            return
        sh, e = self.sheet, self.row.e
        stored = self.current_stored()
        if stored != sh.ru(e) or self.dirty:
            sh.set_ru(e, stored)
            try:
                sh.save()
            except OSError as ex:
                QMessageBox.critical(self, "Сохранение", "Не удалось записать файл:\n%s" % ex)
                return
            self.memory.update(sh, e)
            r = self.model.rows.index(self.row) if self.row in self.model.rows else -1
            if r >= 0:
                self.model.refresh_row(r)
            self.update_tree_stats()
            s_ = sh.stats
            self.statusBar().showMessage("Сохранено №%s · %d/%d" % (e["id"], s_[1], s_[0]), 3000)
            self.refresh_changed()
        self.dirty = False
        if go_next and not keep_row:
            self.step(1)

    def maybe_save(self):
        if not self.dirty or not self.row:
            return True
        if self.autosave.isChecked():
            self.save_current(False, keep_row=True)
            return True
        a = QMessageBox.question(self, "Несохранённая правка", "Сохранить правку?",
                                 QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel)
        if a == QMessageBox.Cancel:
            return False
        if a == QMessageBox.Save:
            self.save_current(False, keep_row=True)
        self.dirty = False
        return True

    def revert_current(self):
        if self.row:
            self.show_entry(self.row)

    def clear_current(self):
        if not self.row or not self.sheet.ru(self.row.e):
            return
        if QMessageBox.question(self, "Вернуть английский", "Удалить русский перевод строки №%s?" %
                                self.row.e["id"]) != QMessageBox.Yes:
            return
        self.loading = True
        self.ru_text.setPlainText("")
        self.loading = False
        self.dirty = True
        self.save_current(False)
        self.show_entry(self.row)

    def step(self, d):
        r = self.table.currentIndex().row()
        n = r + d
        if 0 <= n < self.model.rowCount():
            self.table.selectRow(n)
            self.ru_text.setFocus()

    def goto_next(self, pred):
        start = self.table.currentIndex().row()
        n = self.model.rowCount()
        for k in range(1, n + 1):
            i = (start + k) % n
            if pred(self.model.rows[i]):
                self.table.selectRow(i)
                self.table.scrollTo(self.model.index(i, 0), QAbstractItemView.PositionAtCenter)
                self.ru_text.setFocus()
                return
        self.statusBar().showMessage("Не найдено", 3000)

    # ------------------------------------------------------------------ memory / glossary
    def fill_tm(self, row):
        self.tm_list.clear()
        if not self.memory.ready:
            self.tm_list.addItem("(память переводов ещё строится…)")
            return
        for rel, i, ru in self.memory.lookup(self.sheet, row.e)[:30]:
            it = QListWidgetItem("%s  ←  %s №%s" % (project.to_edit(self.sheet.fmt, ru).replace("\n", " ⏎ "),
                                                    rel.split("/")[-1][:-5], i))
            it.setData(Qt.UserRole, ru)
            it.setToolTip(ru)
            self.tm_list.addItem(it)

    def use_tm(self, it):
        ru = it.data(Qt.UserRole)
        if ru and self.sheet.editable(self.row.e):
            self.ru_text.setPlainText(project.to_edit(self.sheet.fmt, ru))

    def fill_terms(self, row):
        self.term_list.clear()
        for t in self.glossary.find_in(self.sheet.jp(row.e)):
            it = QListWidgetItem("%s  →  %s%s" % (t.jp, t.ru, ("   (%s)" % t.note) if t.note else ""))
            it.setData(Qt.UserRole, t.ru)
            it.setToolTip("%s\nEN: %s\n%s" % (t.ru, t.en, t.note))
            self.term_list.addItem(it)

    def insert_term_item(self, it):
        self.insert_text(it.data(Qt.UserRole))

    def insert_text(self, text):
        if self.row and self.sheet.editable(self.row.e) and text:
            self.ru_text.insertPlainText(text)
            self.ru_text.setFocus()

    def show_glossary(self):
        rows = self.glossary.search(self.g_search.text())
        self.g_table.setRowCount(len(rows))
        for i, t in enumerate(rows):
            for j, v in enumerate((t.jp, t.en, t.ru, t.note)):
                self.g_table.setItem(i, j, QTableWidgetItem(v))

    def add_term(self):
        sel_jp = self.jp_text.textCursor().selectedText().strip() if self.row else ""
        d = QDialog(self)
        d.setWindowTitle("Новый термин")
        f = QFormLayout(d)
        eds = {}
        for k, label, val in (("jp", "JP", sel_jp), ("en", "EN", ""), ("ru", "RU", ""), ("note", "Примечание", ""),
                              ("category", "Категория", "editor")):
            eds[k] = QLineEdit(val)
            f.addRow(label, eds[k])
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        f.addRow(bb)
        if d.exec() and eds["jp"].text().strip() and eds["ru"].text().strip():
            self.glossary.add(eds["category"].text(), eds["jp"].text().strip(), eds["en"].text().strip(),
                              eds["ru"].text().strip(), eds["note"].text().strip())
            self.show_glossary()
            if self.row:
                self.fill_terms(self.row)

    # ------------------------------------------------------------------ search
    def focus_global_search(self):
        self.search_dock.show()
        self.search_dock.raise_()
        sel = self.table.currentIndex()
        self.gs_edit.setFocus()
        self.gs_edit.selectAll()

    def global_search(self):
        q = self.gs_edit.text()
        if not q:
            return
        field = self.gs_field.currentData()
        rx = None
        if self.gs_regex.isChecked():
            try:
                rx = re.compile(q, re.I)
            except re.error as ex:
                QMessageBox.warning(self, "Поиск", "Ошибка в выражении: %s" % ex)
                return
        ql = q.lower()
        self.gs_table.setRowCount(0)
        open_rel = self.sheet.rel if self.sheet else None

        def run(worker):
            out = []
            sheets = self.project.sheets
            for n, sh in enumerate(sheets):
                try:
                    for e in sh.strings:
                        for name, val in (("jp", sh.jp(e)), ("en", sh.en(e)), ("ru", sh.ru(e))):
                            if field != "all" and field != name or not val:
                                continue
                            if (rx.search(val) if rx else ql in val.lower()):
                                out.append((sh.rel, e["id"], name.upper(), val))
                                if len(out) >= 3000:
                                    return out
                except Exception:
                    pass
                if sh.rel != open_rel and sh is not self.sheet:
                    sh.unload()
                worker.progress.emit(n + 1, len(sheets), "Поиск")
            return out

        def show(out):
            if isinstance(out, Exception):
                return
            self.gs_table.setRowCount(len(out))
            for i, (rel, eid, fld, val) in enumerate(out):
                for j, v in enumerate((rel, str(eid), fld, val.replace("\n", " ⏎ "))):
                    self.gs_table.setItem(i, j, QTableWidgetItem(v))
            self.search_dock.setWindowTitle("Поиск по проекту — %d%s" % (len(out), "+" if len(out) >= 3000 else ""))
        self.run_bg(run, on_done=show)

    def open_search_result(self, r, c):
        rel = self.gs_table.item(r, 0).text()
        eid = int(self.gs_table.item(r, 1).text())
        if self.sheet and self.sheet.rel == rel:
            self.filter_edit.clear()
            self.status_filter.setCurrentIndex(0)
            self.apply_filter(select_id=eid)
        else:
            self.filter_edit.blockSignals(True)
            self.filter_edit.clear()
            self.filter_edit.blockSignals(False)
            self.status_filter.blockSignals(True)
            self.status_filter.setCurrentIndex(0)
            self.status_filter.blockSignals(False)
            self.open_sheet(rel, select_id=eid)

    def replace_in_file(self):
        if not self.sheet or not self.maybe_save():
            return
        a, ok = QInputDialog.getText(self, "Заменить в RU", "Найти (в русском тексте этого файла):")
        if not ok or not a:
            return
        b, ok = QInputDialog.getText(self, "Заменить в RU", "Заменить «%s» на:" % a)
        if not ok:
            return
        sh = self.sheet
        hits = [e for e in sh.strings if sh.editable(e) and a in sh.ru(e)]
        if not hits:
            QMessageBox.information(self, "Замена", "Не найдено.")
            return
        sample = "\n".join("№%s: %s" % (e["id"], sh.ru(e).replace(a, "[" + b + "]")[:90]) for e in hits[:12])
        if QMessageBox.question(self, "Замена", "Заменить в %d строках?\n\n%s" % (len(hits), sample)) != QMessageBox.Yes:
            return
        for e in hits:
            sh.set_ru(e, sh.ru(e).replace(a, b))
            self.memory.update(sh, e)
        sh.save()
        self.open_sheet(sh.rel, select_id=self.row.e["id"] if self.row else None)

    # ------------------------------------------------------------------ build
    def append_log(self, text):
        self.log.appendPlainText(text)

    def refresh_changed(self):
        try:
            rels = self.builder.changed()
        except Exception as ex:
            self.changed_label.setText("Не удалось сравнить: %s" % ex)
            return
        self.changed_list.clear()
        for rel in rels:
            it = QListWidgetItem(rel)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Checked)
            self.changed_list.addItem(it)
        st = self.builder.state() or {}
        self.changed_label.setText("Изменённые с последней установки (%s): %d" % (st.get("time", "—"), len(rels)))
        self.build_dock.setWindowTitle("Сборка и установка%s" % (" — %d изм." % len(rels) if rels else ""))

    def checked_changed(self):
        return [self.changed_list.item(i).text() for i in range(self.changed_list.count())
                if self.changed_list.item(i).checkState() == Qt.Checked]

    def check_changed(self):
        rels = self.checked_changed()
        self.build_dock.show()
        self.build_dock.raise_()
        total = 0
        self.append_log("\n== проверка %d файл(ов)" % len(rels))
        for rel in rels:
            sh = self.project.sheet(rel)
            if not sh:
                continue
            for e in sh.strings:
                if sh.displayed(e) and sh.is_ru(e):
                    m = self.checker.measure(sh, e, e["en"])
                    if m.problems:
                        total += 1
                        self.append_log("%s №%s: %s | %s" % (rel, e["id"], "; ".join(m.problems), e["en"][:60]))
            if sh is not self.sheet:
                sh.unload()
        self.append_log("ошибок: %d" % total)
        return total

    def build_install(self):
        self._build(True)

    def build_only(self):
        self._build(False)

    def _build(self, install):
        if not self.maybe_save():
            return
        rels = self.checked_changed()
        self.build_dock.show()
        self.build_dock.raise_()
        if not rels:
            QMessageBox.information(self, "Сборка", "Нет изменённых файлов.")
            return
        bad = self.check_changed()
        if bad and QMessageBox.question(self, "Сборка", "Найдено строк с ошибками: %d. Всё равно собрать?" % bad) \
                != QMessageBox.Yes:
            return
        probs = self.builder.preflight(install)
        if probs:
            QMessageBox.warning(self, "Сборка", "\n".join(probs))
            return
        if install and QMessageBox.question(
                self, "Сборка и установка",
                "Собрать и установить в игру %d файл(ов)?\n\nБольшие архивы (Battle) собираются несколько минут. "
                "Не запускайте RPCS3, пока не появится «Готово»." % len(rels)) != QMessageBox.Yes:
            return
        self.builder.cancelled = False

        def run(worker):
            return self.builder.build_install(rels, install)

        def done(res):
            if isinstance(res, Exception):
                QMessageBox.critical(self, "Сборка", str(res)[:2000])
            else:
                self.refresh_changed()
                QMessageBox.information(self, "Сборка", ("Установлено: " if install else "Собрано: ") + ", ".join(res))
        w = self.run_bg(run, on_done=done)
        w.is_build = True

    def rollback(self):
        bk = self.builder.backups()
        if not bk:
            QMessageBox.information(self, "Откат", "Резервных копий прошлой установки нет.")
            return
        names = [a for a, _ in bk]
        items = ["Все: " + ", ".join(names)] + names
        choice, ok = QInputDialog.getItem(self, "Откат", "Вернуть предыдущую установленную версию:", items, 0, False)
        if not ok:
            return
        arch = names if choice.startswith("Все") else [choice]
        try:
            self.builder.rollback(arch)
        except BLD.BuildError as ex:
            QMessageBox.warning(self, "Откат", str(ex))
            return
        self.refresh_changed()

    def mark_installed(self):
        if QMessageBox.question(self, "Установлено", "Считать все файлы в их текущем виде установленными в игру?\n"
                                "Список изменённых очистится.") == QMessageBox.Yes:
            self.builder.baseline()
            self.refresh_changed()

    # ------------------------------------------------------------------ misc
    def edit_settings(self):
        d = SettingsDialog(self, self.settings)
        if d.exec():
            d.apply()
            QMessageBox.information(self, "Настройки", "Сохранено. Перезапустите программу, чтобы применить пути проекта.")

    def _open_folder(self, path):
        os.makedirs(path, exist_ok=True)
        if os.name == "nt":
            os.startfile(path)

    def help(self):
        p = os.path.join(S.EDITOR_DIR, "README_RU.md")
        text = open(p, encoding="utf-8").read() if os.path.exists(p) else ""
        box = QDialog(self)
        box.setWindowTitle("Как пользоваться")
        v = QVBoxLayout(box)
        ed = QPlainTextEdit(readOnly=True)
        ed.setPlainText(text)
        v.addWidget(ed)
        box.resize(900, 700)
        box.exec()

    def closeEvent(self, ev):
        if not self.maybe_save():
            ev.ignore()
            return
        if any(w.isRunning() and getattr(w, "is_build", False) for w in self.workers):
            if QMessageBox.question(self, "Выход", "Идёт сборка или установка. Всё равно выйти?") != QMessageBox.Yes:
                ev.ignore()
                return
        self.prefs.setValue("geometry", self.saveGeometry())
        self.prefs.setValue("dock-state", self.saveState())
        self.prefs.setValue("autosave", self.autosave.isChecked())
        self.settings["show_internal"] = self.show_internal.isChecked()
        try:
            self.settings.save()
        except OSError:
            pass
        ev.accept()
