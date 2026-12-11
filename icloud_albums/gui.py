"""Fenêtre unique de l'application « Albums iCloud » (style « verre dépoli »)."""

import ctypes
import html
import os
import queue
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Property, QEasingCurve, QEvent, QPointF, QPropertyAnimation, QRectF, QSettings, QSize, Qt, QThread, QTime, QUrl, Signal
from PySide6.QtGui import (
    QColor, QDesktopServices, QFont, QIcon, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractButton, QApplication, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QTextEdit,
    QProgressBar, QPushButton, QScrollArea, QTimeEdit, QVBoxLayout, QWidget,
)

from . import downloader, pipeline, scheduler
from .models import STAGE_CONVERT, STAGE_DOWNLOAD, STAGES, SYNC_AUTH_REQUIRED, SYNC_DONE, SYNC_FAILED, SYNC_STOPPED, Config

APP_NAME = "Albums iCloud"
DEFAULT_AUTO_TIME = "20:00"
AUTO_HINT = "Sans fenêtre, si la session Windows est ouverte."
PASSWORD_HELP = "Conservé chiffré par Windows sur ce PC. Un code de vérification peut vous être demandé."


def image(name: str) -> Path:
    return Path(__file__).with_name(name)


# Palette : accent #007AFF (non-texte), #0071EB pour le fond des boutons pleins et #0057C2 pour les liens
# (le #007AFF pur n'atteint que 4:1 avec du texte blanc ou sur le verre). Rouge #FF3B30 en pastille,
# #C4001A pour le texte d'erreur. Trois tailles de texte : 22 pt (titre), 10 pt (corps), 9 pt (détails).
STYLE = """
QWidget { color: #1C1C1E; font-family: "Segoe UI Variable Text", "Segoe UI"; font-size: 10pt; }
QLabel { background: transparent; }
QLabel#title { font-family: "Segoe UI Variable Display", "Segoe UI"; font-size: 22pt; font-weight: 700; }
QLabel#panelTitle { font-family: "Segoe UI Variable Display", "Segoe UI"; font-weight: 700; }
QLabel#subtitle, QLabel#hint { color: #5F5F64; font-size: 9pt; }
QLabel#hint[state="error"], QLabel#state[state="error"], QLabel#status[state="error"] { color: #C4001A; }
QLabel#status { font-weight: 600; }
QLabel#dot { border-radius: 4px; background: #AEAEB2; }
QLabel#dot[state="ok"] { background: #34C759; }
QLabel#dot[state="error"] { background: #FF3B30; }

QFrame#separator { background: rgba(60, 60, 67, 36); border: none; max-height: 1px; min-height: 1px; }

QLineEdit { background: rgba(255, 255, 255, 190); border: 1px solid rgba(60, 60, 67, 46); border-radius: 12px;
            padding: 0 13px; min-height: 40px; max-height: 40px; placeholder-text-color: #5F5F64;
            selection-background-color: rgba(0, 122, 255, 70); selection-color: #1C1C1E; }
QLineEdit:hover { background: rgba(255, 255, 255, 215); }
QLineEdit:focus { background: #FFFFFF; border: 2px solid #007AFF; padding: 0 12px; }

QPushButton { background: rgba(255, 255, 255, 170); border: 1px solid rgba(60, 60, 67, 46); border-radius: 18px;
              padding: 0 18px; min-height: 36px; max-height: 36px; }
QPushButton:hover { background: rgba(255, 255, 255, 225); }
QPushButton:pressed { background: rgba(255, 255, 255, 255); }
QPushButton:focus { border: 2px solid #007AFF; }
QPushButton:disabled { background: rgba(255, 255, 255, 90); color: #5F5F64; border-color: rgba(60, 60, 67, 22); }

QPushButton#primary { background: #0071EB; color: #FFFFFF; font-weight: 700; margin: 3px; border: none;
                      min-height: 44px; max-height: 44px; border-radius: 22px; }
QPushButton#primary:hover { background: #0066D6; }
QPushButton#primary:pressed { background: #005BC0; }
QPushButton#primary:disabled { background: #7FB4F5; color: #FFFFFF; }

QPushButton#link { background: transparent; border: none; color: #0057C2; padding: 0; min-height: 24px;
                   max-height: 24px; border-radius: 4px; }
QPushButton#link:hover { background: transparent; text-decoration: underline; }
QPushButton#link:focus { border: none; text-decoration: underline; background: rgba(0, 122, 255, 28); }
QPushButton#link:disabled { background: transparent; color: #5F5F64; }

QTimeEdit { background: rgba(255, 255, 255, 190); border: 1px solid rgba(60, 60, 67, 46); border-radius: 10px;
            padding: 0 4px 0 12px; min-height: 32px; max-height: 32px; }
QTimeEdit:focus { background: #FFFFFF; border: 2px solid #007AFF; padding: 0 3px 0 11px; }
QTimeEdit:disabled { background: rgba(255, 255, 255, 90); color: #5F5F64; border-color: rgba(60, 60, 67, 22); }
QTimeEdit::up-button, QTimeEdit::down-button { width: 22px; border: none; background: transparent; }
QTimeEdit::up-arrow { image: url({haut}); width: 10px; height: 10px; }
QTimeEdit::down-arrow { image: url({bas}); width: 10px; height: 10px; }

QProgressBar { background: rgba(60, 60, 67, 36); border: none; border-radius: 3px; min-height: 6px; max-height: 6px; }
QProgressBar::chunk { background: #007AFF; border-radius: 3px; }

QTextEdit { background: rgba(255, 255, 255, 215); border: 1px solid rgba(60, 60, 67, 36); border-radius: 12px;
                 padding: 8px 10px; font-size: 9pt; }
QScrollArea { background: transparent; border: none; }
QWidget#content { background: transparent; }
QScrollBar:vertical { background: transparent; width: 12px; margin: 6px 2px; }
QScrollBar::handle:vertical { background: rgba(60, 60, 67, 90); border-radius: 4px; min-height: 28px; }
QScrollBar::handle:vertical:hover { background: rgba(60, 60, 67, 140); }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
""".replace("{haut}", image("chevron_haut.png").as_posix()).replace("{bas}", image("chevron_bas.png").as_posix())


