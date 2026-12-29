"""As peças da interface: botões, linhas clicáveis, chaves, sombra e o esfumado das listas.

Todas respondem ao mouse do mesmo jeito. O realce é um véu claro e translúcido que acende e apaga em um décimo de
segundo, e por isso serve sobre qualquer fundo. Quem anda pelo teclado vê um anel na cor da luz do peito do mascote.
As cores e as medidas vêm do ``ui``; o estilo de cada peça se escolhe pelo nome dela, como na folha de estilo.
"""

from __future__ import annotations

import ctypes
import sys

from PySide6.QtCore import QEasingCurve, QEvent, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QIcon, QLinearGradient, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget

from . import ui

# nome -> (fundo parado, fundo com o mouse, fundo apertado, raio). Um número é a força do véu; um texto, uma cor.
_FILLS = {
    "primary": (ui.ACCENT, ui.ACCENT_HOVER, ui.ACCENT_DOWN, 8),
    "danger": (ui.DANGER, ui.DANGER_HOVER, ui.DANGER_DOWN, 8),
    "ghost": (0.07, 0.12, 0.17, 8),
    "option": (0.05, 0.11, 0.16, 9),
    "attach": (0.07, 0.12, 0.17, 8),
    "seg": (0.0, 0.07, 0.12, 7),
    "pill": (0.05, 0.10, 0.15, 8),
    "plus": (0.07, 0.13, 0.18, 99),
    "mic": (0.0, 0.10, 0.16, 99),
    "send": (ui.ACCENT, ui.ACCENT_HOVER, ui.ACCENT_DOWN, 99),
    "suggest": (0.0, 0.06, 0.11, 10),
    "newchat": (0.0, 0.06, 0.11, 9),
    "chatitem": (0.0, 0.06, 0.10, 10),
    "slashrow": (0.0, 0.0, 0.12, 8),
    "textlink": (0.0, 0.07, 0.12, 7),
    "copy": (0.0, 0.08, 0.14, 7),
    "jump": (ui.HOVER_RAISED, ui.PRESSED, ui.LINE_STRONG, 99),
    "deskbar": (0.05, 0.10, 0.15, 10),
    "tools": (0.0, 0.06, 0.10, 7),
    "poprow": (0.0, 0.08, 0.13, 8),
    "delete": (0.0, 0.10, 0.16, 7),
    "toggle": (0.0, 0.0, 0.0, 9),
    "optrow": (0.0, 0.06, 0.10, 9),
    "": (0.0, 0.08, 0.14, 8),
}
_CHOSEN = {"seg": 0.16, "pill": 0.22, "chatitem": 0.08, "slashrow": 0.10, "poprow": 0.10, "option": 0.13}  # a opção em vigor


def calm() -> bool:
    """O usuário pediu ao Windows para não animar as janelas?"""
    if sys.platform != "win32":
        return False
    wanted = ctypes.c_int(1)
    try:
        ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(wanted), 0)  # SPI_GETCLIENTAREAANIMATION
    except (AttributeError, OSError):
        return False
    return not wanted.value


def _mix(a: QColor, b: QColor, t: float) -> QColor:
    return QColor.fromRgbF(*(x + (y - x) * t for x, y in zip(a.getRgbF(), b.getRgbF())))


def _paint(value) -> QColor:
    return ui.veil(value) if isinstance(value, float) else QColor(value)


