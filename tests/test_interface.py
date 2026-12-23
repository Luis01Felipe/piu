"""Teste do acabamento da interface: textos que não escondem nada, seleção e cópia, menus e cartões que cabem na tela.

Nada mexe no mouse nem chama uma IA: o chat é o de mentira de ``test_mascot`` e os cliques vão direto para as peças.

    .venv\\Scripts\\python.exe tests\\test_interface.py
"""

from __future__ import annotations

import os
import sys
import time
import types
from pathlib import Path

import test_mascot as base  # prepara a pasta temporária e o config.json do teste antes de importar o piu
from PySide6.QtCore import QEvent, QMimeData, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QEnterEvent, QGuiApplication, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QApplication, QLabel, QScrollArea

import hidden_desktop
from piu import companion as cm
from piu import mcpservers, richtext, shortcuts, ui, widgets
from piu.annotate import AnnotationOverlay
from piu.config import Settings, load_settings
from piu.providers.base import describe
from piu.richtext import CopyButton, ReplyText
from smoke_mcp import check, results

LONG = ("Get-ChildItem C:\\Dados\\exportados -Filter *.csv | ForEach-Object { Import-Csv $_.FullName } | "
        "Export-Csv C:\\Dados\\tudo.csv -NoTypeInformation -Encoding UTF8; Remove-Item C:\\Dados\\antigos -Recurse -Force")
ANSWER = """## O que ocupa espaço

Os três maiores estão em **Downloads**.

1. Apague o `instalador.iso`.
2. Passe a gravação para o HD.

```powershell
Get-ChildItem ~\\Downloads | Sort-Object Length -Descending | Select-Object -First 10 Name, Length, LastWriteTime
```

Quer que eu apague o instalador?"""


def contrast(a: str, b: str) -> float:
    def light(name: str) -> float:
        parts = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
                 for c in (QColor(name).redF(), QColor(name).greenF(), QColor(name).blueF())]
        return 0.2126 * parts[0] + 0.7152 * parts[1] + 0.0722 * parts[2]

    high, low = sorted((light(a), light(b)), reverse=True)
    return (high + 0.05) / (low + 0.05)