class GlassBackground(QWidget):
    """Fond clair : dégradé doux et grandes taches de couleur floues (le flou vient du dégradé radial)."""

    # (centre x, centre y, rayon) en fraction de la largeur, couleur et opacité maximale
    BLOBS = (
        (0.05, 0.02, 0.95, "#79BDFF", 175),  # bleu ciel
        (1.05, 0.30, 0.85, "#C3B2FF", 160),  # lavande
        (-0.05, 0.72, 0.80, "#FFC2D4", 140),  # rose
        (0.95, 1.00, 0.85, "#FFD6B0", 130),  # pêche
    )

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        base = QLinearGradient(0, 0, 0, self.height())
        base.setColorAt(0, QColor("#EAF3FF"))
        base.setColorAt(1, QColor("#F6F0FF"))
        painter.fillRect(self.rect(), base)
        for x, y, radius, color, alpha in self.BLOBS:
            centre = (x * self.width(), y * self.height())
            gradient = QRadialGradient(centre[0], centre[1], radius * self.width())
            tint = QColor(color)
            tint.setAlpha(alpha)
            gradient.setColorAt(0, tint)
            tint.setAlpha(alpha // 3)
            gradient.setColorAt(0.5, tint)
            tint.setAlpha(0)
            gradient.setColorAt(1, tint)
            painter.fillRect(self.rect(), gradient)


class GlassPanel(QFrame):
    """Panneau de verre : blanc translucide, liseré clair, grand rayon, ombre diffuse peinte hors du panneau."""

    SHADOW = 12  # marge réservée à l'ombre, autour du panneau
    RADIUS = 22

    def __init__(self, title: str = ""):
        super().__init__()
        margin = self.SHADOW
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(margin + 20, margin + 14, margin + 20, margin + 16)
        self.body.setSpacing(10)
        if title:
            self.header = QHBoxLayout()
            label = QLabel(title)
            label.setObjectName("panelTitle")
            self.header.addWidget(label, 1)
            self.body.addLayout(self.header)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        panel = QRectF(self.rect()).adjusted(self.SHADOW, self.SHADOW, -self.SHADOW, -self.SHADOW)
        shape = QPainterPath()
        shape.addRoundedRect(panel, self.RADIUS, self.RADIUS)

        outside = QPainterPath()
        outside.addRect(QRectF(self.rect()))
        painter.setClipPath(outside.subtracted(shape))  # l'ombre ne ternit pas le verre
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(40, 60, 130, 5))
        for spread in range(self.SHADOW - 3, 0, -1):
            layer = panel.translated(0, 3).adjusted(-spread, -spread, spread, spread)
            painter.drawRoundedRect(layer, self.RADIUS + spread, self.RADIUS + spread)

        painter.setClipping(False)
        glass = QLinearGradient(0, panel.top(), 0, panel.bottom())
        glass.setColorAt(0, QColor(255, 255, 255, 185))
        glass.setColorAt(1, QColor(255, 255, 255, 150))
        painter.setBrush(glass)
        painter.setPen(QPen(QColor(255, 255, 255, 190), 1))
        painter.drawRoundedRect(panel.adjusted(0.5, 0.5, -0.5, -0.5), self.RADIUS, self.RADIUS)


class Switch(QAbstractButton):
    """Interrupteur à glissière façon iOS ; Espace le bascule, l'anneau de focus n'apparaît qu'au clavier."""

    WIDTH, HEIGHT = 51, 31

    def __init__(self):
        super().__init__()
        self.setCheckable(True)
        self.setFocusPolicy(Qt.TabFocus)
        self.setCursor(Qt.PointingHandCursor)
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self._position = 0.0
        self._animation = QPropertyAnimation(self, b"position", self)
        self._animation.setDuration(160)
        self._animation.setEasingCurve(QEasingCurve.OutCubic)
        self.toggled.connect(self._slide)

    def sizeHint(self):
        return QSize(self.WIDTH, self.HEIGHT)

    def _slide(self, checked: bool):
        target = 1.0 if checked else 0.0
        if not self.isVisible():  # état initial : pas d'animation
            self._set_position(target)
            return
        self._animation.stop()
        self._animation.setStartValue(self._position)
        self._animation.setEndValue(target)
        self._animation.start()

    def _get_position(self) -> float:
        return self._position

    def _set_position(self, value: float):
        self._position = value
        self.update()

    position = Property(float, _get_position, _set_position)

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        if not self.isEnabled():
            painter.setOpacity(0.5)
        track = QRectF(self.rect()).adjusted(2, 2, -2, -2)
        off, on = QColor("#AEAEB5"), QColor("#34C759")
        mix = self._position
        color = QColor(*(round(off.getRgb()[i] + (on.getRgb()[i] - off.getRgb()[i]) * mix) for i in range(3)))
        painter.setPen(Qt.NoPen)
        painter.setBrush(color)
        painter.drawRoundedRect(track, track.height() / 2, track.height() / 2)

        diameter = track.height() - 4
        knob = QRectF(track.left() + 2 + mix * (track.width() - diameter - 4), track.top() + 2, diameter, diameter)
        painter.setBrush(QColor(0, 0, 0, 40))
        painter.drawEllipse(knob.translated(0, 1.5).adjusted(-0.5, -0.5, 0.5, 0.5))
        painter.setBrush(QColor("#FFFFFF"))
        painter.drawEllipse(knob)

        if self.hasFocus():
            painter.setBrush(Qt.NoBrush)
            painter.setPen(QPen(QColor("#007AFF"), 2))
            ring = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            painter.drawRoundedRect(ring, ring.height() / 2, ring.height() / 2)