class Glow:
    """O realce de uma peça que se clica. Quem herda chama ``_glow`` ao nascer."""

    MS = 110

    def _glow(self) -> None:
        self._over, self._level, self._ring = False, 0.0, False
        self._fade = QVariantAnimation(self)
        self._fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade.setDuration(self.MS)
        self._fade.valueChanged.connect(self._on_fade)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def _on_fade(self, value) -> None:
        self._level = float(value)
        self.update()

    def light(self, on: bool) -> None:
        self._over = on
        goal = 1.0 if on else 0.0
        self._fade.stop()
        if goal == self._level:
            return
        if not self.isVisible() or calm():
            self._on_fade(goal)
            return
        self._fade.setStartValue(self._level)
        self._fade.setEndValue(goal)
        self._fade.start()

    def _pressed(self) -> bool:
        return False

    def _paint_glow(self) -> None:
        name = self.objectName()
        rest, hover, down, radius = _FILLS.get(name, _FILLS[""])
        if self.property("current") == "true" or self.property("active") == "true":
            rest = _CHOSEN.get(name, 0.10)
            hover = max(hover, rest + 0.03) if isinstance(hover, float) else hover
        if self.property("recording") == "true" or self.property("armed") == "true":
            rest, hover, down = ui.DANGER, ui.DANGER_HOVER, ui.DANGER_DOWN
        if self.property("off") == "true":
            hover = down = rest
        if not self.isEnabled():
            rest = hover = down = 0.07 if name in ("send", "primary", "ghost") else 0.0
        fill = _paint(down) if self._pressed() else _mix(_paint(rest), _paint(hover), self._level)
        box = QRectF(self.rect())
        radius = min(radius * ui.K, box.height() / 2, box.width() / 2)
        ring = self._ring and self.hasFocus()
        if not fill.alpha() and not ring:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRoundedRect(box, radius, radius)
        if ring:
            width = 1.6 * ui.K
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.setPen(QPen(QColor(ui.LIGHT), width))
            painter.drawRoundedRect(box.adjusted(width / 2, width / 2, -width / 2, -width / 2), radius, radius)
        painter.end()

    def _focus(self, event, into: bool) -> None:
        """O anel é só de quem chegou pelo teclado: um clique não o acende."""
        self._ring = into and event.reason() in (Qt.FocusReason.TabFocusReason, Qt.FocusReason.BacktabFocusReason,
                                                 Qt.FocusReason.OtherFocusReason)
        self.update()


class _Button(Glow):
    def _born(self) -> None:
        self._glow()
        self._plain = ""
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)  # chega pelo Tab; um clique não tira o cursor do campo de texto

    def _pressed(self) -> bool:
        return self.isDown()

    def write(self, text: str) -> None:
        """O texto como ele é: sem isto, o Qt lê um "&" como atalho e o esconde."""
        self._plain = text

    def wrote(self) -> str:
        return self._plain


class Button(_Button, QToolButton):
    """O botão comum. O nome diz o estilo: "primary", "ghost", "danger", "textlink", "seg"…"""

    def __init__(self, text: str = "", name: str = "") -> None:
        QToolButton.__init__(self)
        self._born()
        if name:
            self.setObjectName(name)
        if text:
            self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - nome do Qt
        self.write(text)
        super().setText(text.replace("&", "&&"))

    def text(self) -> str:
        return self.wrote()

    def paintEvent(self, event) -> None:
        self._paint_glow()
        super().paintEvent(event)

    def enterEvent(self, event) -> None:
        self.light(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.light(False)
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._focus(event, True)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._focus(event, False)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)