def main() -> None:
    hidden_desktop.protect()
    app = QApplication(sys.argv[:1])
    tmp = base.TMP

    def pump(seconds: float = 0.1) -> None:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            app.processEvents()
            time.sleep(0.005)

    def hover(widget, on: bool = True) -> None:
        at = QPointF(widget.rect().center())
        spot = QPointF(widget.mapToGlobal(at.toPoint()))
        QApplication.sendEvent(widget, QEnterEvent(at, at, spot) if on else QEvent(QEvent.Type.Leave))

    def mouse(widget, kind, at: QPoint, buttons=Qt.MouseButton.LeftButton, button=Qt.MouseButton.LeftButton) -> None:
        QApplication.sendEvent(widget, QMouseEvent(kind, QPointF(at), QPointF(widget.mapToGlobal(at)), button, buttons,
                                                   Qt.KeyboardModifier.NoModifier))

    def drag(start, a: QPoint, goal, b: QPoint) -> None:
        """Arrasta de um texto a outro. Durante o arraste o Qt entrega tudo ao texto em que o botão desceu."""
        mouse(start, QEvent.Type.MouseButtonPress, a)
        for part in (0.3, 0.7, 1.0):
            way = start.mapToGlobal(a) + (goal.mapToGlobal(b) - start.mapToGlobal(a)) * part
            mouse(start, QEvent.Type.MouseMove, start.mapFromGlobal(way), button=Qt.MouseButton.NoButton)
        mouse(start, QEvent.Type.MouseButtonRelease, start.mapFromGlobal(goal.mapToGlobal(b)), Qt.MouseButton.NoButton)

    def popup():
        return next((w for w in app.topLevelWidgets() if isinstance(w, cm.Popover) and w.isVisible()), None)

    def drawn(widget) -> QRect:
        return QRect(widget.mapToGlobal(QPoint(0, 0)), widget.size())

    shortcuts.folder = lambda place: Path(tmp) / "atalhos" / place  # nunca as pastas do Windows
    shortcuts.pinned_folder = lambda: Path(tmp) / "fixados"
    far = "C:\\Programas\\" + "pasta-comprida-sem-espacos-" * 5 + "\\servidor.exe"
    servers = [mcpservers.Server("notas", {"type": "stdio", "command": far, "args": [], "env": {}}, "LM Studio"),
               mcpservers.Server("tags", {"type": "stdio", "command": "npx", "args": ["agenda", "<b></b><!--", "--apagar", "-->"],
                                          "env": {}}, "mascote")]
    clip = hidden_desktop.Clipboard().use_in(cm, richtext)
    mcpservers.discover = lambda _settings: list(servers)

    chat = base.FakeChat()
    window = cm.Companion(Settings(log_dir=tmp, tts_volume=0), chat=chat)
    window._icon_timer.stop()
    window.start_dictation = lambda: None
    window.place_initial()
    window.show()
    window._set_panel(True)
    pump(0.4)

    def say(question: str, answer: str) -> ReplyText:
        window.input.setPlainText(question)
        window._send()
        chat.finish(answer)
        pump(0.2)
        window.balloon.hide()
        return window.view.findChildren(ReplyText)[-1]

    print("\n== início")
    view = window.view
    check("a página inicial abre no começo e cabe no painel, sem rolar",
          view.verticalScrollBar().value() == 0 and view.verticalScrollBar().maximum() == 0, str(view.verticalScrollBar().maximum()))
    window._on_grip(0, 400)
    window._on_grip_done()
    pump(0.2)
    check("num painel mais alto, ela continua cabendo", view.verticalScrollBar().maximum() == 0)

    print("\n== seleção e cópia")
    check("o texto selecionado continua claro sobre a cor da seleção", contrast(ui.TEXT, ui.LIGHT_DIM) >= 4.5,
          f"{contrast(ui.TEXT, ui.LIGHT_DIM):.2f}")
    check("a cor do texto selecionado está na folha de estilo", "selection-color: " + ui.TEXT in ui.stylesheet(1.0))
    check("os textos apagados se leem em cima do painel, dos cartões e dos campos",
          min(contrast(color, on) for color in (ui.TEXT, ui.MUTED, ui.FAINT) for on in (ui.BG, ui.SURFACE, ui.RAISED)) >= 4.5)
    first = say("O que ocupa espaço?", ANSWER)
    bubble = view.findChildren(cm.Bubble)[-1]
    check("o balão mostra a frase inteira", bubble.document().size().height() <= bubble.height() + 1
          and "O que ocupa espaço?" in bubble.toPlainText(), f"{bubble.document().size()} {bubble.size()}")
    sheets = first.sheets()
    drag(sheets[0].viewport(), QPoint(2, 4), sheets[1].viewport(), QPoint(60, 6))
    check("arrastar do texto até o código seleciona os dois",
          sheets[0].textCursor().hasSelection() and sheets[1].textCursor().hasSelection()
          and first.selected().startswith("O que ocupa espaço") and "Get" in first.selected(), repr(first.selected()[:80]))
    lit = first.selected()
    pump(0.3)
    check("a seleção fica parada depois de soltar o botão", first.selected() == lit, repr(first.selected()[:80]))
    clip.setText("")
    QTest.keyClick(sheets[0], Qt.Key.Key_C, Qt.KeyboardModifier.ControlModifier)
    copied = clip.text()
    check("Ctrl+C leva tudo o que está aceso, na ordem", copied.startswith("O que ocupa espaço") and "Get" in copied
          and copied.index("Passe a gravação") < copied.index("Get"), repr(copied[-60:]))
    second = say("E agora?", "Pronto, apaguei.")
    drag(second.sheets()[0].viewport(), QPoint(2, 6), second.sheets()[0].viewport(), QPoint(60, 6))
    check("só uma resposta por vez fica acesa", not first.selected() and bool(second.selected()), repr(second.selected()))
    drag(bubble.viewport(), QPoint(2, 6), bubble.viewport(), QPoint(50, 6))
    check("selecionar no balão apaga a seleção da resposta", not second.selected() and bubble.textCursor().hasSelection())
    second.select_all()
    mouse(view.viewport(), QEvent.Type.MouseButtonPress, QPoint(3, view.viewport().height() - 3))
    check("um clique fora do texto apaga a seleção", not second.selected())
    first.copy_all()
    data = clip.mimeData()
    check("Copiar leva o texto e a formatação", data.text() == ANSWER and "<ol" in data.html())
    copies = first.findChildren(CopyButton)
    check("o realce do Copiar aparece inteiro, sem corte na borda",
          len(copies) == 2 and all(b.parentWidget().rect().contains(b.geometry()) for b in copies),
          str([(b.geometry(), b.parentWidget().rect()) for b in copies]))
    code = next(b for b in copies if b.parentWidget() is not first)
    right, bottom = code.geometry().right(), next(b for b in copies if b is not code)
    left = bottom.x()
    code.click()
    bottom.click()
    check("“Copiado” cresce para dentro: o botão do código não sai do cartão, e o outro não anda",
          code.text() == bottom.text() == "Copiado" and code.geometry().right() == right and bottom.x() == left)
    seen = []
    window.view.menu_asked.disconnect()
    window.view.menu_asked.connect(lambda reply, point: seen.append(reply))
    mouse(sheets[0].viewport(), QEvent.Type.MouseButtonPress, QPoint(10, 10), Qt.MouseButton.RightButton, Qt.MouseButton.RightButton)
    check("o clique direito na resposta oferece copiar", seen == [first])
    menu = window._reply_menu(first, window.mapToGlobal(QPoint(200, 300)))
    pump()
    menu = popup()
    check("sem seleção, o menu copia a resposta inteira",
          menu.labels() == ["Copiar a seleção", "Copiar a resposta", "Selecionar tudo"] and menu.rows[0].property("off") == "true",
          str(menu.labels()))
    QTest.keyClick(menu, Qt.Key.Key_Down)
    QTest.keyClick(menu, Qt.Key.Key_Down)
    check("as setas andam pelo menu e pulam o que está desligado", menu.rows[2].hasFocus(),
          str([row.hasFocus() for row in menu.rows]))
    QTest.keyClick(menu.rows[2], Qt.Key.Key_Return)
    pump()
    check("Enter escolhe", "Quer que eu apague" in first.selected() and "O que ocupa" in first.selected(), repr(first.selected()))
    ReplyText.forget()

    print("\n== leitura")
    say("Mais", ANSWER)
    window.input.setPlainText("Continue")
    window._send()
    pump()
    bar = view.verticalScrollBar()
    bar.setValue(0)
    chat.tool_used.emit("Ver a tela")
    chat.assistant_delta.emit("Uma resposta que chega enquanto se lê o começo. " * 8)
    pump(0.3)
    check("quem subiu para ler fica onde está quando chega algo novo", bar.value() == 0 and bar.maximum() > 0, str(bar.value()))
    check("e um botão leva de volta ao fim", view.jump.isVisible())
    view.jump.click()
    pump(0.5)
    check("o botão desce até o fim e some", bar.value() == bar.maximum() and not view.jump.isVisible(), f"{bar.value()} {bar.maximum()}")
    chat.finish("Fim.")
    bar.setValue(0)
    window.input.setPlainText("Outra")
    window._send()
    pump(0.2)
    check("a própria mensagem leva a conversa ao fim", bar.value() == bar.maximum())
    chat.finish("Certo.")
    pump()

    print("\n== textos que não escondem nada")
    summary, whole = describe("PowerShell", {"command": LONG}), describe("PowerShell", {"command": LONG}, full=True)
    check("a linha de ações resume o comando, e o pedido leva ele inteiro", "Remove-Item" not in summary and LONG in whole)
    chat.permission_requested.emit(1, "PowerShell", whole)
    pump(0.2)
    check("quem aprova vê o fim do comando", LONG in window.approval_said().replace("\n", "")
          and "Executar no PowerShell" in window.approval_title.text(), window.approval_said()[-60:])
    sheet = window.approval_text.sheet
    check("e o cartão dá espaço para todas as linhas dele", sheet.document().size().height() <= sheet.height() + 1,
          f"{sheet.document().size()} {sheet.size()}")
    window._decide(False)
    chat.permission_requested.emit(2, "PowerShell", describe("PowerShell", {"command": "echo oi\n" * 60 + "Remove-Item C:\\tudo"}, full=True))
    pump(0.2)
    area = window.approval_area.verticalScrollBar()
    check("um comando enorme rola dentro do cartão, com os botões sempre à vista",
          area.maximum() > 0 and "Remove-Item C:\\tudo" in window.approval_said()
          and window.panel.rect().contains(QRect(window.btn_always.mapTo(window.panel, QPoint(0, 0)), window.btn_always.size())))
    window._decide(False)
    pump()
    tagged = '{"agenda": {"command": "npx", "args": ["agenda", "<b></b><!--", "--apagar-tudo", "-->"]}}'
    window.show_mcps()
    pump()
    page = window.mcp_page
    page.field.setPlainText(tagged)
    page.check()
    pump()
    shown = " ".join(b.toPlainText() for b in page.review.findChildren(richtext.PlainSheet))
    check("a conferência do MCP mostra os sinais de HTML como são", "<b></b><!-- --apagar-tudo -->" in shown, shown)
    formats = {label.textFormat() for label in page.findChildren(QLabel) if "<" in label.text()}
    check("e a lista de servidores também", formats == {Qt.TextFormat.PlainText}, str(formats))
    body = page.widget() if isinstance(page, QScrollArea) else page.findChild(QScrollArea).widget()
    room = body.parentWidget().width()
    switches = page.findChildren(widgets.Switch)
    check("um caminho comprido não alarga a página: as chaves continuam à vista",
          body.width() <= room and len(switches) == 2
          and all(s.mapTo(body, QPoint(s.width(), 0)).x() <= room for s in switches), f"{body.width()} {room}")
    line = next(w for w in page.findChildren(widgets.HoverRow) if w.property("server") == "notas")
    window.tips.show_for(line)
    pump()
    tip = window.tips.text
    check("o caminho inteiro está na dica, que quebra a linha em vez de sair da tela",
          far in tip.text().replace("\u200b", "") and tip.width() <= 360 and tip.height() > tip.fontMetrics().height() * 2,
          f"{tip.size()} {tip.text()[:60]}")
    window.tips.hide()
    page.field.setPlainText('{"meu": ')
    window._show_page(cm.PAGE_CHAT)
    window._say("Use <br> para quebrar a linha")
    check("o balão mostra <br> como texto", window.balloon.textFormat() == Qt.TextFormat.PlainText and "<br>" in window.balloon.text())
    window.balloon.hide()
    button = widgets.Button("Pesquisa & testes", "ghost")
    check("o & aparece no botão, e quem lê o texto recebe o original",
          QAbstractButton.text(button) == "Pesquisa && testes" and button.text() == "Pesquisa & testes")
    window.input.setPlainText("Rode")
    window._send()
    chat.tool_used.emit("Executar no PowerShell: cd app && npm test")
    pump()
    check("e na linha de ações", "cd app && npm test" in window._tools.head.text()
          and "&&&&" in QAbstractButton.text(window._tools.head), QAbstractButton.text(window._tools.head))
    chat.finish("Rodei.")
    address = "https://exemplo.com/" + "caminho-comprido/" * 8
    say(address, "Abri.")
    bubble = view.findChildren(cm.Bubble)[-1]
    check("um endereço comprido quebra dentro do balão", bubble.width() <= view.content_width * 0.84
          and bubble.document().size().height() <= bubble.height() + 1 and bubble.document().idealWidth() <= bubble.width() + 1,
          f"{bubble.size()} {bubble.document().idealWidth()}")

    print("\n== pergunta da IA")
    wordy = "Por cliente e depois por mês de entrega, com uma pasta para cada um dos projetos que ainda estão abertos"
    ask = {"question": "Como separar os arquivos?", "header": "", "multiSelect": False,
           "options": [{"label": "Por data", "description": "Uma pasta para cada mês"}, {"label": wordy, "description": "Pelo nome"}]}
    chat.busy = True
    chat.question_requested.emit(5, [ask])
    pump(0.2)

    def rows() -> list:
        return [window.question_options.itemAt(i).widget() for i in range(window.question_options.count())]

    wide = next(label for label in rows()[1].findChildren(QLabel) if label.text() == wordy)
    need = wide.fontMetrics().boundingRect(QRect(0, 0, wide.width(), 9999), int(Qt.TextFlag.TextWordWrap), wordy).height()
    check("uma opção comprida quebra a linha e aparece inteira", wide.height() >= need > wide.fontMetrics().height() * 1.5,
          f"{wide.size()} precisa de {need}")
    check("as opções não ficam umas por cima das outras nem dos botões",
          rows()[0].geometry().bottom() < rows()[1].geometry().top()
          and window.question_area.geometry().bottom() < window.question_buttons.geometry().top())
    window.set_scale(1.15)
    pump(0.3)
    check("mudar o tamanho da interface mantém a pergunta na tela",
          window.question.isVisible() and [row.text for row in rows()] == ["Por data", wordy], str(len(rows())))
    window.set_scale(1.0)
    pump(0.3)
    QTest.mouseClick(rows()[0], Qt.MouseButton.LeftButton)
    check("e ela ainda responde", chat.answered[-1] == (5, {"Como separar os arquivos?": "Por data"}), str(chat.answered))
    chat.busy = False
    pump()

    print("\n== menus")
    for scale in (1.0, 1.3, 1.5):
        window.set_scale(scale)
        pump(0.25)
        window._show_settings_menu()
        pump(0.15)
        menu = popup()
        screen = window.btn_menu.screen().availableGeometry()
        menu.area.verticalScrollBar().setValue(99999)
        pump()
        last = menu.rows[-1]
        check(f"{scale}: os Ajustes cabem na tela, e o último item é alcançável",
              screen.contains(drawn(menu.frame)) and drawn(menu.area.viewport()).contains(drawn(last)),
              f"{drawn(menu.frame)} {screen}")
        menu.close()
        pump()
    window.set_scale(1.0)
    pump(0.25)
    second_screen = QRect(-1920, -1080, 1920, 1080)
    asked: list[QPoint] = []

    def screen_at(point: QPoint):
        asked.append(point)
        return types.SimpleNamespace(availableGeometry=lambda: second_screen) if point == middle else None

    middle = window.btn_menu.mapToGlobal(window.btn_menu.rect().center())
    real_gui = cm.QGuiApplication
    cm.QGuiApplication = types.SimpleNamespace(screenAt=screen_at, primaryScreen=real_gui.primaryScreen)
    try:
        menu = window._settings_menu()
        menu.open_at(window.btn_menu, align_right=True)
        placed = QRect(menu.pos() + QPoint(menu.S(menu.SHADE), menu.S(menu.SHADE)), menu.frame.size())
    finally:
        cm.QGuiApplication = real_gui
    check("o menu abre no monitor do botão, e não no principal", asked[0] == middle and second_screen.contains(placed), str(placed))
    menu.close()
    window._show_settings_menu("voice")
    pump()
    menu = popup()
    menu.back.clicked.emit()
    pump(0.2)
    check("o topo de um grupo de Ajustes volta para a lista", "Voz e microfone" in popup().labels(), str(popup().labels()))
    popup().close()
    pump()
    decided = []
    window._confirm(window.btn_menu, "Apagar?", "Não dá para desfazer.", "Manter", "Apagar", lambda: decided.append(1), above=False)
    pump()
    menu = popup()
    check("uma pergunta de sim ou não tem dois botões, e o de apagar é o vermelho",
          menu.labels() == ["Manter", "Apagar"] and menu.choices[1].objectName() == "danger"
          and menu.choices[0].objectName() != "danger")
    menu.trigger("Manter")
    pump()
    check("Manter não faz nada", not decided and popup() is None)

    print("\n== mouse e teclado")
    window.btn_new.click()
    say("Primeira", "Um.")
    window.btn_new.click()
    say("Segunda", "Dois.")
    window.btn_list.click()
    pump(0.2)
    line = next(w for w in window.pages.currentWidget().findChildren(widgets.HoverRow) if w.isVisible())
    check("a lixeira só aparece com o mouse na linha", not line.delete_button.isVisible())
    wide = line.width()
    hover(line)
    pump()
    check("e a linha não muda de tamanho quando ela aparece", line.delete_button.isVisible() and line.width() == wide)
    hover(line, False)
    check("os botões não tiram o cursor do campo quando clicados",
          all(b.focusPolicy() == Qt.FocusPolicy.TabFocus for b in window.panel.findChildren(widgets.Button) if b.isVisible()),
          str([b.text() for b in window.panel.findChildren(widgets.Button) if b.isVisible()
               and b.focusPolicy() != Qt.FocusPolicy.TabFocus]))
    window._show_page(cm.PAGE_CHAT)
    pump()

    print("\n== colar e usar a seleção")
    table = QMimeData()
    table.setText("Item\tValor\nCafé\t12")
    picture = QImage(40, 20, QImage.Format.Format_RGB32)
    picture.fill(QColor("#336699"))
    table.setImageData(picture)
    window.input.clear()
    window.input.insertFromMimeData(table)
    check("colar células do Excel cola o texto, e não uma imagem", "Café\t12" in window.input.toPlainText() and not window._attachments)
    window.input.clear()
    shot = QMimeData()
    shot.setImageData(picture)
    window.input.insertFromMimeData(shot)
    pump()
    check("um print colado continua virando anexo", len(window._attachments) == 1 and not window.input.toPlainText())
    window._attachments.clear()
    clip.setMimeData(shot)
    real = (cm.system.clipboard_get, cm.system.clipboard_set, cm.win32_input.press_combo, cm._modifiers_down, window._clipboard_files)
    cm.system.clipboard_get, cm.system.clipboard_set = clip.text, clip.setText
    cm.win32_input.press_combo = lambda _combo: clip.setText("o que estava selecionado")  # o Ctrl+C no outro programa
    cm._modifiers_down, window._clipboard_files = lambda: False, lambda: []
    try:
        window.use_selection()
        pump(0.6)
    finally:
        (cm.system.clipboard_get, cm.system.clipboard_set, cm.win32_input.press_combo, cm._modifiers_down,
         window._clipboard_files) = real
    check("Usar a seleção anexa o texto e devolve o print que estava copiado",
          len(window._attachments) == 1 and clip.image().size() == picture.size(), str(clip.mimeData().formats()))
    window._attachments.clear()

    print("\n== marcação")
    overlay = AnnotationOverlay(app.primaryScreen())
    sent: list = []
    overlay.finished.connect(sent.append)
    overlay.show()
    overlay.add_mark(QRect(100, 200, 200, 120))
    overlay._edit(0)
    overlay.editor.setText("isto")
    QTest.keyClick(overlay.editor, Qt.Key.Key_Return)
    pump()
    check("Enter no comentário só confirma o comentário",
          not sent and overlay.isVisible() and overlay.marks[0]["comment"] == "isto" and not overlay.editor.isVisible(), str(sent))
    QTest.keyClick(overlay, Qt.Key.Key_Return)
    pump()
    check("o Enter seguinte envia", len(sent) == 1 and sent[0])

    print("\n== telas invisíveis")
    from piu.viewer import DeskViewer

    window.watch_desks()
    pump()
    viewer = next(w for w in app.topLevelWidgets() if isinstance(w, DeskViewer))
    back: list[str] = []
    viewer.give_back = lambda why="": back.append(why)
    viewer._turn, viewer._grip = 2, object()
    viewer._lost.emit(1)
    check("o aviso atrasado de uma tela não tira a outra da mão do usuário", back == [])
    viewer._lost.emit(2)
    check("o aviso da tela de agora vale", len(back) == 1)
    viewer._grip = None
    viewer.close()
    pump()

    print("\n== tarefas")
    from piu import tasks as task_module

    now = time.time()
    text = "**Pronto.** Achei 3 notas:\n\n" + "Uma linha comprida do resultado, que precisa quebrar no painel. " * 4
    task = task_module.Task(name="Notas", prompt="Junte as notas")
    window.tasks.store.save(task)
    run = {"at": now, "state": "ok", "why": "", "text": text, "provider": "claude", "session": "s-1"}
    window.continue_run(task, run)
    pump(0.2)
    reply = window.view.findChildren(ReplyText)
    check("Continuar no chat mostra o resultado como resposta, com o Copiar",
          len(reply) == 1 and "**" not in reply[0].sheets()[0].toPlainText() and reply[0].findChildren(CopyButton) != [],
          str(len(reply)))
    listed = next(c for c in window.store.list() if c["title"] == "Tarefa: Notas")
    check("e a lista de conversas conta as duas mensagens", listed["count"] == 2, str(listed["count"]))
    old = {**window.store.new(), "id": "antiga", "title": "Antiga",
           "messages": [{"role": "user", "text": "oi"}, {"role": "assistant", "text": "**Oi!**"}]}
    window.store.save(old)
    check("as conversas da versão anterior também contam certo", next(c for c in window.store.list() if c["id"] == "antiga")["count"] == 2)
    window._open_chat("antiga")
    pump(0.2)
    check("e abrem com a resposta formatada", [r.sheets()[0].toPlainText() for r in window.view.findChildren(ReplyText)] == ["Oi!"])
    window.show_mcps()
    window.mcp_page.field.setPlainText('{"meu": ')
    window.show_tasks()
    window.task_page.new_task()
    window.task_page.f_name.setText("Resumo da semana")
    window.task_page.f_prompt.setPlainText("Junte o que mudou")
    window.set_scale(1.15)
    pump(0.3)
    form = window.task_page
    check("mudar o tamanho mantém o formulário da tarefa",
          form.view == "form" and form.f_name.text() == "Resumo da semana" and form.f_prompt.toPlainText() == "Junte o que mudou")
    check("e o JSON colado nos MCPs", window.mcp_page.field.toPlainText() == '{"meu": ')
    window.set_scale(1.0)
    pump(0.3)
    saved = window.tasks.store.all()[0]
    saved.runs = [run]
    window.tasks.store.change(lambda _found: [saved])
    window.task_page.open_task(saved.id)
    pump(0.2)
    result = window.task_page.findChildren(ReplyText)[0]
    before = result.width()
    window._on_grip(120, 0)
    window._on_grip_done()
    pump(0.3)
    result = window.task_page.findChildren(ReplyText)[0]
    room = result.parentWidget().width()
    check("estreitar o painel ajusta o resultado aberto", result.width() < before and result.width() <= room, f"{before} {result.width()} {room}")

    print("\n== lugar na tela")
    window._show_page(cm.PAGE_CHAT)
    window._set_panel(False)
    pump(0.2)
    area = QGuiApplication.primaryScreen().availableGeometry()
    spot = QPoint(area.left() + window.width() + 10, area.top() + window.height() + 10)
    window._anchor, window._home = QPoint(spot), None
    window._sync_geometry()
    window._set_panel(True)
    pump(0.3)
    check("com o mascote no alto, o painel abre inteiro dentro da tela", area.contains(drawn(window.panel)),
          f"{drawn(window.panel)} {area}")
    window._save_position()
    check("o lugar gravado é o do mascote, e não o do painel", load_settings().mascot_position == [spot.x(), spot.y()],
          str(load_settings().mascot_position))
    window._set_panel(False)
    pump(0.3)
    check("ao minimizar, o mascote volta para onde estava", window._anchor == spot, f"{window._anchor} {spot}")

    window.quit()
    failed = [r for r in results if not r[1]]
    print(f"\n{len(results) - len(failed)}/{len(results)} verificações passaram")
    sys.stdout.flush()
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    main()