class Timeline(QWidget):
    """Étapes de la synchronisation : pastilles reliées par un trait, libellés courts sous chaque pastille."""

    TODO, ACTIVE, DONE, ERROR = "todo", "active", "done", "error"
    DOT = 24

    def __init__(self):
        super().__init__()
        self.setFixedHeight(88)
        self.setAccessibleName("Étapes de la synchronisation")
        self.reset()

    def reset(self):
        self.main_stage: str | None = None
        self.alongside: dict[str, str] = {}  # étapes lancées en avance -> compteur
        self._set([self.TODO] * len(STAGES), {})

    def advance(self, stage: str, counter: str):
        """Les étapes avant `stage` sont terminées, `stage` est en cours, les suivantes à venir
        (sauf celles déjà lancées en parallèle, qui restent en cours)."""
        self.main_stage = stage
        current = STAGES.index(stage)
        states = [self.DONE] * current + [self.ACTIVE] + [self.TODO] * (len(STAGES) - current - 1)
        counters = {other: text for other, text in self.alongside.items() if STAGES.index(other) > current}
        for other in counters:
            states[STAGES.index(other)] = self.ACTIVE
        self._set(states, {**counters, stage: counter})

    def run_alongside(self, stage: str, counter: str):
        """`stage` avance en même temps que l'étape en cours (la conversion pendant le téléchargement)."""
        self.alongside[stage] = counter
        states = list(self.states)
        states[STAGES.index(stage)] = self.ACTIVE
        self._set(states, {**self.counters, stage: counter})

    def complete(self):
        self._set([self.DONE] * len(STAGES), {})

    def fail(self):
        """Arrêt ou échec : les étapes en cours passent en rouge, les suivantes restent grises."""
        self._set([self.ERROR if state == self.ACTIVE else state for state in self.states], {})

    def _set(self, states: list[str], counters: dict[str, str]):
        self.states, self.counters = states, counters
        names = {self.TODO: "à venir", self.ACTIVE: "en cours", self.DONE: "terminée", self.ERROR: "interrompue"}
        self.setAccessibleDescription(", ".join(
            f"{stage} : {names[state]}" + (f" ({counters[stage]})" if state == self.ACTIVE and counters.get(stage) else "")
            for stage, state in zip(STAGES, states)))
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        column = self.width() / len(STAGES)
        middle = self.DOT / 2 + 2
        for i, (stage, state) in enumerate(zip(STAGES, self.states)):
            x = column * (i + 0.5)
            if i + 1 < len(STAGES):  # trait vers l'étape suivante
                reached = QColor("#34C759") if state == self.DONE else QColor(60, 60, 67, 50)
                painter.setPen(QPen(reached, 2, Qt.SolidLine, Qt.RoundCap))
                painter.drawLine(int(x + self.DOT / 2 + 6), int(middle), int(x + column - self.DOT / 2 - 6), int(middle))
            self._paint_dot(painter, x, middle, state)
            self._paint_label(painter, QRectF(x - column / 2 + 2, self.DOT + 10, column - 4, 40), stage, state)
            if state == self.ACTIVE and self.counters.get(stage):
                painter.setPen(QColor("#0057C2"))
                painter.drawText(QRectF(x - column / 2, self.DOT + 48, column, 18), Qt.AlignHCenter | Qt.AlignTop,
                                 self.counters[stage])

    def _paint_dot(self, painter: QPainter, x: float, y: float, state: str):
        radius = self.DOT / 2
        painter.setPen(Qt.NoPen)
        if state == self.ACTIVE:
            painter.setBrush(QColor(0, 122, 255, 55))  # halo
            painter.drawEllipse(QRectF(x - radius - 3, y - radius - 3, self.DOT + 6, self.DOT + 6))
        fill = {self.TODO: QColor(60, 60, 67, 45), self.ACTIVE: QColor("#007AFF"),
                self.DONE: QColor("#34C759"), self.ERROR: QColor("#FF3B30")}[state]
        painter.setBrush(fill)
        painter.drawEllipse(QRectF(x - radius, y - radius, self.DOT, self.DOT))
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor("#FFFFFF"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        if state == self.DONE:
            check = QPainterPath(QPointF(x - 5, y + 0.5))
            check.lineTo(x - 1.5, y + 4)
            check.lineTo(x + 5.5, y - 4)
            painter.drawPath(check)
        elif state == self.ERROR:
            painter.drawLine(QPointF(x - 4, y - 4), QPointF(x + 4, y + 4))
            painter.drawLine(QPointF(x - 4, y + 4), QPointF(x + 4, y - 4))
        elif state == self.ACTIVE:
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor("#FFFFFF"))
            painter.drawEllipse(QPointF(x, y), 3.5, 3.5)

    def _paint_label(self, painter: QPainter, rect: QRectF, stage: str, state: str):
        font = QFont(self.font())
        font.setPointSize(9)
        font.setWeight(QFont.DemiBold if state in (self.ACTIVE, self.ERROR) else QFont.Normal)
        painter.setFont(font)
        painter.setPen({self.TODO: QColor("#5F5F64"), self.ERROR: QColor("#C4001A")}.get(state, QColor("#1C1C1E")))
        painter.drawText(rect, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap, stage)


