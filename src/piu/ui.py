"""Tema do mascote: cores, folha de estilo com escala e ícones desenhados em código."""

from __future__ import annotations

import re

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QGuiApplication, QIcon, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import QLabel

# Identidade própria, tirada do mascote. O painel é ardósia fria, que contrasta com o corpo colorido dele em vez de
# imitá-lo. O creme é o rosto: aparece uma vez por tela, na ação principal. A "luz" é a do peito: marca o que está vivo
# (ligado, com o foco, ouvindo, trabalhando, um link). O resto não tem borda: o que separa é o tom, a sombra e o espaço.
BG = "#1A1F25"  # painel
SURFACE = "#242A31"  # menus e cartões que flutuam sobre o painel
RAISED = "#262C34"  # compositor, balão do usuário, campos
HOVER = "#323A43"  # fundo cheio de uma linha escolhida, onde o véu não serve
HOVER_RAISED = "#39424C"
PRESSED = "#46505B"
BORDER = "#333B44"
LINE_STRONG = "#4A545F"  # a linha que separa o cabeçalho dos dados
TEXT = "#ECEFF1"
MUTED = "#AEB8C1"
FAINT = "#929FAA"  # o mais apagado que ainda se lê: contraste acima de 4,5 até sobre o compositor
INK = "#1E2329"  # traço e texto sobre o creme
ACCENT = "#F4EADF"  # creme: a ação principal
ACCENT_HOVER = "#FFF7EE"
ACCENT_DOWN = "#DFD3C6"
LIGHT = "#57CFDC"  # a luz do peito
LIGHT_DIM = "#2B626D"  # seleção de texto
LIGHT_INK = "#0F2B30"  # traço sobre a luz
DANGER = "#EF6B63"
DANGER_HOVER = "#F58A83"
DANGER_DOWN = "#D9574F"
OK = "#7CCB9B"
LINK = "#7ADBE6"
LINK_LINE = "#2F6F78"
CODE_BG = "#13171C"  # bloco de código: mais fundo que o painel
CODE_INLINE = "#2D353E"
CODE_TEXT = "#DCE2E6"
CODE_COLORS = {"comment": "#93A0AB", "string": "#A8D3A0", "number": "#E7C08A", "word": "#7FD3DE",
               "removed": "#F08C85"}

# Todas vêm com o Windows 10 e 11 (a Segoe UI Variable, só com o 11: a segunda da lista cobre o 10).
SANS = ["Segoe UI Variable Text", "Segoe UI"]
DISPLAY = ["Bahnschrift SemiBold", "Segoe UI Semibold"]  # a voz do mascote: o cumprimento e os títulos
MONO = ["Cascadia Mono", "Consolas"]
_DISPLAY = '"Bahnschrift SemiBold", "Segoe UI Semibold"'

K = 1.0  # a escala da interface em vigor


def S(value: float) -> int:
    """Uma medida em pixels, na escala em vigor."""
    return round(value * K)


def veil(strength: float) -> QColor:
    """Um véu claro e translúcido: o realce de quem está sob o mouse, sobre qualquer fundo."""
    return QColor(228, 236, 243, round(255 * strength))


def _veil(strength: float) -> str:
    return "rgba(228, 236, 243, %d)" % round(255 * strength)


_LINE = _veil(0.085)  # a linha fina que separa, quando o espaço não basta

