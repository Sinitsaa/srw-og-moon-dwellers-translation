"""Mission map: stages as a graph (routes in lanes), with progress and notes per stage."""
import json
import os

from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QBrush, QColor, QFont, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import (QGraphicsItem, QGraphicsScene, QGraphicsView, QHBoxLayout, QLabel, QListWidget,
                               QListWidgetItem, QPlainTextEdit, QPushButton, QSplitter, QVBoxLayout, QWidget,
                               QComboBox)

from .ui_widgets import progress_color

NODE_W, NODE_H, COL_W, LANE_H = 150, 62, 175, 92


class StageNode(QGraphicsItem):
    def __init__(self, view, stage, info):
        super().__init__()
        self.view, self.stage, self.info = view, stage, info
        self.setFlag(QGraphicsItem.ItemIsSelectable)
        self.setAcceptHoverEvents(True)
        self.setToolTip(self._tooltip())
        self.hover = False

    def _tooltip(self):
        st, (done, total) = self.stage, self.info["scene"]
        t = "%s — %s\n%s" % (st.label, st.title, st.subtitle)
        t += "\nМаршрут: %s" % st.route
        t += "\nСцена: %d/%d" % (done, total) if total else "\nСцены нет"
        if self.info.get("status"):
            t += "\nСтатус: " + self.info["status"]
        if self.info["note"]:
            t += "\nЗаметка: " + self.info["note"][:200]
        return t

    def boundingRect(self):
        return QRectF(-NODE_W / 2 - 3, -NODE_H / 2 - 3, NODE_W + 6, NODE_H + 6)

    def paint(self, p, opt, w=None):
        done, total = self.info["scene"]
        r = QRectF(-NODE_W / 2, -NODE_H / 2, NODE_W, NODE_H)
        base = QColor(245, 245, 250) if not self.stage.branch else QColor(235, 230, 250)
        p.setBrush(QBrush(base))
        pen = QPen(QColor(60, 90, 160) if self.isSelected() else QColor(120, 120, 140), 3 if self.isSelected() else 1)
        p.setPen(pen)
        p.drawRoundedRect(r, 8, 8)
        # progress strip
        if total:
            bar = QRectF(r.left() + 6, r.bottom() - 9, (NODE_W - 12) * done / total, 5)
            p.fillRect(QRectF(r.left() + 6, r.bottom() - 9, NODE_W - 12, 5), QColor(220, 220, 225))
            p.fillRect(bar, progress_color(done, total))
        p.setPen(QColor(30, 30, 50))
        f = QFont()
        f.setPointSizeF(8.5)
        f.setBold(True)
        p.setFont(f)
        p.drawText(QRectF(r.left() + 6, r.top() + 3, NODE_W - 12, 16), Qt.AlignLeft | Qt.AlignVCenter,
                   self.stage.label + ("  ✎" if self.info["note"] else ""))
        f.setBold(False)
        f.setPointSizeF(8)
        p.setFont(f)
        p.drawText(QRectF(r.left() + 6, r.top() + 18, NODE_W - 12, 30), Qt.AlignLeft | Qt.TextWordWrap,
                   self.stage.subtitle[:60] if self.stage.branch else self.stage.title)
        status = self.info.get("status")
        if status:
            col = {"проверено в игре": QColor(40, 150, 60), "есть замечания": QColor(210, 40, 40),
                   "переведено": QColor(60, 110, 200)}.get(status, QColor(120, 120, 120))
            p.setPen(col)
            p.drawText(QRectF(r.left() + 6, r.bottom() - 22, NODE_W - 12, 13), Qt.AlignRight, status)
        if self.info["characters"]:
            p.setPen(QColor(200, 110, 0))
            p.drawText(QRectF(r.right() - 22, r.top() + 3, 18, 14), Qt.AlignRight, "★")

    def mousePressEvent(self, ev):
        super().mousePressEvent(ev)
        self.view.stage_clicked.emit(self.stage)

    def mouseDoubleClickEvent(self, ev):
        self.view.stage_opened.emit(self.stage)