class TitleButton(QAbstractButton):
    """Bouton de la barre de titre intégrée, pictogramme dessiné : réduire, agrandir ou fermer."""

    MINIMIZE, MAXIMIZE, RESTORE, CLOSE = "minimize", "maximize", "restore", "close"
    NAMES = {MINIMIZE: "Réduire", MAXIMIZE: "Agrandir", RESTORE: "Restaurer", CLOSE: "Fermer"}

    def __init__(self, kind: str):
        super().__init__()
        self.setFixedSize(46, 32)
        self.setFocusPolicy(Qt.NoFocus)  # comme les boutons d'une barre de titre native
        self.setAttribute(Qt.WA_Hover)
        self.set_kind(kind)

    def set_kind(self, kind: str):
        self.kind = kind
        self.setToolTip(self.NAMES[kind])
        self.setAccessibleName(self.NAMES[kind])
        self.update()

    def paintEvent(self, _event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        closing = self.kind == self.CLOSE
        if self.isDown() or self.underMouse():
            if closing:
                background = QColor("#D70015" if self.isDown() else "#FF3B30")
            else:
                background = QColor(60, 60, 67, 46 if self.isDown() else 26)
            painter.setPen(Qt.NoPen)
            painter.setBrush(background)
            painter.drawRoundedRect(QRectF(self.rect()).adjusted(3, 3, -3, -3), 8, 8)
        hot = closing and (self.isDown() or self.underMouse())
        painter.setPen(QPen(QColor("#FFFFFF" if hot else "#1C1C1E"), 1.2))
        painter.setBrush(Qt.NoBrush)
        x, y = self.width() / 2, self.height() / 2
        if self.kind == self.MINIMIZE:
            painter.drawLine(QPointF(x - 5, y), QPointF(x + 5, y))
        elif self.kind == self.MAXIMIZE:
            painter.drawRoundedRect(QRectF(x - 5, y - 5, 10, 10), 1.5, 1.5)
        elif self.kind == self.RESTORE:
            painter.drawRoundedRect(QRectF(x - 5, y - 3, 8, 8), 1.5, 1.5)
            painter.drawPolyline([QPointF(x - 3, y - 5), QPointF(x + 5, y - 5), QPointF(x + 5, y + 3)])
        else:
            painter.drawLine(QPointF(x - 5, y - 5), QPointF(x + 5, y + 5))
            painter.drawLine(QPointF(x - 5, y + 5), QPointF(x + 5, y - 5))


class TitleBar(QWidget):
    """Barre de titre intégrée au fond : on y déplace la fenêtre, un double clic l'agrandit."""

    def __init__(self, window: QWidget):
        super().__init__()
        self.window_ = window
        self.minimize = TitleButton(TitleButton.MINIMIZE)
        self.maximize = TitleButton(TitleButton.MAXIMIZE)
        self.close_ = TitleButton(TitleButton.CLOSE)
        self.minimize.clicked.connect(window.showMinimized)
        self.maximize.clicked.connect(self.toggle_maximized)
        self.close_.clicked.connect(window.close)
        row = QHBoxLayout(self)
        row.setContentsMargins(0, 4, 4, 0)
        row.setSpacing(0)
        row.addStretch(1)
        for button in (self.minimize, self.maximize, self.close_):
            row.addWidget(button)

    def toggle_maximized(self):
        if self.window_.isMaximized():
            self.window_.showNormal()
        else:
            self.window_.showMaximized()

    def refresh(self):
        self.maximize.set_kind(TitleButton.RESTORE if self.window_.isMaximized() else TitleButton.MAXIMIZE)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.window_.windowHandle().startSystemMove()  # gère aussi l'ancrage aux bords de Windows

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.toggle_maximized()


class SyncThread(QThread):
    log = Signal(str)
    progress = Signal(int, int, str)  # fait, total (0 : inconnu), étape de STAGES
    finished_with = Signal(str)

    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self.stop_requested = False

    def run(self):
        try:
            result = pipeline.run_sync(
                self.config, self.log.emit, self.progress.emit, lambda: self.stop_requested
            )
        except Exception as error:  # l'erreur doit s'afficher, pas tuer le thread en silence
            self.log.emit(f"Erreur : {error}")
            result = SYNC_FAILED
        self.finished_with.emit(result)


class AuthThread(QThread):
    log = Signal(str)
    code_requested = Signal()
    finished_with = Signal(bool)  # session ouverte ou non

    def __init__(self, config: Config):
        super().__init__()
        self.config = config
        self.answers: queue.Queue = queue.Queue()  # code saisi, ou None pour annuler

    def answer(self, code: str | None):
        self.answers.put(code)

    def ask_code(self) -> str | None:
        self.code_requested.emit()  # la boîte de dialogue s'ouvre dans le thread de la fenêtre
        return self.answers.get()

    def run(self):
        try:
            opened = downloader.authenticate(self.config, self.ask_code, self.log.emit)
        except Exception as error:
            self.log.emit(f"Erreur : {error}")
            opened = False
        self.finished_with.emit(opened)


class PrimaryButton(QPushButton):
    """Bouton plein : l'anneau de focus est peint dans la marge de 3 px que le QSS laisse autour."""

    def paintEvent(self, event):
        super().paintEvent(event)
        if self.hasFocus():
            painter = QPainter(self)
            painter.setRenderHint(QPainter.Antialiasing)
            painter.setPen(QPen(QColor("#007AFF"), 2))
            ring = QRectF(self.rect()).adjusted(1, 1, -1, -1)
            painter.drawRoundedRect(ring, ring.height() / 2, ring.height() / 2)


def set_state(widget: QWidget, state: str):
    """Change la propriété « state » lue par le QSS (ok, error ou vide)."""
    widget.setProperty("state", state)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def link_button(text: str) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("link")
    button.setCursor(Qt.PointingHandCursor)
    button.setFocusPolicy(Qt.TabFocus)
    return button


def remaining_time(seconds: float) -> str:
    if seconds < 60:
        return "moins d'une minute restante"
    minutes = round(seconds / 60)
    if minutes < 60:
        return f"environ {minutes} min restante" + ("s" if minutes > 1 else "")
    return f"environ {minutes // 60} h {minutes % 60:02d} restantes"


# Journal : couleur et graisse de chaque niveau de message (contraste >= 4,5:1 sur le fond du journal).
LOG_STYLES = {
    "step": "color:#1C1C1E; font-weight:600",  # début d'une étape
    "info": "color:#1C1C1E",
    "detail": "color:#5F5F64",  # messages secondaires d'icloudpd
    "success": "color:#1E7B34; font-weight:600",
    "warning": "color:#9A5200; font-weight:600",
    "error": "color:#C4001A; font-weight:600",
    "error_item": "color:#C4001A",  # ligne d'une liste de problèmes
}
PROBLEM_LEVELS = {"warning", "error", "error_item"}

# Ligne d'icloudpd : « 2026-12-11 21:04:05 INFO     message ».
_ICLOUDPD_LINE = re.compile(r"^\d{4}-\d\d-\d\d (\d\d:\d\d:\d\d)\S* (DEBUG|INFO|WARNING|ERROR|CRITICAL)\s+(.*)$")
# Messages fréquents d'icloudpd, traduits ; None : masqué (le compteur de la timeline suffit).
_ICLOUDPD_MESSAGES = [
    (re.compile(r"^Downloaded "), None),
    (re.compile(r"^Processing user"), None),
    (re.compile(r"^Authenticating as "), lambda m: ("step", "Connexion à iCloud…")),
    (re.compile(r"^Downloading (\S+) original"), lambda m: (
        "step", "Recherche des nouveautés dans iCloud…" if m[1] == "???" else f"{m[1]} photos et vidéos dans iCloud.")),
    (re.compile(r"^Found \d+ consecutive previously downloaded"), lambda m: (
        "info", "Plus de nouveautés : le reste est déjà téléchargé.")),
    (re.compile(r"^All .* have been downloaded$"), lambda m: ("info", "Tout est téléchargé.")),
    (re.compile(r"^Authentication completed successfully"), lambda m: ("success", "Connexion iCloud réussie.")),
]


# Refus temporaire d'Apple (trop de tentatives de connexion), suivi par icloudpd d'un détail JSON.
APPLE_REFUSAL_MARKER = "temporary refusing to serve icloudpd"
APPLE_REFUSAL = ("Apple refuse temporairement la connexion, souvent après plusieurs tentatives rapprochées. "
                 "Réessayez dans quelques heures, sans multiplier les tentatives.")


def describe_log(line: str) -> tuple[str, str, str] | None:
    """(heure, niveau de LOG_STYLES, texte) d'une ligne du journal, ou None pour la masquer."""
    if APPLE_REFUSAL_MARKER in line:
        return datetime.now().strftime("%H:%M:%S"), "error", APPLE_REFUSAL
    if line.strip()[:1] in ("{", "}", "[", "]", '"'):
        return None  # détail JSON de la requête refusée : illisible et inutile ici
    found = _ICLOUDPD_LINE.match(line)
    if found:
        clock, level, text = found.groups()
        for pattern, translate in _ICLOUDPD_MESSAGES:
            match = pattern.search(text)
            if match:
                return None if translate is None else (clock, *translate(match))
        return clock, {"WARNING": "warning", "ERROR": "error", "CRITICAL": "error"}.get(level, "detail"), text
    clock = datetime.now().strftime("%H:%M:%S")
    if line.startswith(pipeline.VERIFY_PREFIX):
        return clock, "success" if "tous présents" in line else "error", line
    if line.startswith("  "):
        return clock, "error_item", line.strip()
    if line.startswith("Échec") or "expirée" in line:
        return clock, "error", line
    if line == "Synchronisation terminée.":
        return clock, "success", line
    if line == "Synchronisation interrompue.":
        return clock, "warning", line
    return clock, "step" if line.endswith("…") else "info", line


def thousands(number: int) -> str:
    return f"{number:,}".replace(",", " ")


class MainWindow(GlassBackground):
    RESIZE_MARGIN = 6  # bord sans contenu où la souris redimensionne la fenêtre sans cadre

    def __init__(self):
        super().__init__()
        # Sans barre de titre système : réduire, agrandir et fermer sont dans la fenêtre (TitleBar).
        self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint | Qt.WindowMinMaxButtonsHint)
        self.setMouseTracking(True)
        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(QIcon(str(image("icone.ico"))))
        self.setStyleSheet(STYLE)
        self.setMinimumSize(480, 520)
        available = QApplication.primaryScreen().availableGeometry().height() - 48
        self.resize(520, min(930, available))  # tout le contenu sans défilement si l'écran le permet
        self.sync_thread: SyncThread | None = None
        self.eta_origin = (None, 0.0, 0)  # ((étape, total), instant, fait) au début de l'étape
        self.auth_thread: AuthThread | None = None
        self.reverting_schedule = False
        self.settings = QSettings("AlbumsICloud", "AlbumsICloud")

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.viewport().setAutoFillBackground(False)
        content = QWidget()
        content.setObjectName("content")
        scroll.setWidget(content)
        page = QVBoxLayout(content)
        page.setContentsMargins(16, 0, 16, 4)
        page.setSpacing(0)
        page.addLayout(self.header())
        page.addSpacing(12)
        page.addWidget(self.account_panel())
        page.addWidget(self.library_panel())
        page.addWidget(self.options_panel())
        page.addStretch(1)

        self.title_bar = TitleBar(self)
        layout = QVBoxLayout(self)
        margin = self.RESIZE_MARGIN
        layout.setContentsMargins(margin, 0, margin, 8)
        layout.setSpacing(0)
        layout.addWidget(self.title_bar)
        layout.addWidget(scroll, 1)
        layout.addWidget(self.action_panel())

        self.auto_sync.setChecked(scheduler.is_enabled())
        self.auto_time.setEnabled(self.auto_sync.isChecked())
        self.auto_sync.toggled.connect(self.apply_schedule)
        self.auto_time.timeChanged.connect(self.auto_time_changed)
        self.apple_id.textChanged.connect(self.refresh_account)
        self.folder.textChanged.connect(self.refresh_buttons)
        self.refresh_account()

    # --- construction -------------------------------------------------------

    def header(self) -> QHBoxLayout:
        logo = QLabel()
        logo.setPixmap(QPixmap(str(image("icone.png"))).scaled(
            56, 56, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        logo.setFixedSize(56, 56)
        title = QLabel(APP_NAME)
        title.setObjectName("title")
        subtitle = QLabel("Vos photos iCloud, rangées en albums.")
        subtitle.setObjectName("subtitle")
        texts = QVBoxLayout()
        texts.setSpacing(0)
        texts.addStretch()
        texts.addWidget(title)
        texts.addWidget(subtitle)
        texts.addStretch()
        row = QHBoxLayout()
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(16)
        row.addWidget(logo)
        row.addLayout(texts, 1)
        return row

    def account_panel(self) -> GlassPanel:
        panel = GlassPanel("Compte iCloud")
        self.apple_id = QLineEdit(self.settings.value("apple_id", ""))
        self.apple_id.setPlaceholderText("Identifiant Apple (nom@exemple.com)")
        self.apple_id.setAccessibleName("Identifiant Apple")

        self.password = QLineEdit()
        self.password.setEchoMode(QLineEdit.Password)
        self.password.setAccessibleName("Mot de passe iCloud")
        self.password.returnPressed.connect(self.login)
        # « Oublier » vit dans le champ, pour que celui-ci ne change pas de largeur
        self.forget_button = link_button("Oublier")
        self.forget_button.clicked.connect(self.forget_password)
        inside = QHBoxLayout(self.password)
        inside.setContentsMargins(0, 0, 14, 0)
        inside.addStretch()
        inside.addWidget(self.forget_button)

        self.login_button = QPushButton("Se connecter")
        self.login_button.setFocusPolicy(Qt.TabFocus)
        self.login_button.clicked.connect(self.login)
        self.account_dot = QLabel()
        self.account_dot.setObjectName("dot")
        self.account_dot.setFixedSize(8, 8)
        self.account_state = QLabel()
        self.account_state.setObjectName("state")
        self.account_state.setWordWrap(True)
        state_row = QHBoxLayout()
        state_row.setSpacing(8)
        state_row.addWidget(self.login_button)
        state_row.addSpacing(4)
        state_row.addWidget(self.account_dot, 0, Qt.AlignVCenter)
        state_row.addWidget(self.account_state, 1)
        help_label = QLabel(PASSWORD_HELP)
        help_label.setObjectName("hint")
        help_label.setWordWrap(True)

        panel.body.addWidget(self.apple_id)
        panel.body.addWidget(self.password)
        panel.body.addLayout(state_row)
        panel.body.addWidget(help_label)
        return panel

    def library_panel(self) -> GlassPanel:
        panel = GlassPanel("Photothèque")
        self.open_button = link_button("Ouvrir")
        self.open_button.clicked.connect(self.open_library)
        panel.header.addWidget(self.open_button)

        self.folder = QLineEdit(self.settings.value("folder", ""))
        self.folder.setPlaceholderText("Dossier de la photothèque")
        self.folder.setAccessibleName("Dossier de la photothèque")
        browse = QPushButton("Parcourir…")
        browse.setFocusPolicy(Qt.TabFocus)
        browse.clicked.connect(self.choose_folder)
        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self.folder, 1)
        row.addWidget(browse)
        panel.body.addLayout(row)
        return panel

    def options_panel(self) -> GlassPanel:
        panel = GlassPanel("Options")
        self.reencode = Switch()
        self.reencode.setChecked(self.settings.value("reencode", False, type=bool))
        self.reencode.setAccessibleName("Ré-encoder les vidéos en H.264")
        self.auto_sync = Switch()
        self.auto_sync.setAccessibleName("Synchronisation quotidienne")
        self.auto_time = QTimeEdit(self.saved_auto_time())
        self.auto_time.setDisplayFormat("HH:mm")
        self.auto_time.setAccessibleName("Heure de la synchronisation quotidienne")
        self.auto_time.setFixedWidth(92)
        self.auto_hint = QLabel(AUTO_HINT)
        self.auto_hint.setObjectName("hint")
        self.auto_hint.setWordWrap(True)

        reencode_text = QVBoxLayout()
        reencode_text.setSpacing(0)
        reencode_text.addWidget(QLabel("Ré-encoder les vidéos en H.264"))
        reencode_hint = QLabel("Compatibilité maximale, plus lent.")
        reencode_hint.setObjectName("hint")
        reencode_text.addWidget(reencode_hint)

        auto_title = QHBoxLayout()
        auto_title.setSpacing(12)
        auto_title.addWidget(QLabel("Synchronisation quotidienne"))
        auto_title.addWidget(self.auto_time)
        auto_title.addStretch()
        auto_text = QVBoxLayout()
        auto_text.setSpacing(2)
        auto_text.addLayout(auto_title)
        auto_text.addWidget(self.auto_hint)

        separator = QFrame()
        separator.setObjectName("separator")
        for text, switch in ((reencode_text, self.reencode), (auto_text, self.auto_sync)):
            row = QHBoxLayout()
            row.setSpacing(16)
            row.addLayout(text, 1)
            row.addWidget(switch, 0, Qt.AlignVCenter)
            if text is auto_text:
                panel.body.addWidget(separator)
            panel.body.addLayout(row)
        return panel

    def action_panel(self) -> QWidget:
        panel = GlassPanel()
        panel.setContentsMargins(16, 0, 16, 0)
        self.sync_button = PrimaryButton("Synchroniser")
        self.sync_button.setObjectName("primary")
        self.sync_button.setFocusPolicy(Qt.TabFocus)
        self.sync_button.clicked.connect(self.toggle_sync)
        self.timeline = Timeline()
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setRange(0, 1)
        self.progress.setValue(0)
        self.status = QLabel("Prêt.")
        self.status.setWordWrap(True)  # le temps restant peut allonger la ligne
        self.status.setObjectName("status")
        self.details_button = link_button("Afficher le détail")
        self.details_button.clicked.connect(lambda: self.set_details_visible(not self.journal.isVisible()))
        self.journal = QTextEdit()
        self.journal.setReadOnly(True)
        self.journal.setFixedHeight(200)
        self.journal.document().setMaximumBlockCount(20000)  # garde-fou mémoire : les plus anciennes lignes sont retirées
        self.journal_problems = 0
        self.apple_refused = False  # refus temporaire d'Apple vu dans le journal (voir APPLE_REFUSAL)
        self.journal.setAccessibleName("Journal de la synchronisation")
        self.journal.hide()  # replié par défaut

        status_row = QHBoxLayout()
        status_row.addWidget(self.status, 1)
        status_row.addWidget(self.details_button)
        panel.body.setSpacing(6)
        panel.body.addWidget(self.sync_button)
        panel.body.addWidget(self.timeline)
        panel.body.addWidget(self.progress)
        panel.body.addLayout(status_row)
        panel.body.addWidget(self.journal)
        return panel

    # --- état et réglages ---------------------------------------------------

    def refresh_buttons(self):
        filled = bool(self.apple_id.text().strip() and self.folder.text().strip())
        running = self.sync_thread is not None
        authenticating = self.auth_thread is not None
        self.sync_button.setEnabled(filled and not authenticating)
        self.login_button.setEnabled(filled and not running and not authenticating)
        self.open_button.setEnabled(bool(self.folder.text().strip()))

    def password_saved(self) -> bool:
        apple_id = self.apple_id.text().strip()
        try:
            return bool(apple_id) and downloader.has_password(apple_id)
        except Exception:  # un coffre illisible ne doit pas empêcher d'ouvrir la fenêtre
            return False

    def refresh_account(self):
        """Met à jour le champ mot de passe et la ligne d'état selon l'identifiant saisi."""
        saved = self.password_saved()
        self.password.setPlaceholderText("Mot de passe enregistré" if saved else "Mot de passe")
        self.password.setTextMargins(0, 0, 64 if saved else 0, 0)
        self.forget_button.setVisible(saved)
        if saved:
            self.set_account_state("Mot de passe enregistré", "ok")
        else:
            self.set_account_state("Aucun mot de passe enregistré", "")
        self.refresh_buttons()

    def set_account_state(self, text: str, state: str):
        self.account_state.setText(text)
        set_state(self.account_state, "error" if state == "error" else "")
        set_state(self.account_dot, state)

    def config(self) -> Config:
        return Config(self.apple_id.text().strip(), Path(self.folder.text().strip()), self.reencode.isChecked())

    def saved_auto_time(self) -> QTime:
        saved = QTime.fromString(str(self.settings.value("auto_time", DEFAULT_AUTO_TIME)), "HH:mm")
        return saved if saved.isValid() else QTime.fromString(DEFAULT_AUTO_TIME, "HH:mm")

    def save_settings(self):
        self.settings.setValue("apple_id", self.apple_id.text().strip())
        self.settings.setValue("folder", self.folder.text().strip())
        self.settings.setValue("reencode", self.reencode.isChecked())
        self.settings.setValue("auto_time", self.auto_time.time().toString("HH:mm"))

    def set_status(self, text: str, error: bool = False):
        self.status.setText(text)
        set_state(self.status, "error" if error else "")

    def set_details_visible(self, visible: bool):
        self.journal.setVisible(visible)
        self.details_button.setText("Masquer le détail" if visible else "Afficher le détail")

    # --- synchronisation automatique ----------------------------------------

    def auto_time_changed(self):
        if self.auto_sync.isChecked():
            self.apply_schedule()

    def apply_schedule(self):
        if self.reverting_schedule:
            return
        self.save_settings()  # la tâche planifiée relit ces réglages
        try:
            if self.auto_sync.isChecked():
                scheduler.enable(self.auto_time.time().toString("HH:mm"))
            else:
                scheduler.disable()
        except RuntimeError as error:
            self.auto_hint.setText(f"Impossible de régler la synchronisation : {error}")
            set_state(self.auto_hint, "error")
            self.reverting_schedule = True  # revient à l'état réel sans relancer apply_schedule
            self.auto_sync.setChecked(scheduler.is_enabled())
            self.reverting_schedule = False
        else:
            self.auto_hint.setText(AUTO_HINT)
            set_state(self.auto_hint, "")
        self.auto_time.setEnabled(self.auto_sync.isChecked())

    # --- actions ------------------------------------------------------------

    def choose_folder(self):
        chosen = QFileDialog.getExistingDirectory(self, "Choisir le dossier de la photothèque", self.folder.text())
        if chosen:
            self.folder.setText(os.path.normpath(chosen))

    def forget_password(self):
        try:
            downloader.forget_password(self.apple_id.text().strip())
        except Exception as error:
            self.set_account_state(f"Impossible d'oublier le mot de passe : {error}", "error")
            return
        self.refresh_account()

    def login(self):
        apple_id = self.apple_id.text().strip()
        if not self.login_button.isEnabled():
            return
        typed = self.password.text()
        self.password.clear()  # le mot de passe ne reste jamais dans la fenêtre
        try:
            if typed:
                downloader.save_password(apple_id, typed)
            elif not self.password_saved():
                self.set_account_state("Saisissez votre mot de passe iCloud.", "error")
                self.password.setFocus()
                return
        except Exception as error:
            self.set_account_state(f"Mot de passe non enregistré : {error}", "error")
            return
        finally:
            typed = ""
        self.refresh_account()
        self.save_settings()
        self.apple_refused = False
        self.auth_thread = AuthThread(self.config())
        self.auth_thread.log.connect(self.add_log)
        self.auth_thread.code_requested.connect(self.ask_code)
        self.auth_thread.finished_with.connect(self.auth_finished)
        self.auth_thread.start()
        self.set_account_state("Connexion en cours…", "")
        self.refresh_buttons()

    def ask_code(self):
        code, accepted = QInputDialog.getText(
            self, APP_NAME,
            "Code de vérification à 6 chiffres reçu sur vos appareils Apple\n(ou « a » pour le recevoir par SMS) :",
        )
        code = code.strip()
        self.auth_thread.answer(code if accepted and code else None)

    def auth_finished(self, opened: bool):
        self.auth_thread.wait()
        self.auth_thread = None
        if opened:
            self.set_account_state("Connexion réussie", "ok")
        elif self.apple_refused:
            self.set_account_state("Refus temporaire d'Apple : réessayez dans quelques heures.", "error")
        else:
            self.set_account_state("La connexion a échoué.", "error")
            self.set_details_visible(True)
        self.refresh_buttons()

    def open_library(self):
        Path(self.folder.text().strip()).mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(self.folder.text().strip()))

    def toggle_sync(self):
        if self.sync_thread is not None:  # « Arrêter »
            self.sync_thread.stop_requested = True
            self.sync_button.setEnabled(False)
            self.set_status("Arrêt en cours…")
            return
        self.save_settings()
        self.journal.clear()
        self.journal_problems = 0
        self.apple_refused = False
        self.progress.setRange(0, 0)  # indéterminée tant que le total est inconnu
        self.timeline.reset()
        self.set_status("Synchronisation en cours…")
        self.sync_thread = SyncThread(self.config())
        self.sync_thread.log.connect(self.add_log)
        self.sync_thread.progress.connect(self.set_progress)
        self.sync_thread.finished_with.connect(self.sync_finished)
        self.sync_thread.start()
        self.sync_button.setText("Arrêter")
        self.refresh_buttons()

    def add_log(self, line: str):
        described = describe_log(line)
        if described is None:
            return
        clock, level, text = described
        self.journal_problems += level in PROBLEM_LEVELS
        self.apple_refused = self.apple_refused or text == APPLE_REFUSAL
        indent = 72 if level == "error_item" else 56  # retrait suspendu : la suite d'une ligne longue s'aligne sur le texte
        self.journal.append(
            f'<p style="margin:0 0 2px {indent}px; text-indent:-{indent}px">'
            f'<span style="color:#6C6C70">{clock}</span>&nbsp;&nbsp;{"&nbsp;" * 4 if level == "error_item" else ""}'
            f'<span style="{LOG_STYLES[level]}">{html.escape(text)}</span></p>')

    def set_progress(self, done: int, total: int, stage: str):
        counter = f"{thousands(done)} / {thousands(total)}" if total else ""
        if stage == STAGE_CONVERT and self.timeline.main_stage == STAGE_DOWNLOAD:
            self.timeline.run_alongside(stage, counter)  # barre et temps restant suivent le téléchargement
            return
        self.progress.setRange(0, total)  # total == 0 : barre indéterminée
        self.progress.setValue(done if total else 0)
        self.timeline.advance(stage, counter)
        # Temps restant extrapolé depuis le rythme moyen de l'étape en cours, affiché après 5 s de mesure.
        if self.eta_origin[0] != (stage, total):
            self.eta_origin = ((stage, total), time.monotonic(), done)
        _, started_at, started_done = self.eta_origin
        elapsed = time.monotonic() - started_at
        if self.sync_thread is None or self.sync_thread.stop_requested:
            return  # garde « Arrêt en cours… »
        status = "Synchronisation en cours…"
        if total and done > started_done and elapsed >= 5:
            status += " " + remaining_time(elapsed / (done - started_done) * (total - done)) + " pour cette étape."
        self.set_status(status)

    def sync_finished(self, result: str):
        self.sync_thread.wait()
        self.sync_thread = None
        self.sync_button.setText("Synchroniser")
        self.progress.setRange(0, 1)
        self.progress.setValue(1 if result == SYNC_DONE else 0)
        self.refresh_buttons()
        if result == SYNC_DONE:
            self.timeline.complete()
        else:
            self.timeline.fail()
        if result == SYNC_AUTH_REQUIRED:
            self.set_status("Connexion iCloud requise.", error=True)
            self.set_account_state("Session absente ou expirée : cliquez sur « Se connecter ».", "error")
            self.add_log("Votre session iCloud est absente ou expirée. Cliquez sur « Se connecter », "
                         "saisissez le code de vérification, puis relancez la synchronisation.")
        elif result == SYNC_FAILED and self.apple_refused:
            self.set_status("Refus temporaire d'Apple : réessayez dans quelques heures.", error=True)
        elif result == SYNC_FAILED:
            self.set_status("La synchronisation a échoué.", error=True)
            self.set_details_visible(True)
        else:
            self.set_status({
                SYNC_DONE: "Synchronisation terminée.",
                SYNC_STOPPED: "Synchronisation interrompue.",
            }[result])
        if self.journal_problems and result in (SYNC_DONE, SYNC_STOPPED):
            self.set_status({SYNC_DONE: "Terminée, à vérifier :", SYNC_STOPPED: "Interrompue, à vérifier :"}[result],
                            error=True)
            self.set_details_visible(True)

    # --- fenêtre sans cadre ---------------------------------------------------

    def showEvent(self, event):
        super().showEvent(event)
        if sys.platform == "win32":
            try:  # Windows 11 : coins arrondis comme une fenêtre native (sans effet sous Windows 10)
                preference = ctypes.c_int(2)  # DWMWCP_ROUND
                ctypes.windll.dwmapi.DwmSetWindowAttribute(
                    int(self.winId()), 33, ctypes.byref(preference), ctypes.sizeof(preference))  # 33 : DWMWA_WINDOW_CORNER_PREFERENCE
            except (AttributeError, OSError):
                pass

    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == QEvent.Type.WindowStateChange and hasattr(self, "title_bar"):
            self.title_bar.refresh()

    def paintEvent(self, event):
        super().paintEvent(event)
        if not self.isMaximized():  # liseré : sans cadre, la fenêtre se perdrait sur un fond clair
            painter = QPainter(self)
            painter.setPen(QPen(QColor(60, 60, 67, 70), 1))
            painter.drawRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5))

    def _resize_edges(self, position) -> Qt.Edge:
        if self.isMaximized():
            return Qt.Edge(0)
        margin, edges = self.RESIZE_MARGIN, Qt.Edge(0)
        if position.x() < margin:
            edges |= Qt.LeftEdge
        if position.x() >= self.width() - margin:
            edges |= Qt.RightEdge
        if position.y() < margin:
            edges |= Qt.TopEdge
        if position.y() >= self.height() - margin:
            edges |= Qt.BottomEdge
        return edges

    def mouseMoveEvent(self, event):
        edges = self._resize_edges(event.position())
        cursors = {Qt.LeftEdge: Qt.SizeHorCursor, Qt.RightEdge: Qt.SizeHorCursor, Qt.TopEdge: Qt.SizeVerCursor,
                   Qt.BottomEdge: Qt.SizeVerCursor, Qt.LeftEdge | Qt.TopEdge: Qt.SizeFDiagCursor,
                   Qt.RightEdge | Qt.BottomEdge: Qt.SizeFDiagCursor, Qt.RightEdge | Qt.TopEdge: Qt.SizeBDiagCursor,
                   Qt.LeftEdge | Qt.BottomEdge: Qt.SizeBDiagCursor}
        if edges in cursors:
            self.setCursor(cursors[edges])
        else:
            self.unsetCursor()

    def mousePressEvent(self, event):
        edges = self._resize_edges(event.position())
        if event.button() == Qt.LeftButton and edges:
            self.windowHandle().startSystemResize(edges)

    def closeEvent(self, event):
        self.password.clear()
        self.save_settings()
        if self.auth_thread is not None:
            self.auth_thread.answer(None)  # débloque l'attente du code et arrête icloudpd
            self.auth_thread.wait()
        if self.sync_thread is not None:
            self.sync_thread.stop_requested = True
            self.sync_thread.wait()
        super().closeEvent(event)
