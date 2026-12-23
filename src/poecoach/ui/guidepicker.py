"""Choose a guide: the ones just downloaded, the ones already here, and where to find more."""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from functools import partial
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, Qt, QThreadPool, QUrl, Signal
from PySide6.QtGui import (
    QAccessible,
    QAccessibleEvent,
    QDesktopServices,
    QDragEnterEvent,
    QDropEvent,
    QGuiApplication,
)
from PySide6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from poecoach.core.services import (
    AddedGuide,
    GuideDownload,
    KnownGuide,
    PairError,
    PobCodeError,
    SourceChoice,
)
from poecoach.ui.pairs_page import ctl_button, dim_behind
from poecoach.ui.theme import GOOD, Role
from poecoach.ui.widgets import Job, JobSignals, ago, set_props, v4_label

SITES = (
    ("Mobalytics", "https://mobalytics.gg/poe-2/builds"),
    ("Maxroll", "https://maxroll.gg/poe2/build-guides"),
)
HOW = "Download the guide's .build zip there, then come back here."
NOTHING_COPIED = "Copy a PoB code first, then press this."
KEPT = "The old files are kept."
UNEXPECTED = "Something went wrong. See the log."
WIDTH, ROW_H, MAX_LIST = 560, 48, 336

log = logging.getLogger(__name__)


def guide_files(data: Any) -> list[Path]:
    """The guide files in dropped or dragged data."""
    if not data.hasUrls():
        return []
    paths = [Path(u.toLocalFile()) for u in data.urls() if u.isLocalFile()]
    return [p for p in paths if p.suffix.lower() in (".zip", ".build")]


def _about(guide: Any) -> str:
    n = guide.stages
    stages = f"{n} stage{'' if n == 1 else 's'}" if n else "PoB code"
    return " · ".join(p for p in (guide.author, stages, ago(guide.at)) if p)


def _question(g: GuideDownload) -> str:
    """What exactly goes if the player says yes."""
    have, goes = (f"{n} stage{'' if n == 1 else 's'}" for n in (g.there, g.replaces))
    if [t.lower()[:12] for t in g.there_titles] != [g.title.lower()[:12]]:
        names = " and ".join(f'"{t}"' for t in g.there_titles)
        return f"Replace {goes} of {names}? {KEPT}"
    if not g.whole and g.replaces < g.there:
        return f"Replace {g.replaces} of your {have}? {KEPT}"
    return f"Replace your {have} with these {g.stages}? {KEPT}"


class GuideRow(QWidget):
    """Title over author, stages and age; the button on the right. Asks here before replacing."""

    def __init__(self, guide: GuideDownload | KnownGuide, verb: str, primary: bool) -> None:
        super().__init__()
        self.guide = guide
        self.setFixedHeight(ROW_H)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 0, 4)
        row.setSpacing(8)
        text = QVBoxLayout()
        text.setSpacing(0)
        self.title = v4_label(guide.title, Role.BODY, elide=True, height=20)
        self.line = v4_label(_about(guide), Role.SMALL, "muted", elide=True, height=18)
        text.addWidget(self.title)
        text.addWidget(self.line)
        row.addLayout(text, 1)
        self.button = ctl_button(verb, primary=primary)
        self.button.setAccessibleName(f"{verb} {guide.title}")
        self.button.setAutoDefault(False)
        self.button.setVisible(bool(verb))
        self.cancel = ctl_button("Cancel")
        self.cancel.setAutoDefault(False)
        self.cancel.clicked.connect(lambda: self.ask(False))
        self.cancel.hide()
        self.verb, self.primary, self.asking = verb, primary, False
        used = getattr(guide, "used", False)
        self.used = v4_label("\u2713 In use", Role.SMALL)
        self.used.setStyleSheet(f"QLabel {{ color: {GOOD}; }}")
        self.used.setVisible(used)
        for w in (self.used, self.button, self.cancel):
            row.addWidget(w)

    def ask(self, on: bool) -> None:
        self.asking = on
        self.line.setText(_question(self.guide) if on else _about(self.guide))
        set_props(self.line, tone="warn" if on else "muted")
        self.button.setText("Replace" if on else self.verb)
        self.button.setAccessibleName(f"{self.button.text()} {self.guide.title}")
        self.button.setAccessibleDescription(_question(self.guide) if on else "")
        self.cancel.setVisible(on)
        self.button.setFocus()