class WideButton(_Button, QPushButton):
    """Um botão da largura da linha, com o texto à esquerda."""

    def __init__(self, text: str = "", name: str = "") -> None:
        QPushButton.__init__(self)
        self._born()
        if name:
            self.setObjectName(name)
        if text:
            self.setText(text)

    def setText(self, text: str) -> None:  # noqa: N802 - nome do Qt
        self.write(text)
        super().setText(text.replace("&", "&&"))

    def text(self) -> str:
        return self.wrote()

    def paintEvent(self, event) -> None:
        self._paint_glow()
        super().paintEvent(event)

    def enterEvent(self, event) -> None:
        self.light(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.light(False)
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._focus(event, True)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._focus(event, False)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            self.click()
            return
        super().keyPressEvent(event)


class IconButton(Button):
    """Botão de ícone: o traço clareia quando o mouse está em cima."""

    def __init__(self, name: str, size: int, color: str = ui.MUTED, hover: str = ui.TEXT) -> None:
        super().__init__()
        self._size = size
        self.setIconSize(QSize(size, size))
        self.set_icon(name, color, hover)

    def set_icon(self, name: str, color: str = ui.MUTED, hover: str = ui.TEXT) -> None:
        self.icon_name = name
        self._icons = (ui.icon(name, color, self._size), ui.icon(name, hover, self._size))
        for icon in self._icons:  # desativado, o traço fica apagado, e não quase invisível
            icon.addPixmap(ui.pixmap(name, ui.FAINT, self._size), QIcon.Mode.Disabled)
        self.setIcon(self._icons[1 if self.underMouse() else 0])

    def enterEvent(self, event) -> None:
        self.setIcon(self._icons[1])
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.setIcon(self._icons[0])
        super().leaveEvent(event)


class Chip(Button):
    """Um nome que abre um menu: o principal em destaque, os detalhes apagados e a seta logo depois do texto."""

    def __init__(self, name: str) -> None:
        super().__init__(name=name)
        self._parts: list[str] = []
        self._shown: list[str] = []

    def set_parts(self, parts: list[str], width: int) -> None:
        """``width`` é o máximo que o botão ocupa: o que não cabe termina em reticências."""
        self._parts, self._room = list(parts), width
        self._cut()

    def _cut(self) -> None:
        self.ensurePolished()
        metrics, S = self.fontMetrics(), ui.S
        room, self._shown = self._room - S(8) * 2 - S(16), []
        for part in self._parts:
            shown = metrics.elidedText(part, Qt.TextElideMode.ElideRight, max(0, room))
            if not shown or (shown != part and self._shown and len(shown) < 4):
                break
            self._shown.append(shown)
            room -= metrics.horizontalAdvance(shown) + S(5)
        self.write(" ".join(self._parts))
        self.setAccessibleName(self.wrote())
        self.updateGeometry()
        self.update()

    def changeEvent(self, event) -> None:
        super().changeEvent(event)
        if event.type() == QEvent.Type.FontChange and self._parts:
            self._cut()

    def sizeHint(self) -> QSize:
        self.ensurePolished()
        metrics, S = self.fontMetrics(), ui.S
        text = sum(metrics.horizontalAdvance(part) for part in self._shown) + S(5) * max(0, len(self._shown) - 1)
        return QSize(text + S(8) * 2 + S(16), metrics.height() + S(6) * 2)

    minimumSizeHint = sizeHint

    def paintEvent(self, _event) -> None:
        self._paint_glow()
        S = ui.S
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setFont(self.font())
        x, auto = S(8), self.property("auto") == "true"
        for i, part in enumerate(self._shown):
            live = auto and i == len(self._parts) - 1  # "Auto" fica aceso: a IA está agindo sem perguntar
            painter.setPen(QColor(ui.LIGHT if live else ui.TEXT if i == 0 else ui.MUTED))
            wide = self.fontMetrics().horizontalAdvance(part)
            painter.drawText(QRectF(x, 0, wide + 2, self.height()), Qt.AlignmentFlag.AlignVCenter, part)
            x += wide + S(5)
        side = S(11)
        painter.drawPixmap(QPointF(x - S(1), (self.height() - side) / 2 + ui.K * 0.5), ui.pixmap("down", ui.FAINT, side))
        painter.end()


class ClickFrame(Glow, QFrame):
    """Linha clicável. Fica com o clique: se ele subisse até a janela, viraria arrasto e nunca chegaria aqui."""

    clicked = Signal()

    def __init__(self, parent=None) -> None:
        QFrame.__init__(self, parent)
        self._glow()
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self._down = False

    def _pressed(self) -> bool:
        return self._down

    def paintEvent(self, event) -> None:
        self._paint_glow()
        super().paintEvent(event)

    def enterEvent(self, event) -> None:
        self.light(True)
        super().enterEvent(event)

    def leaveEvent(self, event) -> None:
        self.light(False)
        super().leaveEvent(event)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._focus(event, True)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self._focus(event, False)

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
            return
        super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:
        self._down = event.button() == Qt.MouseButton.LeftButton
        self.update()
        event.accept()

    def mouseReleaseEvent(self, event) -> None:
        down, self._down = self._down, False
        self.update()
        if down and event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()
        event.accept()


class HoverRow(ClickFrame):
    """Uma linha com um botão que só aparece com o mouse nela ou com o teclado, sem mudar nada de lugar."""

    def __init__(self) -> None:
        super().__init__()
        self._extra: list[QWidget] = []

    def reveal(self, widget: QWidget) -> None:
        policy = widget.sizePolicy()
        policy.setRetainSizeWhenHidden(True)
        widget.setSizePolicy(policy)
        widget.installEventFilter(self)
        widget.hide()
        self._extra.append(widget)

    def _tell(self) -> None:
        try:
            for widget in self._extra:
                armed = widget.property("armed") == "true"
                widget.setVisible(armed or self.underMouse() or self.hasFocus() or widget.hasFocus())
        except RuntimeError:  # a lista foi refeita
            pass

    def eventFilter(self, _watched, event) -> bool:
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut, QEvent.Type.DynamicPropertyChange):
            QTimer.singleShot(0, self, self._tell)
        return False

    def enterEvent(self, event) -> None:
        super().enterEvent(event)
        self._tell()

    def leaveEvent(self, event) -> None:
        super().leaveEvent(event)
        QTimer.singleShot(0, self, self._tell)

    def focusInEvent(self, event) -> None:
        super().focusInEvent(event)
        self._tell()

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        QTimer.singleShot(0, self, self._tell)