class MapView(QGraphicsView):
    stage_clicked = Signal(object)
    stage_opened = Signal(object)

    def __init__(self):
        super().__init__()
        self.setScene(QGraphicsScene(self))
        self.setRenderHint(QPainter.Antialiasing)
        self.setDragMode(QGraphicsView.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.AnchorUnderMouse)
        self.nodes = {}

    def wheelEvent(self, ev):
        f = 1.15 if ev.angleDelta().y() > 0 else 1 / 1.15
        self.scale(f, f)

    def build(self, story, infos):
        sc = self.scene()
        sc.clear()
        self.nodes = {}
        # lanes: common in the middle, first branch above, second below
        route_lane = {}
        for st in story.stages:
            if st.route_type in (1, 2):
                route_lane.setdefault(st.route, -1 if st.route_type == 1 else 1)
        lane_of = {st.id: 0 if story.common(st) else route_lane.get(st.route, 1) for st in story.stages}
        for st in story.stages:
            x = story.column(st) * COL_W
            y = lane_of[st.id] * LANE_H
            n = StageNode(self, st, infos[st.id])
            n.setPos(x, y)
            n.setZValue(1)
            sc.addItem(n)
            self.nodes[st.id] = n
        pen = QPen(QColor(120, 130, 160), 2)
        for st in story.stages:
            for nx in st.nexts:
                a, b = self.nodes[st.id].pos(), self.nodes[nx.id].pos()
                path = QPainterPath(QPointF(a.x() + NODE_W / 2, a.y()))
                mid = (a.x() + b.x()) / 2
                path.cubicTo(QPointF(mid, a.y()), QPointF(mid, b.y()), QPointF(b.x() - NODE_W / 2, b.y()))
                item = sc.addPath(path, pen)
                item.setZValue(0)
        # route labels
        seen = set()
        for st in story.stages:
            key = (lane_of[st.id], st.route)
            if lane_of[st.id] != 0 and key not in seen:
                seen.add(key)
                t = sc.addText(st.route)
                t.setDefaultTextColor(QColor(90, 90, 120))
                t.setPos(story.column(st) * COL_W - NODE_W / 2, lane_of[st.id] * LANE_H - NODE_H / 2 - 24)
        sc.setSceneRect(sc.itemsBoundingRect().adjusted(-40, -40, 40, 40))

    def focus(self, sid):
        n = self.nodes.get(sid)
        if n:
            self.scene().clearSelection()
            n.setSelected(True)
            self.centerOn(n)