class GuidePicker(QDialog):
    """For one character, named at the top, also if another is chosen meanwhile. `pair_id` None: no
    character yet, so a guide is only added to the game's folder."""

    chosen = Signal(object)  # something was added or chosen: re-read

    def __init__(
        self,
        services: Any,
        pair_id: int | None,
        parent: QWidget,
        files: Sequence[Path] = (),
        character: str = "",
    ) -> None:
        super().__init__(parent)
        self._services, self.pair_id = services, pair_id
        self._files = tuple(files)  # dropped or picked by the player: always the first row
        self._busy, self._run, self._done = False, 0, False
        self._dim: QWidget | None = None
        self._signals = JobSignals()  # no parent: a running job may outlive the dialog
        self._signals.finished.connect(self._on_job)
        self.rows: list[GuideRow] = []
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setAcceptDrops(True)
        self.setWindowTitle("Choose a guide")
        self.setFixedWidth(WIDTH)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 14, 16, 14)
        lay.setSpacing(0)
        head = QHBoxLayout()
        head.setSpacing(16)
        head.addWidget(v4_label("Choose a guide", Role.HEADING, height=24))
        self.who = v4_label(f"for {character}" if character else "", Role.BODY, "text2", height=24)
        head.addWidget(self.who)
        head.addStretch(1)
        lay.addLayout(head)
        lay.addSpacing(8)

        self.inner = QWidget()
        self.lines = QVBoxLayout(self.inner)
        self.lines.setContentsMargins(0, 0, 0, 0)
        self.lines.setSpacing(0)
        self.area = QScrollArea()
        self.area.setObjectName("pagescroll")
        self.area.setFrameShape(QFrame.Shape.NoFrame)
        self.area.setWidgetResizable(True)
        self.area.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.area.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.area.setWidget(self.inner)
        lay.addWidget(self.area)
        lay.addSpacing(14)

        self.sites = [ctl_button(name, f"Open {name} in your browser") for name, _ in SITES]
        for button, (_, url) in zip(self.sites, SITES, strict=True):
            button.clicked.connect(partial(self._open_site, url))
        lay.addLayout(self._line("Find one", self.sites))
        lay.addWidget(self._under(HOW))
        lay.addSpacing(10)
        self.file_button = ctl_button("Choose file")
        self.file_button.clicked.connect(self._choose_file)
        self.code_button = ctl_button("Paste PoB code")
        self.code_button.clicked.connect(self._paste)
        self.code_button.setVisible(pair_id is not None)  # a code belongs to a character
        lay.addLayout(self._line("Have one", (self.file_button, self.code_button)))
        lay.addWidget(self._under("Or drop the zip on this window."))
        lay.addSpacing(10)
        foot = QHBoxLayout()
        self.message = v4_label("", Role.SMALL, "muted", elide=True, height=32)
        self.close_button = ctl_button("Close")
        self.close_button.clicked.connect(self.reject)
        foot.addWidget(self.message, 1)
        foot.addWidget(self.close_button)
        lay.addLayout(foot)
        for button in (*self.sites, self.file_button, self.code_button, self.close_button):
            button.setAutoDefault(False)
        self._say("Looking in your Downloads folder")
        self._fit()
        self.reload()

    @staticmethod
    def _line(label: str, buttons: Sequence[QWidget]) -> QHBoxLayout:
        row = QHBoxLayout()
        row.setSpacing(8)
        lab = v4_label(label, Role.BODY, "text2", height=32)
        lab.setFixedWidth(80)
        row.addWidget(lab)
        for b in buttons:
            row.addWidget(b)
        row.addStretch(1)
        return row

    @staticmethod
    def _under(text: str) -> QWidget:
        lab = v4_label(text, Role.SMALL, "muted", height=20)
        lab.setContentsMargins(88, 0, 0, 0)
        return lab

    # -- reading --------------------------------------------------------------------------------

    def reload(self) -> None:
        """Re-read both folders. Also on coming back from the browser."""
        self._run += 1
        s, files, pair_id = self._services, self._files, self.pair_id

        def read() -> tuple:
            given, wrong = None, ""
            if files:
                try:
                    given = s.describe_guide(files)
                except PairError as e:
                    wrong = str(e)
            return given, wrong, s.guide_downloads(), s.known_guides(pair_id)

        self._start(f"load:{self._run}", read)

    def _start(self, tag: str, fn: Callable[[], Any]) -> None:
        QThreadPool.globalInstance().start(Job(tag, fn, self._signals))

    def _on_job(self, tag: str, result: Any, error: Exception | None) -> None:
        if self._done:
            return
        kind, run = tag.split(":")
        if kind == "load":
            if int(run) != self._run or self._busy:
                return  # a newer read, or a write that reads again, is on its way
            if error is not None:
                log.error("listing guides failed", exc_info=error)
                self._say(UNEXPECTED, "bad")
                return
            self._show(*result)
            return
        self._set_busy(False)
        if error is not None:
            self._failed(error)
            return
        self._files = ()
        self.chosen.emit(result)
        if self.pair_id is not None:
            self.accept()
            return
        title = result.title if isinstance(result, AddedGuide) else "Guide"
        self._say(f"\u2713 Added {title}", "good")
        self.reload()

    def _failed(self, error: Exception) -> None:
        if getattr(error, "code", "") == "guide_there":  # it came there after the list was read
            self.reload()
            self._say("You have this guide already. Press Update to replace it.", "warn")
        elif isinstance(error, PairError | PobCodeError | ValueError):  # words for the player
            self._say(str(error), "bad")
        else:
            log.error("choosing a guide failed", exc_info=error)
            self._say(UNEXPECTED, "bad")

    # -- showing --------------------------------------------------------------------------------

    def _show(
        self,
        given: GuideDownload | None,
        wrong: str,
        downloads: list[GuideDownload],
        known: list[KnownGuide],
    ) -> None:
        asking = next((r.guide for r in self.rows if r.asking), None)
        focused = next((r.guide for r in self.rows if r.button.hasFocus()), None)
        while item := self.lines.takeAt(0):
            if widget := item.widget():
                widget.hide()
                widget.deleteLater()
        self.rows = []
        waiting = [g for g in downloads if g.state != "added"]
        if given is not None:
            waiting = [given, *(g for g in waiting if g.paths != given.paths)]
        follow = self.pair_id is not None
        if waiting:
            self._head("Downloaded")
            for i, g in enumerate(waiting):
                verb = "Update" if g.state == "older_there" else "Use" if follow else "Add"
                self._add_row(GuideRow(g, verb, primary=i == 0), self._on_download)
        if known:
            if waiting:
                self.lines.addSpacing(12)
            self._head("Yours")
            for g in known:
                verb = "Use" if follow and not g.used else ""
                self._add_row(GuideRow(g, verb, primary=False), self._on_known)
        if not self.rows:
            self.lines.addWidget(v4_label("No guides yet", Role.BODY, "text2", height=32))
        self.lines.addStretch(1)
        for i in range(self.lines.count()):  # until shown, a widget has no size for _fit
            if widget := self.lines.itemAt(i).widget():
                widget.show()
        for r in self.rows:
            if r.guide == asking:
                r.ask(True)
            elif r.guide == focused:
                r.button.setFocus()
        if wrong:
            self._files = ()
            self._say(wrong, "bad")
        elif self.message.property("tone") == "muted":  # keep the answer to the last click
            self._say("")
        self._fit()

    def _head(self, text: str) -> None:
        self.lines.addWidget(v4_label(text, Role.SMALL, "text2", height=20))

    def _add_row(self, row: GuideRow, use: Callable[[GuideRow], None]) -> None:
        row.button.clicked.connect(partial(use, row))
        self.rows.append(row)
        self.lines.addWidget(row)

    def _fit(self) -> None:
        self.inner.ensurePolished()
        self.lines.activate()
        self.area.setFixedHeight(max(ROW_H, min(MAX_LIST, self.lines.totalSizeHint().height())))
        self.adjustSize()

    def _say(self, text: str, tone: str = "muted") -> None:
        self.message.setText(text)
        set_props(self.message, tone=tone)
        if text and tone != "muted":
            QAccessible.updateAccessibility(QAccessibleEvent(self.message, QAccessible.Event.Alert))

    def _set_busy(self, busy: bool) -> None:
        self._busy = busy
        self.inner.setEnabled(not busy)
        for b in (self.file_button, self.code_button, self.close_button):
            b.setEnabled(not busy)

    # -- choosing -------------------------------------------------------------------------------

    def _write(self, fn: Callable[[], Any]) -> None:
        if self._busy:
            return
        self._set_busy(True)
        self._say("Working")
        self._start("write:0", fn)

    def _on_download(self, row: GuideRow, _checked: bool = False) -> None:
        guide, s, pair_id = row.guide, self._services, self.pair_id
        if guide.state == "older_there" and not row.asking:
            for other in self.rows:
                if other.asking:
                    other.ask(False)
            row.ask(True)
            return
        replace = row.asking
        self._write(lambda: s.add_guide(guide.paths, replace=replace, pair_id=pair_id))

    def _on_known(self, row: GuideRow, _checked: bool = False) -> None:
        self._follow(row.guide.choice)

    def _follow(self, choice: SourceChoice) -> None:
        s, pair_id = self._services, self.pair_id
        self._write(lambda: s.set_pair_guide(pair_id, choice))

    def _paste(self) -> None:
        text = QGuiApplication.clipboard().text().strip()
        if not text:
            self._say(NOTHING_COPIED, "warn")
        else:
            self._follow(SourceChoice("code", code=text))

    def _choose_file(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(
            self, "Choose a guide", "", "Build guides (*.zip *.build)"
        )
        if paths:
            self.offer([Path(p) for p in paths])

    def offer(self, files: Sequence[Path]) -> None:
        """Put the player's own files on top of the list."""
        self._files = tuple(files)
        self._say("Reading")
        self.reload()

    def _open_site(self, url: str, _checked: bool = False) -> None:
        QDesktopServices.openUrl(QUrl(url))

    # -- window ---------------------------------------------------------------------------------

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        if guide_files(event.mimeData()) and not self._busy:
            event.acceptProposedAction()

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        if (files := guide_files(event.mimeData())) and not self._busy:
            event.acceptProposedAction()
            self.offer(files)

    def changeEvent(self, event: QEvent) -> None:  # noqa: N802
        super().changeEvent(event)
        if event.type() == QEvent.Type.ActivationChange and self.isActiveWindow():
            if self.isVisible() and not self._busy:
                self.reload()  # back from the browser

    def open(self) -> None:
        self._dim = dim_behind(self.parentWidget())
        super().open()

    def reject(self) -> None:
        if not self._busy:  # a write takes a moment, and its outcome must be seen
            super().reject()

    def done(self, result: int) -> None:
        self._done = True
        if self._dim is not None:
            self._dim.deleteLater()
            self._dim = None
        super().done(result)