class OptionRow(ClickFrame):
    """Uma resposta pronta da IA: o número que os dedos mostram, o texto inteiro e a explicação embaixo. Na escolha de
    várias, a marcada troca o número por um sinal de certo."""

    def __init__(self, text: str, detail: str = "", number: str = "", picked: bool = False) -> None:
        super().__init__()
        self.setObjectName("option")
        self.text, self.picked = text, picked
        self.setProperty("current", "true" if picked else "false")
        self.setAccessibleName(f"{number}. {text}" if number else text)
        S = ui.S
        line = QHBoxLayout(self)
        line.setContentsMargins(S(8), S(7), S(10), S(7))
        line.setSpacing(S(10))
        if number:
            badge = QLabel(number)
            badge.setObjectName("optionkey")
            badge.setProperty("picked", "true" if picked else "false")
            badge.setAlignment(Qt.AlignmentFlag.AlignCenter)
            badge.setFixedSize(S(20), S(20))
            if picked:
                badge.setPixmap(ui.pixmap("check", ui.LIGHT_INK, S(14)))
            line.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        self._indent = S(8) + S(10) + (S(20) + S(10) if number else 0)
        texts = QVBoxLayout()
        texts.setContentsMargins(0, S(1), 0, 0)
        texts.setSpacing(S(1))
        self._labels = [plain(words, name) for words, name in ((text, "optiontext"), (detail, "optionsub")) if words]
        for label in self._labels:
            label.setWordWrap(True)
            texts.addWidget(label)
        texts.addStretch(1)
        line.addLayout(texts, 1)

    def fit(self, width: int) -> None:
        """O texto inteiro nesta largura, em quantas linhas precisar."""
        for label in self._labels:
            ui.fit(label, width - self._indent)
        S = ui.S
        words = sum(label.height() for label in self._labels) + S(1) * len(self._labels)
        self.setFixedSize(width, 2 * S(7) + max(words, S(20)))