class MissionMap(QWidget):
    """Map on the left, details of the selected stage on the right."""
    open_file = Signal(str)          # worksheet rel path

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.notes_path = os.path.join(main.settings.state_dir, "mission_notes.json")
        self.notes = json.load(open(self.notes_path, encoding="utf-8")) if os.path.exists(self.notes_path) else {}
        self.current = None
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        tools = QHBoxLayout()
        self.view = MapView()
        for text, fn in (("Вписать всё", lambda: self.view.fitInView(self.view.sceneRect(), Qt.KeepAspectRatio)),
                         ("Масштаб 1:1", self.view.resetTransform), ("＋", lambda: self.view.scale(1.25, 1.25)),
                         ("－", lambda: self.view.scale(0.8, 0.8))):
            b = QPushButton(text)
            b.clicked.connect(fn)
            if len(text) == 1:
                b.setFixedWidth(34)
            tools.addWidget(b)
        legend = QLabel("  Полоса — готовность сцены: <span style='color:#3ca046'>■</span> готово "
                        "<span style='color:#dc961e'>■</span> частично <span style='color:#969696'>■</span> не начато"
                        " · ★ — новые персонажи с боевыми репликами · ✎ — есть заметка · колесо — масштаб")
        legend.setTextFormat(Qt.RichText)
        tools.addWidget(legend, 1)
        lay.addLayout(tools)
        split = QSplitter()
        self.view.stage_clicked.connect(self.show_stage)
        self.view.stage_opened.connect(lambda st: self.open_file.emit(st.scene))
        split.addWidget(self.view)
        side = QWidget()
        sl = QVBoxLayout(side)
        self.title = QLabel("Выберите этап на карте. Двойной щелчок — открыть сцену.")
        self.title.setWordWrap(True)
        self.title.setTextFormat(Qt.RichText)
        sl.addWidget(self.title)
        sl.addWidget(QLabel("Файлы этапа (двойной щелчок — открыть):"))
        self.files = QListWidget()
        self.files.itemDoubleClicked.connect(lambda it: self.open_file.emit(it.data(Qt.UserRole)))
        sl.addWidget(self.files, 2)
        row = QHBoxLayout()
        self.attach = QPushButton("Привязать открытый файл")
        self.attach.setToolTip("Добавить к этапу файл, открытый сейчас в таблице (например, боевые реплики)")
        self.attach.clicked.connect(self.attach_current)
        self.detach = QPushButton("Отвязать")
        self.detach.clicked.connect(self.detach_selected)
        row.addWidget(self.attach)
        row.addWidget(self.detach)
        sl.addLayout(row)
        sl.addWidget(QLabel("Статус этапа:"))
        self.status = QComboBox()
        for s in ("", "в работе", "переведено", "проверено в игре", "есть замечания"):
            self.status.addItem(s or "—", s)
        self.status.currentIndexChanged.connect(self.save_note)
        sl.addWidget(self.status)
        sl.addWidget(QLabel("Заметки к этапу:"))
        self.note = QPlainTextEdit()
        self.note.setPlaceholderText("Сюжет, связи, что проверить в игре…")
        self.note.textChanged.connect(self.save_note)
        sl.addWidget(self.note, 1)
        split.addWidget(side)
        side.setMinimumWidth(280)
        side.setMaximumWidth(460)
        split.setStretchFactor(0, 4)
        split.setStretchFactor(1, 1)
        split.setSizes([1100, 360])
        lay.addWidget(split)
        self._loading = False

    # data -----------------------------------------------------------------------
    def stage_info(self, st):
        sh = self.main.project.sheet(st.scene)
        stats = sh.stats if sh and sh.stats else (0, 0)
        n = self.notes.get(str(st.id), {})
        return {"scene": (stats[1], stats[0]), "note": n.get("note", ""), "status": n.get("status", ""),
                "characters": self.main.story.characters_of(st)}

    def rebuild(self):
        story = self.main.story
        if not story.stages:
            self.title.setText("Карта недоступна: %s" % (story.error or "нет данных StageData"))
            return
        self.view.build(story, {st.id: self.stage_info(st) for st in story.stages})
        if self.current:
            self.view.focus(self.current.id)

    def show_stage(self, st):
        self.current = st
        self._loading = True
        info = self.stage_info(st)
        done, total = info["scene"]
        self.title.setText("<b>%s — %s</b><br>%s<br><i>Маршрут: %s</i>" %
                           (st.label, st.title, st.subtitle, st.route))
        self.files.clear()
        P = self.main.project

        def add(rel, label):
            sh = P.sheet(rel)
            if not sh:
                return
            s = sh.stats or (0, 0)
            it = QListWidgetItem("%s  —  %d/%d" % (label, s[1], s[0]))
            it.setData(Qt.UserRole, rel)
            it.setForeground(progress_color(s[1], s[0]))
            self.files.addItem(it)
        add(st.scene, "Сцена %s" % os.path.basename(st.scene)[:-9])
        add(st.script, "Скрипт карты %s" % os.path.basename(st.script)[:-9])
        for c in info["characters"]:
            for rel in c.get("battle_files", []):
                add(rel, "Бой: %s (%s)" % (c.get("ru", ""), os.path.basename(rel)[:4]))
        n = self.notes.get(str(st.id), {})
        for rel in n.get("files", []):
            add(rel, "Привязан: %s" % rel.split("/")[-1][:-5])
        self.note.setPlainText(n.get("note", ""))
        i = self.status.findData(n.get("status", ""))
        self.status.setCurrentIndex(max(0, i))
        self._loading = False

    def save_note(self):
        if self._loading or not self.current:
            return
        n = self.notes.setdefault(str(self.current.id), {})
        n["note"] = self.note.toPlainText()
        n["status"] = self.status.currentData()
        with open(self.notes_path, "w", encoding="utf-8") as f:
            json.dump(self.notes, f, ensure_ascii=False, indent=1)
        node = self.view.nodes.get(self.current.id)
        if node:
            node.info = self.stage_info(self.current)
            node.setToolTip(node._tooltip())
            node.update()

    def attach_current(self):
        sh = self.main.sheet
        if not self.current or not sh:
            return
        n = self.notes.setdefault(str(self.current.id), {})
        files = n.setdefault("files", [])
        if sh.rel not in files and sh.rel not in (self.current.scene, self.current.script):
            files.append(sh.rel)
            self.save_note()
            self.show_stage(self.current)

    def detach_selected(self):
        it = self.files.currentItem()
        if not it or not self.current:
            return
        n = self.notes.get(str(self.current.id), {})
        if it.data(Qt.UserRole) in n.get("files", []):
            n["files"].remove(it.data(Qt.UserRole))
            self.save_note()
            self.show_stage(self.current)

    def stages_of_file(self, rel):
        out = []
        for sid, n in self.notes.items():
            if rel in n.get("files", []):
                out.append(int(sid))
        return out