# Medidas: letras de 11 (apoio), 12 (controles), 13 (texto), 15 (título da página) e 23 (cumprimento); cantos de 18
# (painel), 14 (cartões e menus) e 8 (controles).
_TEMPLATE = f"""
QLabel, QLineEdit, QPlainTextEdit, QTextBrowser {{ selection-background-color: {LIGHT_DIM}; selection-color: {TEXT}; }}
#panel {{ background: {BG}; border: 1px solid {_veil(0.10)}; border-top-color: {_veil(0.17)}; border-radius: 18px; }}
#viewer {{ background: {BG}; }}
#title {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
#title[page="true"] {{ font-family: {_DISPLAY}; font-size: 15px; font-weight: 400; }}
#status {{ color: {FAINT}; font-size: 11px; }}
#note {{ color: {MUTED}; font-size: 12px; }}
#thinking {{ color: {MUTED}; font-size: 13px; }}
#hello {{ color: {TEXT}; font-family: {_DISPLAY}; font-size: 23px; }}
#pagetitle {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
#hint {{ color: {FAINT}; font-size: 11px; }}
#section {{ color: {MUTED}; font-size: 12px; font-weight: 600; }}

QToolButton, QPushButton {{ color: {MUTED}; background: transparent; border: none; padding: 6px; }}
QToolButton:hover, QPushButton:hover {{ color: {TEXT}; }}
QToolButton:disabled {{ color: {FAINT}; }}
QToolButton::menu-indicator {{ image: none; }}
#modelchip {{ color: {MUTED}; padding: 6px 8px; font-size: 12px; }}
#modelchip[auto="true"] {{ color: {LIGHT}; }}
#suggest {{ color: {TEXT}; padding: 9px 10px; font-size: 13px; text-align: left; }}
#newchat {{ color: {TEXT}; padding: 8px 9px; font-size: 13px; text-align: left; }}
#primary, #primary:hover {{ color: {INK}; font-weight: 600; padding: 6px 13px; font-size: 12px; }}
#danger, #danger:hover {{ color: #FFFFFF; font-weight: 600; padding: 6px 13px; font-size: 12px; }}
#primary:disabled {{ color: {FAINT}; }}
#ghost {{ color: {TEXT}; padding: 6px 12px; font-size: 12px; }}
#attach {{ color: {TEXT}; padding: 4px 8px; font-size: 12px; }}
#tools {{ color: {MUTED}; font-size: 12px; text-align: left; padding: 4px 6px; }}
#toolsbox {{ background: transparent; border: none; border-left: 1px solid {_veil(0.16)}; }}
#toolsbody {{ color: {MUTED}; font-size: 12px; }}
#optiontext {{ color: {TEXT}; font-size: 13px; }}
#optionsub {{ color: {MUTED}; font-size: 12px; }}
#optionkey {{ color: {TEXT}; background: {_veil(0.10)}; border-radius: 6px; font-size: 11px; font-weight: 600; }}
#optionkey[picked="true"] {{ background: {LIGHT}; }}
#delete[armed="true"], #delete[armed="true"]:hover {{ color: #FFFFFF; font-size: 12px; font-weight: 600; padding: 4px 8px; }}
#composer {{ background: {RAISED}; border: 1px solid {_veil(0.07)}; border-radius: 16px; }}
#composer[focused="true"] {{ border-color: {_veil(0.22)}; }}
#mcpfield {{ font-family: "Cascadia Mono", "Consolas"; font-size: 11px; }}
#error {{ color: {DANGER_HOVER}; font-size: 12px; }}
#serverline {{ color: {FAINT}; font-family: "Cascadia Mono", "Consolas"; font-size: 11px; }}
#taskname {{ color: {TEXT}; font-family: {_DISPLAY}; font-size: 19px; }}

#chatview, #chatbody, #listbody {{ background: transparent; }}
#user {{ background: {RAISED}; border-radius: 14px; border-bottom-right-radius: 5px; }}
QTextBrowser {{ background: transparent; color: {TEXT}; border: none; font-size: 13px; }}
#prose {{ font-size: 13px; }}
#quote {{ background: transparent; border: none; border-left: 2px solid {LINE_STRONG}; }}
#codecard {{ background: {CODE_BG}; border: 1px solid {_veil(0.07)}; border-radius: 11px; }}
#codelang {{ color: {FAINT}; font-size: 11px; }}
#codetext {{ font-size: 12px; }}
#problem {{ background: {RAISED}; border-radius: 14px; }}
#problemtitle {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
#problembody {{ color: {MUTED}; font-size: 12px; }}
#commandbox {{ background: {CODE_BG}; border-radius: 8px; }}
#command {{ color: {CODE_TEXT}; font-size: 12px; font-family: "Cascadia Mono", "Consolas"; }}
#problemdetail {{ color: {MUTED}; font-size: 11px; font-family: "Cascadia Mono", "Consolas"; }}
#textlink {{ color: {MUTED}; padding: 6px 4px; font-size: 12px; }}
#copy {{ color: {FAINT}; padding: 4px 1px 4px 6px; font-size: 12px; }}
QPlainTextEdit {{ background: transparent; color: {TEXT}; border: none; padding: 0px; font-size: 13px; }}
#card {{ background: {RAISED}; border-radius: 12px; }}
#approval {{ background: {SURFACE}; border: 1px solid {_veil(0.09)}; border-radius: 14px; }}
#approval QLabel {{ color: {TEXT}; font-size: 13px; }}
#approval #asks, #approval #optionsub {{ color: {MUTED}; font-size: 12px; }}
#approval #asktitle {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
#approval #problembody {{ color: {MUTED}; font-size: 12px; }}
#approval #problemtitle {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
#approval #hint {{ color: {MUTED}; font-size: 11px; }}
#approval #itemdate {{ color: {MUTED}; font-size: 11px; }}
#approval #optionkey {{ font-size: 11px; }}
#desktext {{ color: {MUTED}; font-size: 12px; }}

#itemtitle {{ color: {TEXT}; font-size: 13px; }}
#itemdate {{ color: {FAINT}; font-size: 11px; }}
#itemnow {{ color: {LIGHT}; font-size: 11px; }}

#popover {{ background: {SURFACE}; border: 1px solid {_veil(0.10)}; border-top-color: {_veil(0.16)}; border-radius: 14px; }}
#poptext {{ color: {TEXT}; font-size: 13px; }}
#poptext[off="true"] {{ color: {FAINT}; }}
#popsub {{ color: {MUTED}; font-size: 11px; }}
#popvalue {{ color: {MUTED}; font-size: 12px; }}
#pophead {{ color: {TEXT}; font-size: 13px; font-weight: 600; }}
#poptitle {{ color: {FAINT}; font-size: 11px; }}
#popsep {{ background: {_LINE}; }}
#gmbadge {{ background: {ACCENT}; color: {INK}; border-radius: 11px; font-size: 12px; font-weight: 700; }}
#gmbadge[off="true"] {{ background: {HOVER}; color: {FAINT}; }}
#gmnote {{ color: {FAINT}; font-size: 11px; }}
#gmnote[current="true"] {{ color: {LIGHT}; }}
#poplist, #poplistbody {{ background: transparent; border: none; }}
#popfield {{ background: {_veil(0.06)}; color: {TEXT}; border: 1px solid {_veil(0.10)}; border-radius: 8px;
             padding: 6px 9px; font-size: 13px; }}
#popfield:hover {{ border-color: {_veil(0.20)}; }}
#popfield:focus {{ border-color: {LIGHT}; }}
#fieldbox {{ background: {_veil(0.06)}; border: 1px solid {_veil(0.10)}; border-radius: 8px; }}
#fieldbox[focused="true"] {{ border-color: {LIGHT}; }}
#keycap {{ color: {MUTED}; background: {_veil(0.08)}; border-radius: 5px; padding: 2px 6px; font-size: 11px; }}
#seg {{ color: {MUTED}; padding: 5px 9px; font-size: 12px; }}
#seg[current="true"] {{ color: {TEXT}; font-weight: 600; }}
#pill {{ color: {MUTED}; padding: 5px 10px; font-size: 12px; }}
#pill[current="true"] {{ color: {TEXT}; }}
#track {{ background: {_veil(0.05)}; border-radius: 9px; }}
#tip {{ background: #0E1216; border-radius: 7px; }}
#tiptext {{ color: {TEXT}; font-size: 12px; }}

#balloon {{ background: {BG}; color: {TEXT}; border: 1px solid {_veil(0.12)}; border-radius: 14px;
            padding: 9px 12px; font-size: 13px; }}
#camera {{ background: #000000; border-radius: 12px; }}
QProgressBar {{ background: {_veil(0.12)}; border: none; border-radius: 2px; max-height: 4px; }}
QProgressBar::chunk {{ background: {LIGHT}; border-radius: 2px; }}
QScrollBar:vertical {{ background: transparent; width: 8px; margin: 2px 1px 2px 2px; }}
QScrollBar::handle:vertical {{ background: {_veil(0.14)}; border-radius: 2px; min-height: 28px; }}
QScrollBar::handle:vertical:hover {{ background: {_veil(0.34)}; }}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}
QScrollBar:horizontal {{ background: transparent; height: 8px; margin: 3px 0 1px 0; }}
QScrollBar::handle:horizontal {{ background: transparent; border-radius: 2px; min-width: 28px; }}
#codetext[over="true"] QScrollBar::handle:horizontal {{ background: {_veil(0.18)}; }}
#codetext QScrollBar::handle:horizontal:hover {{ background: {_veil(0.34)}; }}
QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{ width: 0; }}
QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{ background: transparent; }}
QToolTip {{ background: #0E1216; color: {TEXT}; border: none; padding: 5px 8px; font-size: 12px; }}
"""