def plain(text: str, name: str = "") -> QLabel:
    """Um rótulo que mostra o texto como ele é. O QLabel comum troca de modo sozinho quando acha algo parecido com HTML,
    e aí um comando ou uma mensagem de fora podem esconder um pedaço de si mesmos."""
    label = QLabel()
    label.setTextFormat(Qt.TextFormat.PlainText)
    label.setText(text)
    if name:
        label.setObjectName(name)
    return label


class FieldBox(QFrame):
    """A moldura de um campo de várias linhas, igual à dos campos de uma: acende quando se escreve nele."""

    def __init__(self, edit: QWidget) -> None:
        super().__init__()
        self.setObjectName("fieldbox")
        self.edit = edit
        box = QVBoxLayout(self)
        box.setContentsMargins(ui.S(10), ui.S(7), ui.S(5), ui.S(7))
        box.addWidget(edit)
        edit.installEventFilter(self)

    def eventFilter(self, _watched, event) -> bool:
        if event.type() in (QEvent.Type.FocusIn, QEvent.Type.FocusOut):
            self.setProperty("focused", "true" if event.type() == QEvent.Type.FocusIn else "false")
            self.style().unpolish(self)
            self.style().polish(self)
        return False


class Switch(QWidget):
    """Chave liga/desliga desenhada, só para mostrar o estado. Ligada, ela é a luz do peito acesa."""

    def __init__(self, on: bool, scale: float, enabled: bool = True) -> None:
        super().__init__()
        self.on = on
        self.live = enabled
        self._at = 1.0 if on else 0.0
        self._slide = QVariantAnimation(self)
        self._slide.setDuration(150)
        self._slide.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._slide.valueChanged.connect(self._move_to)
        self.setFixedSize(round(30 * scale), round(18 * scale))
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)

    def _move_to(self, value) -> None:
        self._at = float(value)
        self.update()

    def set_on(self, on: bool) -> None:
        self.on = on
        self._slide.stop()
        goal = 1.0 if on else 0.0
        if not self.isVisible() or calm():
            self._move_to(goal)
            return
        self._slide.setStartValue(self._at)
        self._slide.setEndValue(goal)
        self._slide.start()

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setOpacity(1.0 if self.live else 0.45)
        painter.setPen(Qt.PenStyle.NoPen)
        radius = self.height() / 2
        painter.setBrush(_mix(ui.veil(0.17), QColor(ui.LIGHT), self._at))
        painter.drawRoundedRect(QRectF(self.rect()), radius, radius)
        gap = self.height() * 0.17
        knob = self.height() - 2 * gap
        x = gap + (self.width() - knob - 2 * gap) * self._at
        painter.setBrush(_mix(QColor(ui.MUTED), QColor(ui.LIGHT_INK), self._at))
        painter.drawEllipse(QRectF(x, gap, knob, knob))


class Scroll(QScrollArea):
    """Uma página que rola. A barra ocupa a margem da direita: o conteúdo tem a mesma largura com ou sem ela."""

    GUTTER = 10  # a folga à direita, onde a barra aparece

    def __init__(self, gap: float = 8, left: float = 0, color: str = ui.BG) -> None:
        """``color`` é o fundo de onde a página fica, para o esfumado da borda sumir nele."""
        super().__init__()
        self.setObjectName("chatview")
        self.setWidgetResizable(True)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.viewport().setAutoFillBackground(False)
        self.body = QWidget()
        self.body.setObjectName("listbody")
        self.column = QVBoxLayout(self.body)
        self._left = left
        self.column.setContentsMargins(ui.S(left), 0, ui.S(self.GUTTER), ui.S(6))
        self.column.setSpacing(ui.S(gap))
        self.setWidget(self.body)
        self.edge = Edge(self, ui.S(18), color)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        bar = self.width() - self.viewport().width()
        margins = self.column.contentsMargins()
        right = max(0, ui.S(self.GUTTER) - bar)
        if margins.right() != right:
            self.column.setContentsMargins(margins.left(), margins.top(), right, margins.bottom())