ICONS = ("menu", "plus", "minimize", "close", "sliders", "newchat", "mic", "send", "stop", "mark", "text", "trash",
         "help", "back", "hand", "cursor", "camera", "volume", "pause", "chat", "power", "spark", "check", "plug",
         "refresh", "forward", "down", "file", "copy", "name", "globe", "palette", "hidden", "key", "clock",
         "download")


def stylesheet(scale: float) -> str:
    """A folha de estilo com todos os tamanhos em px multiplicados pela escala, que passa a ser a da interface."""
    global K
    K = scale
    return re.sub(r"(\d+)px", lambda m: f"{max(1, round(int(m.group(1)) * scale))}px", _TEMPLATE)


def font(pixels: int, bold: bool = False) -> QFont:
    result = QFont()
    result.setFamilies(SANS)
    result.setPixelSize(pixels)
    result.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return result


def fit(label: QLabel, width: int) -> None:
    """Largura fixa e a altura que o texto pede nessa largura: nada se sobrepõe nem muda de lugar."""
    label.ensurePolished()
    label.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
    # heightForWidth nunca devolve menos que a altura mínima em vigor: sem zerá-la, cada chamada
    # somaria a folga à altura anterior e o texto andaria de lugar enquanto a resposta é escrita.
    label.setMinimumHeight(0)
    label.setFixedWidth(width)
    label.setFixedHeight(max(14, label.heightForWidth(width) + 2))
    # O tamanho já está decidido. Sem isto, o layout refaz a conta da altura de cada texto toda vez que
    # o painel muda de tamanho, e uma conversa longa deixa o arrasto do canto lento.
    policy = label.sizePolicy()
    policy.setHeightForWidth(False)
    label.setSizePolicy(policy)


def _stroke(p: QPainter, color: QColor, width: float = 1.7) -> None:
    p.setPen(QPen(color, width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
    p.setBrush(Qt.BrushStyle.NoBrush)


def _lines(p: QPainter, *segments) -> None:
    for x1, y1, x2, y2 in segments:
        p.drawLine(QPointF(x1, y1), QPointF(x2, y2))


def _draw(p: QPainter, name: str, c: QColor) -> None:
    _stroke(p, c)
    if name == "menu":
        _lines(p, (5, 7.5, 19, 7.5), (5, 12, 19, 12), (5, 16.5, 19, 16.5))
    elif name == "plus":
        _lines(p, (12, 5.5, 12, 18.5), (5.5, 12, 18.5, 12))
    elif name == "minimize":
        _lines(p, (6.5, 12, 17.5, 12))
    elif name == "close":
        _lines(p, (7, 7, 17, 17), (17, 7, 7, 17))
    elif name == "sliders":
        _lines(p, (4.5, 7, 19.5, 7), (4.5, 12, 19.5, 12), (4.5, 17, 19.5, 17))
        p.setBrush(c)
        for x, y in ((9, 7), (15.5, 12), (8, 17)):
            p.drawEllipse(QPointF(x, y), 2.1, 2.1)
    elif name == "newchat":
        path = QPainterPath()
        path.moveTo(11.5, 5.5)
        path.lineTo(7, 5.5)
        path.quadTo(5, 5.5, 5, 7.5)
        path.lineTo(5, 17)
        path.quadTo(5, 19, 7, 19)
        path.lineTo(16.5, 19)
        path.quadTo(18.5, 19, 18.5, 17)
        path.lineTo(18.5, 12.5)
        p.drawPath(path)
        _lines(p, (11, 13, 19, 5), (11, 13, 10.4, 15.6), (10.4, 15.6, 13, 15))
    elif name == "mic":
        p.drawRoundedRect(QRectF(9, 3.5, 6, 10.5), 3, 3)
        p.drawArc(QRectF(6, 4.5, 12, 12.5), 180 * 16, 180 * 16)
        _lines(p, (12, 17, 12, 20), (9, 20, 15, 20))
    elif name == "send":
        _stroke(p, c, 2.1)
        _lines(p, (12, 18.5, 12, 5.5), (6.5, 11, 12, 5.5), (17.5, 11, 12, 5.5))
    elif name == "stop":
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        p.drawRoundedRect(QRectF(7.5, 7.5, 9, 9), 2, 2)
    elif name == "mark":
        _lines(p, (4.5, 9, 4.5, 5), (4.5, 5, 8.5, 5), (15.5, 5, 19.5, 5), (19.5, 5, 19.5, 9),
               (19.5, 15, 19.5, 19), (19.5, 19, 15.5, 19), (8.5, 19, 4.5, 19), (4.5, 19, 4.5, 15),
               (12, 9.5, 12, 14.5), (9.5, 12, 14.5, 12))
    elif name == "text":
        _lines(p, (6, 6.5, 18, 6.5), (12, 6.5, 12, 18), (9.5, 18, 14.5, 18))
    elif name == "file":  # folha com o canto dobrado
        _lines(p, (7, 4.5, 13.5, 4.5), (13.5, 4.5, 17.5, 8.5), (17.5, 8.5, 17.5, 19.5), (17.5, 19.5, 7, 19.5),
               (7, 19.5, 7, 4.5), (13.5, 4.5, 13.5, 8.5), (13.5, 8.5, 17.5, 8.5))
    elif name == "copy":  # duas folhas sobrepostas
        p.drawRoundedRect(QRectF(9, 9, 10.5, 10.5), 2.4, 2.4)
        path = QPainterPath()
        path.moveTo(6.5, 14.8)
        path.quadTo(4.5, 14.8, 4.5, 12.8)
        path.lineTo(4.5, 6.5)
        path.quadTo(4.5, 4.5, 6.5, 4.5)
        path.lineTo(12.8, 4.5)
        path.quadTo(14.8, 4.5, 14.8, 6.5)
        p.drawPath(path)
    elif name == "name":  # crachá com o nome
        p.drawRoundedRect(QRectF(4, 7.5, 16, 12), 2.5, 2.5)
        _lines(p, (12, 4.5, 12, 7.5), (7.5, 12, 16.5, 12), (9.5, 15.7, 14.5, 15.7))
    elif name == "palette":  # paleta de pintor com três tintas
        path = QPainterPath()
        path.moveTo(12, 4.5)
        path.cubicTo(6.5, 4.5, 4, 8.5, 4.5, 12.5)
        path.cubicTo(5, 17, 9, 19.5, 12.5, 19.5)
        path.cubicTo(14.5, 19.5, 14.6, 17.6, 13.6, 16.5)
        path.cubicTo(12.6, 15.3, 13.6, 13.8, 15.2, 13.8)
        path.lineTo(17, 13.8)
        path.cubicTo(18.8, 13.8, 19.6, 12.6, 19.5, 11)
        path.cubicTo(19.2, 7.2, 16, 4.5, 12, 4.5)
        p.drawPath(path)
        p.setBrush(c)
        p.setPen(Qt.PenStyle.NoPen)
        for x, y in ((8.6, 11.5), (11, 8), (15, 8.6)):
            p.drawEllipse(QPointF(x, y), 1.4, 1.4)
    elif name == "trash":
        _lines(p, (5, 7.5, 19, 7.5), (10, 4.5, 14, 4.5), (7, 7.5, 8, 19), (8, 19, 16, 19), (16, 19, 17, 7.5),
               (10.5, 10.5, 10.5, 16), (13.5, 10.5, 13.5, 16))
    elif name == "help":
        p.drawEllipse(QPointF(12, 12), 7.5, 7.5)
        path = QPainterPath()
        path.moveTo(9.6, 10)
        path.cubicTo(9.6, 6.6, 14.6, 6.8, 14.4, 10)
        path.cubicTo(14.3, 11.8, 12, 11.8, 12, 13.6)
        p.drawPath(path)
        p.setBrush(c)
        p.drawEllipse(QPointF(12, 16.4), 0.6, 0.6)
    elif name == "back":
        _lines(p, (14.5, 6, 8.5, 12), (8.5, 12, 14.5, 18))
    elif name == "hand":
        path = QPainterPath()
        path.moveTo(7.5, 11.5)
        path.lineTo(7.5, 15)
        path.cubicTo(7.5, 20.5, 16.5, 20.5, 16.5, 15)
        path.lineTo(16.5, 11.5)
        p.drawPath(path)
        _lines(p, (7.5, 11.5, 7.5, 7.5), (10.5, 11, 10.5, 4.5), (13.5, 11, 13.5, 4.5), (16.5, 11.5, 16.5, 7))
    elif name == "cursor":
        path = QPainterPath()
        path.moveTo(6.5, 4.5)
        path.lineTo(6.5, 18)
        path.lineTo(10.2, 14.6)
        path.lineTo(12.8, 20)
        path.lineTo(15, 19)
        path.lineTo(12.5, 13.8)
        path.lineTo(17.5, 13.5)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "camera":
        p.drawRoundedRect(QRectF(4, 7.5, 16, 11.5), 2.5, 2.5)
        _lines(p, (9, 7.5, 10.3, 5), (10.3, 5, 13.7, 5), (13.7, 5, 15, 7.5))
        p.drawEllipse(QPointF(12, 13.2), 3.1, 3.1)
    elif name == "volume":
        path = QPainterPath()
        path.moveTo(4.5, 10)
        path.lineTo(8, 10)
        path.lineTo(12, 6)
        path.lineTo(12, 18)
        path.lineTo(8, 14)
        path.lineTo(4.5, 14)
        path.closeSubpath()
        p.drawPath(path)
        p.drawArc(QRectF(10.5, 8, 6, 8), -55 * 16, 110 * 16)
        p.drawArc(QRectF(10, 5, 10, 14), -50 * 16, 100 * 16)
    elif name == "pause":
        _stroke(p, c, 2.4)
        _lines(p, (9, 6.5, 9, 17.5), (15, 6.5, 15, 17.5))
    elif name == "chat":
        path = QPainterPath()
        path.moveTo(7, 5.5)
        path.lineTo(17, 5.5)
        path.quadTo(19.5, 5.5, 19.5, 8)
        path.lineTo(19.5, 13.5)
        path.quadTo(19.5, 16, 17, 16)
        path.lineTo(11, 16)
        path.lineTo(7.5, 19.5)
        path.lineTo(7.5, 16)
        path.lineTo(7, 16)
        path.quadTo(4.5, 16, 4.5, 13.5)
        path.lineTo(4.5, 8)
        path.quadTo(4.5, 5.5, 7, 5.5)
        p.drawPath(path)
    elif name == "power":
        p.drawArc(QRectF(5.5, 6.5, 13, 13), 125 * 16, 290 * 16)
        _lines(p, (12, 4, 12, 11.5))
    elif name == "spark":  # skills: estrela de quatro pontas
        path = QPainterPath()
        path.moveTo(12, 4)
        path.cubicTo(12.6, 9.2, 14.8, 11.4, 20, 12)
        path.cubicTo(14.8, 12.6, 12.6, 14.8, 12, 20)
        path.cubicTo(11.4, 14.8, 9.2, 12.6, 4, 12)
        path.cubicTo(9.2, 11.4, 11.4, 9.2, 12, 4)
        p.drawPath(path)
    elif name == "check":
        _stroke(p, c, 2.0)
        _lines(p, (6, 12.5, 10.3, 16.8), (10.3, 16.8, 18, 7.5))
    elif name == "globe":  # navegador
        p.drawEllipse(QRectF(4, 4, 16, 16))
        p.drawEllipse(QRectF(8.5, 4, 7, 16))
        _lines(p, (4.5, 12, 19.5, 12))
    elif name == "plug":  # servidores MCP
        _lines(p, (9, 4.5, 9, 9), (15, 4.5, 15, 9), (12, 16.5, 12, 20))
        path = QPainterPath()
        path.moveTo(6.5, 9)
        path.lineTo(17.5, 9)
        path.lineTo(17.5, 11)
        path.cubicTo(17.5, 18.3, 6.5, 18.3, 6.5, 11)
        path.closeSubpath()
        p.drawPath(path)
    elif name == "refresh":
        p.drawArc(QRectF(5.5, 5.5, 13, 13), 40 * 16, 280 * 16)
        _lines(p, (17.6, 4.6, 17.6, 8.6), (17.6, 8.6, 13.6, 8.6))
    elif name == "forward":  # esta linha abre outra lista
        _lines(p, (9.5, 6, 15.5, 12), (15.5, 12, 9.5, 18))
    elif name == "hidden":  # uma tela que existe, mas não aparece: o contorno é tracejado
        pen = QPen(c, 1.7, Qt.PenStyle.CustomDashLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin)
        pen.setDashPattern([1.6, 2.1])
        p.setPen(pen)
        p.drawRoundedRect(QRectF(3.8, 5, 16.4, 11.2), 2.2, 2.2)
        _stroke(p, c)
        _lines(p, (9, 19.4, 15, 19.4))
    elif name == "key":  # as contas
        p.drawEllipse(QRectF(4.2, 9.6, 8.2, 8.2))
        _lines(p, (11.2, 10.8, 19, 4.6), (16.2, 6.9, 18.6, 9.6))
    elif name == "clock":  # tarefas agendadas
        p.drawEllipse(QRectF(4, 4, 16, 16))
        _lines(p, (12, 7.6, 12, 12.4), (12, 12.4, 15.2, 14.2))
    elif name == "download":  # chega e fica: atualização, senhas trazidas de outro navegador
        _lines(p, (12, 4.5, 12, 14), (8, 10.5, 12, 14.5), (16, 10.5, 12, 14.5), (5.5, 16, 5.5, 19), (5.5, 19, 18.5, 19),
               (18.5, 19, 18.5, 16))
    elif name == "down":  # este botão abre um menu
        _stroke(p, c, 2.0)
        _lines(p, (6.5, 9.5, 12, 15), (12, 15, 17.5, 9.5))


def pixmap(name: str, color: str = MUTED, size: int = 18) -> QPixmap:
    """Ícone de traço desenhado numa grade de 24x24."""
    screen = QGuiApplication.primaryScreen()
    ratio = max(2.0, screen.devicePixelRatio() if screen else 1.0)
    result = QPixmap(int(size * ratio), int(size * ratio))
    result.fill(Qt.GlobalColor.transparent)
    painter = QPainter(result)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size * ratio / 24, size * ratio / 24)
    _draw(painter, name, QColor(color))
    painter.end()
    result.setDevicePixelRatio(ratio)
    return result


def icon(name: str, color: str = MUTED, size: int = 18) -> QIcon:
    return QIcon(pixmap(name, color, size))