class Edge(QWidget):
    """O esfumado na borda de uma lista que rola: o texto some aos poucos, em vez de ser cortado no meio da linha."""

    def __init__(self, area, height: int, color: str = ui.BG, radius: float = 0) -> None:
        """``radius``: os cantos da área, quando ela vai até a borda de um cartão redondo."""
        super().__init__(area)
        self._area, self._tall, self._color, self._radius = area, height, color, radius
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        area.viewport().installEventFilter(self)
        bar = area.verticalScrollBar()
        bar.valueChanged.connect(lambda _value: self.update())
        bar.rangeChanged.connect(lambda _low, _high: self.update())
        self._fit()

    def _fit(self) -> None:
        self.setGeometry(self._area.viewport().geometry())
        self.raise_()

    def eventFilter(self, _watched, event) -> bool:
        if event.type() in (QEvent.Type.Resize, QEvent.Type.Move, QEvent.Type.Show):
            self._fit()
        return False

    def paintEvent(self, _event) -> None:
        bar = self._area.verticalScrollBar()
        painter = QPainter(self)
        if self._radius:
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)
            corners = QPainterPath()
            corners.addRoundedRect(QRectF(self.rect()), self._radius, self._radius)
            painter.setClipPath(corners)
        solid, clear = QColor(self._color), QColor(self._color)
        clear.setAlpha(0)
        for room, at, way in ((bar.value() - bar.minimum(), 0, 1), (bar.maximum() - bar.value(), self.height(), -1)):
            tall = min(self._tall, room)  # perto do fim, o esfumado encolhe: a primeira e a última linha ficam limpas
            if tall <= 0:
                continue
            shade = QLinearGradient(QPointF(0, at), QPointF(0, at + way * tall))
            shade.setColorAt(0, solid)
            shade.setColorAt(1, clear)
            painter.fillRect(QRectF(0, at if way > 0 else at - tall, self.width(), tall), shade)
        painter.end()


class SideEdge(QWidget):
    """O esfumado à direita de um texto que rola para o lado: mostra que a linha continua."""

    def __init__(self, area, parent: QWidget, wide: int, color: str) -> None:
        super().__init__(parent)
        self._area, self._wide, self._color = area, wide, color
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        bar = area.horizontalScrollBar()
        bar.valueChanged.connect(lambda _value: self.update())
        bar.rangeChanged.connect(lambda _low, _high: self.update())

    def place(self) -> None:
        box = self._area.geometry()
        self.setGeometry(box.right() + 1 - self._wide, box.top(), self._wide, box.height())
        self.raise_()

    def paintEvent(self, _event) -> None:
        bar = self._area.horizontalScrollBar()
        if bar.value() >= bar.maximum():
            return
        solid, clear = QColor(self._color), QColor(self._color)
        clear.setAlpha(0)
        shade = QLinearGradient(QPointF(0, 0), QPointF(self.width(), 0))
        shade.setColorAt(0, clear)
        shade.setColorAt(1, solid)
        painter = QPainter(self)
        painter.fillRect(self.rect(), shade)
        painter.end()


def shadow(painter: QPainter, box: QRectF, radius: float, spread: int, strength: float = 1.0) -> None:
    """A sombra de um painel ou menu, em camadas: a soma delas dá o esfumado. Um efeito gráfico do Qt faria cada
    realce de botão redesenhar o painel inteiro."""
    painter.save()
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.setPen(Qt.PenStyle.NoPen)
    spread = max(4, spread)
    for step in range(spread, 0, -1):
        near = 1 - step / spread
        painter.setBrush(QColor(4, 8, 12, round(strength * (2 + 11 * near ** 2.2))))
        painter.drawRoundedRect(box.adjusted(-step, -step, step, step), radius + step, radius + step)
    painter.restore()
