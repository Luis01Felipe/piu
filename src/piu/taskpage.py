"""Página Tarefas do painel: o que o Piu faz sozinho num horário ou quando algo acontece num programa.

Três vistas no mesmo lugar: a lista, uma tarefa (com o que ela já fez) e o formulário. Quem roda é o ``taskrunner``.
"""

from __future__ import annotations

import re
import threading
from dataclasses import replace
from datetime import datetime, timedelta

from PySide6.QtCore import QFileInfo, Qt, QTimer, Signal
from PySide6.QtWidgets import QFileIconProvider, QFrame, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QVBoxLayout, QWidget

from . import places, shortcuts, tasks, ui, uia
from .mcppage import _drop
from .richtext import ReplyText
from .widgets import Button, ClickFrame, FieldBox, Scroll, Switch, plain

ICONS = {"manual": "hand", "message": "chat", "change": "hidden"}  # as outras têm hora: relógio
SHORT = {"manual": "Quando eu mandar", "message": "Chegar mensagem", "change": "Algo mudar"}
# Começos para quem ainda não tem nenhuma: um de cada jeito de disparar.
IDEAS = (
    tasks.Task("Resumo da manhã", "Leia os e-mails que chegaram desde ontem na aba do Gmail e me diga o que precisa de resposta "
               "minha, com quem mandou e o prazo.", when="weekdays", at="08:30"),
    tasks.Task("Rascunho de resposta", "Leia a conversa em que chegou a mensagem nova e escreva uma resposta curta, no meu jeito "
               "de falar. Deixe pronta para eu aprovar.", when="message", app="WhatsApp"),
    tasks.Task("Acompanhar uma página", "Diga o que mudou na página e se preciso fazer alguma coisa.", when="change"),
)
# Como a tarefa enxerga o lugar que acompanha, agora.
WATCHING = {
    ("message", "page"): "Está à mostra: o Piu lê a conversa na própria página.",
    ("message", "hidden"): "Está atrás de outra aba ou minimizado. Assim, o Piu só percebe pelo aviso do Windows ou pelo número "
                           "no título. Para ele ler a conversa, deixe a aba à mostra numa janela, mesmo que outra a cubra.",
    ("message", "closed"): "Não está aberto agora. Sem ele aberto, só um aviso do Windows aciona a tarefa.",
    ("change", "page"): "Está à mostra: o Piu compara o texto a cada olhada.",
    ("change", "hidden"): "Está atrás de outra aba ou minimizado. O Piu volta a comparar quando estiver à mostra.",
    ("change", "closed"): "Não está aberto agora. O Piu começa a comparar quando você abrir.",
}
FEW = 6  # lugares à vista antes de "Mostrar mais"
GREETING = {"ok": "Deu certo", "error": "Não terminou", "stopped": "Parada", "running": "Rodando agora"}


def headline(text: str) -> tuple[str, str]:
    """A primeira linha com algo escrito, sem as marcas de formatação, e o resto do texto."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        said = re.sub(r"[*`]|^[#>\s-]+", "", line).strip()
        if said:
            return said, "\n".join(lines[i + 1:]).strip()
    return "", ""


class TaskPage(QWidget):
    """``owner`` é o Companion: dá a escala, os botões no estilo do painel, os avisos e quem roda as tarefas."""

    looked = Signal(object)  # os lugares abertos agora

    INDENT = 10  # o texto solto se alinha com o de dentro das linhas e dos campos

    def __init__(self, owner, flow_cls, elide_cls) -> None:
        super().__init__()
        self.owner, self.runner = owner, owner.tasks
        self._flow, self._elide = flow_cls, elide_cls
        self._heading: tuple[str, object] = ("Tarefas", None)
        self.view, self.task_id = "list", ""
        self.draft: tasks.Task | None = None  # o que está no formulário
        self._opened: set[float] = set()  # execuções com o texto aberto
        S = owner.S
        box = QVBoxLayout(self)
        box.setContentsMargins(0, 0, 0, 0)
        self.scroll = Scroll(gap=6)
        self.column = self.scroll.column
        self._pad = S(self.INDENT)
        box.addWidget(self.scroll, 1)
        self.looked.connect(self._show_looked)
        self.eyes = self.runner.watcher.eyes or places.Eyes()
        self.places: list[places.Place] | None = None  # o que está aberto; None = ainda procurando
        self._looking, self._more, self._typing = False, False, False
        self._again = QTimer(self)  # com a lista na tela, uma aba aberta agora aparece sozinha
        self._again.setInterval(3000)
        self._again.timeout.connect(self.look)

    # ---------------------------------------------------------------- peças
    def _clear(self, title: str, back) -> None:
        """Esvazia a página para outra vista. O título e o Voltar dela vão para o cabeçalho do painel."""
        while self.column.count():
            _drop(self.column.takeAt(0))
        self._heading = title, back
        self._head()

    def _head(self) -> None:
        if self.owner.pages.currentWidget() is self:
            self.owner.set_heading(*self._heading)

    def keep(self) -> dict:
        """O que está aberto e o que está sendo escrito, para a página refeita noutro tamanho."""
        state = {"view": self.view, "task": self.task_id, "opened": set(self._opened)}
        if self.view == "form" and self.draft is not None:
            state |= {"draft": self._read(), "new": self._new}
        return state

    def restore(self, state: dict) -> None:
        self.view, self.task_id, self._opened = state["view"], state["task"], state["opened"]
        if "draft" in state:
            self._form(state["draft"], state["new"])

    def set_width(self) -> None:
        """O painel mudou de largura: o resultado aberto acompanha."""
        for reply in self.findChildren(ReplyText):
            reply.set_width(self._room())

    def _room(self) -> int:
        return self.owner.view.content_width - 2 * self._pad

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self.view == "form" and self.draft is not None and self.draft.event:
            self._again.start()
            self.look()

    def _text(self, text: str, name: str = "note", into=None) -> QLabel:
        label = plain(text, name)  # nome, pedido e resultado podem ter sinais de HTML
        label.setWordWrap(True)
        if into is None:
            label.setContentsMargins(self._pad, 0, self._pad, 0)
        (into or self.column).addWidget(label)
        return label

    def _section(self, text: str) -> None:
        label = self._text(text, "section")
        label.setContentsMargins(self._pad, self.owner.S(10), 0, 0)

    def _option(self, text: str, sub: str, on: bool, slot) -> QWidget:
        """Uma linha com chave, para o que se liga e desliga."""
        S = self.owner.S
        row = ClickFrame()
        row.setObjectName("optrow")
        row.setAccessibleName(text)
        line = QHBoxLayout(row)
        line.setContentsMargins(self._pad, S(7), self._pad, S(7))
        line.setSpacing(S(12))
        texts = QVBoxLayout()
        texts.setSpacing(S(1))
        self._text(text, "itemtitle", texts)
        if sub:
            self._text(sub, "note", texts)
        line.addLayout(texts, 1)
        switch = Switch(on, self.owner.k)
        line.addWidget(switch, 0, Qt.AlignmentFlag.AlignVCenter)
        row.clicked.connect(lambda: slot(not switch.on))
        row.switch = switch
        self.column.addWidget(row)
        return row

    def _choices(self, options: list[tuple[str, object]], current, slot) -> dict[object, Button]:
        holder = QWidget()
        flow = self._flow(holder, self.owner.S(5))
        flow.setContentsMargins(0, 0, 0, 0)
        buttons = {}
        for caption, value in options:
            button = self.owner._text_button(caption, "pill", lambda value=value: slot(value))
            button.setProperty("current", "true" if value == current else "false")
            flow.addWidget(button)
            buttons[value] = button
        policy = holder.sizePolicy()
        policy.setHeightForWidth(True)
        holder.setSizePolicy(policy)
        self.column.addWidget(holder)
        return buttons

    def _field(self, value: str, hint: str, width: int = 0, limit: int = 0) -> QLineEdit:
        field = QLineEdit(value)
        field.setObjectName("popfield")
        field.setPlaceholderText(hint)
        if width:
            field.setFixedWidth(self.owner.S(width))
        if limit:
            field.setMaxLength(limit)
        return field

    # ------------------------------------------------------------------ vistas
    def refresh(self) -> None:
        """Desenha de novo a vista aberta. O formulário fica como está: alguém pode estar escrevendo nele."""
        if self.view == "form" and self.column.count():
            self._head()
            return
        at = self.scroll.verticalScrollBar().value()
        if self.view == "task" and self.runner.store.get(self.task_id) is not None:
            self.open_task(self.task_id)
        else:
            self.show_list()
        QTimer.singleShot(0, lambda: self.scroll.verticalScrollBar().setValue(at))

    def show_list(self) -> None:
        self.view, self.task_id = "list", ""
        found = self.runner.store.all()
        S = self.owner.S
        self._clear("Tarefas", None)
        self._text("O Piu faz sozinho o que você deixar aqui, num horário ou quando algo acontece num programa.")
        self.column.addSpacing(S(2))
        line = QHBoxLayout()
        line.setContentsMargins(self._pad, 0, 0, 0)
        line.addWidget(self.owner._text_button("Nova tarefa", "primary", self.new_task))
        line.addStretch(1)
        self.column.addLayout(line)
        self.column.addSpacing(S(6))
        for task in found:
            self.column.addWidget(self._row(task))
        if any(task.on and task.when != "manual" for task in found):
            self.column.addSpacing(S(6))
            self._awake()
        if not found:
            self._section("Para começar")
            for idea in IDEAS:
                self.column.addWidget(self._idea(idea))
        self.column.addStretch(1)

    def _awake(self) -> None:
        """As tarefas só rodam com o mascote aberto e o computador acordado: o que resolve isso fica à mão."""
        frame = QFrame()
        frame.setObjectName("card")
        outer, self.column = self.column, QVBoxLayout(frame)
        S = self.owner.S
        self.column.setContentsMargins(0, S(10), 0, S(4))
        self.column.setSpacing(S(4))
        self._text("As tarefas só rodam com o Piu aberto e o computador acordado.")
        self._option("Manter o computador acordado", "", self.owner.settings.tasks_awake, self.owner.set_awake)
        startup = shortcuts.exists("startup")
        if not startup:
            self._option("Abrir o Piu com o Windows", "", startup, lambda on: (self.owner._set_autostart(on), self.refresh()))
        self.column = outer
        self.column.addWidget(frame)

    def _picture(self, task: tasks.Task) -> QLabel:
        S = self.owner.S
        color = ui.LIGHT if task.running else ui.DANGER if task.runs and task.runs[0]["state"] == "error" else (
            ui.MUTED if task.on else ui.FAINT)
        picture = QLabel()
        picture.setPixmap(ui.pixmap(ICONS.get(task.when, "clock"), color, S(16)))
        picture.setFixedSize(S(16), S(16))
        return picture

    def _row(self, task: tasks.Task) -> QWidget:
        S, now = self.owner.S, datetime.now()
        item = ClickFrame()
        item.setObjectName("chatitem")
        item.setProperty("task", task.id)
        item.setAccessibleName(task.name)
        row = QHBoxLayout(item)
        row.setContentsMargins(S(10), S(8), S(8), S(8))
        row.setSpacing(S(10))
        row.addWidget(self._picture(task), 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(S(1))
        title = self._elide(task.name)
        title.setObjectName("itemtitle")
        texts.addWidget(title)
        when = self._elide(tasks.spoken_when(task))
        when.setObjectName("note")
        texts.addWidget(when)
        if task.running:
            said = "Rodando agora"
        elif task.on and task.next:
            said = f"Próxima: {tasks.moment(task.next, now)}"
        elif task.runs:
            said = f"Última: {tasks.moment(task.runs[0]['at'], now)}"
        else:
            said = "Ainda não rodou" if task.on else "Desligada"
        last = self._elide(said)
        last.setObjectName("itemnow" if task.running else "itemdate")
        texts.addWidget(last)
        row.addLayout(texts, 1)
        toggle = ClickFrame()
        toggle.setObjectName("toggle")
        toggle.setAccessibleName(f"{'Desligar' if task.on else 'Ligar'} {task.name}")
        inner = QVBoxLayout(toggle)
        inner.setContentsMargins(S(6), S(8), S(4), S(8))
        inner.addWidget(Switch(task.on, self.owner.k))
        toggle.clicked.connect(lambda: self.switch(task.id, not task.on))
        self.owner.tips.attach(toggle, "Desligar" if task.on else "Ligar")
        row.addWidget(toggle, 0, Qt.AlignmentFlag.AlignVCenter)
        item.clicked.connect(lambda: self.open_task(task.id))
        return item

    def _idea(self, idea: tasks.Task) -> QWidget:
        S = self.owner.S
        item = ClickFrame()
        item.setObjectName("chatitem")
        item.setAccessibleName(idea.name)
        row = QHBoxLayout(item)
        row.setContentsMargins(S(10), S(8), S(8), S(8))
        row.setSpacing(S(10))
        row.addWidget(self._picture(idea), 0, Qt.AlignmentFlag.AlignTop)
        texts = QVBoxLayout()
        texts.setSpacing(S(1))
        self._text(idea.name, "itemtitle", texts)
        self._text(tasks.spoken_when(idea) if idea.app or not idea.event else "Quando algo mudar numa janela", "note", texts)
        row.addLayout(texts, 1)
        item.clicked.connect(lambda: self.new_task(replace(idea)))
        return item

    # ------------------------------------------------------------- uma tarefa
    def open_task(self, task_id: str) -> None:
        task = self.runner.store.get(task_id)
        if task is None:
            self.show_list()
            return
        if self.task_id != task_id:
            self._opened = {task.runs[0]["at"]} if task.runs else set()  # a última já vem aberta
        self.view, self.task_id = "task", task_id
        S, now = self.owner.S, datetime.now()
        self._clear("Tarefa", self.show_list)
        self._text(task.name, "taskname")
        when = tasks.spoken_when(task) + "."
        if task.on and task.next:
            when += f" Próxima: {tasks.moment(task.next, now)}."
        self._text(when)

        self.column.addSpacing(S(4))
        actions = QHBoxLayout()
        actions.setContentsMargins(self._pad, 0, S(6), 0)
        actions.setSpacing(S(6))
        text_button = self.owner._text_button
        if task.running:
            actions.addWidget(text_button("Parar", "primary", self.runner.stop))
        else:
            actions.addWidget(text_button("Rodar agora", "primary", lambda: self.owner._tell(self.runner.run_now(task.id))))
        actions.addWidget(text_button("Editar", "ghost", lambda: self.edit(task.id)))
        actions.addStretch(1)
        self.btn_delete = self.owner._icon_button("trash", "Apagar esta tarefa", None, 16, ui.FAINT)
        self.btn_delete.clicked.connect(lambda _checked=False: self.owner._confirm(
            self.btn_delete, f"Apagar “{uia.shorten(task.name, 28)}”?",
            "O pedido e os resultados guardados se perdem.", "Manter", "Apagar", lambda: self.delete(task.id), above=False))
        actions.addWidget(self.btn_delete)
        self.column.addLayout(actions)
        self.column.addSpacing(S(4))

        if task.running:
            self._live()
        if task.when != "manual":
            self._option("Ligada", "", task.on, lambda on: self.switch(task.id, on))
        self._option("Concluir sem me perguntar",
                     "Ela envia, publica e grava o que o pedido diz, sem esperar você." if task.act else
                     "Hoje ela deixa pronto e pede o seu sim antes de enviar, publicar ou gravar.",
                     task.act, lambda on: self.set_act(task.id, on))
        state = self.runner.watcher.states.get(task.id)
        if task.on and state:
            self._text(WATCHING[task.when, state])
        elif task.on and task.event and not any(task.place):
            self._text(f"Esta tarefa procura “{task.app}” no título das janelas e das abas, e o título muda com a conversa aberta. "
                       "Em Editar, escolha a aba ou o programa na lista.")
        if task.when == "message" and self.runner.watcher.problem:
            self._text(f"Não consigo ler os avisos do Windows: {self.runner.watcher.problem} Por enquanto, vejo só o número "
                       "que aparece no título da janela ou da aba.")
        self._section("Pedido")
        self._text(task.prompt)
        past = [run for run in task.runs if run["state"] != "running"]
        if past:
            self._section("Últimas vezes")
            for run in past:
                self.column.addWidget(self._run(task, run))
        self.column.addStretch(1)

    def _live(self) -> None:
        """O que a execução de agora já fez: as últimas ações, a mais nova embaixo."""
        for step in self.runner.steps[-4:] or ["Começando…"]:
            line = self._elide(step.splitlines()[0])
            line.setObjectName("itemdate")
            line.setContentsMargins(self._pad, 0, self._pad, 0)
            self.column.addWidget(line)

    def _run(self, task: tasks.Task, run: dict) -> QWidget:
        """Uma execução. A linha de cima abre e fecha; o texto fica fora dela, para se poder selecionar."""
        S, opened = self.owner.S, run["at"] in self._opened
        item = QWidget()
        box = QVBoxLayout(item)
        box.setContentsMargins(0, 0, 0, S(6) if opened else 0)
        box.setSpacing(S(4))
        head = ClickFrame()
        head.setObjectName("chatitem")
        line = QHBoxLayout(head)
        line.setContentsMargins(self._pad, S(7), self._pad, S(7))
        line.setSpacing(S(10))
        texts = QVBoxLayout()
        texts.setSpacing(S(1))
        said, rest = headline(run["text"])
        said = said or GREETING.get(run["state"], "")
        head.setAccessibleName(said)
        if opened:
            self._text(said, "itemtitle", texts)
        else:
            title = self._elide(said)
            title.setObjectName("itemtitle")
            texts.addWidget(title)
        when = tasks.moment(run["at"], datetime.now())
        date = plain(when if run["state"] == "ok" else f"{GREETING.get(run['state'], '')}, {when}", "itemdate")
        if run["state"] == "error":
            date.setObjectName("error")
        why = str(run.get("why") or "").strip()
        texts.addWidget(date)
        line.addLayout(texts, 1)
        arrow = QLabel()
        arrow.setPixmap(ui.pixmap("down" if opened else "forward", ui.FAINT, S(13)))
        line.addWidget(arrow, 0, Qt.AlignmentFlag.AlignTop if opened else Qt.AlignmentFlag.AlignVCenter)
        head.clicked.connect(lambda: self._toggle_run(run["at"]))
        box.addWidget(head)
        if opened:
            if why:
                date.setText(f"{date.text()}. {why}.")
                date.setWordWrap(True)
            if rest:
                reply = ReplyText(rest, self._room(), S(12))
                reply.whole = run["text"]
                reply.menu_asked.connect(lambda spot, reply=reply: self.owner._reply_menu(reply, spot))
                inside = QHBoxLayout()
                inside.setContentsMargins(self._pad, 0, 0, 0)
                inside.addWidget(reply)
                inside.addStretch(1)
                box.addLayout(inside)
            if run.get("session"):
                line = QHBoxLayout()
                line.setContentsMargins(self._pad, S(4), 0, 0)
                line.addWidget(self.owner._text_button("Continuar no chat", "ghost", lambda: self.owner.continue_run(task, run)))
                line.addStretch(1)
                box.addLayout(line)
        return item

    def show_result(self, task: tasks.Task) -> None:
        """Uma execução acabou: o texto dela já fica aberto para quem está na página, ou chegar a ela pelo aviso."""
        self._opened.add(task.runs[0]["at"])
        if self.isVisible():
            self.refresh()

    def _toggle_run(self, at: float) -> None:
        self._opened ^= {at}
        self.refresh()

    # ----------------------------------------------------------- formulário
    def new_task(self, seed: tasks.Task | None = None) -> None:
        self._form(seed or tasks.Task("", "", when="weekdays"), new=True)

    def edit(self, task_id: str) -> None:
        task = self.runner.store.get(task_id)
        if task is not None:
            self._form(task, new=False)

    def _form(self, task: tasks.Task, new: bool) -> None:
        self.view, self.draft, self._new = "form", task, new
        self.places, self._more, self._typing = None, False, False
        back = self.show_list if new else lambda: self.open_task(task.id)
        S = self.owner.S
        self._clear("Nova tarefa" if new else "Editar tarefa", back)
        self.f_name = self._field(task.name, "Nome, como “Resumo da manhã”", limit=60)
        self.column.addWidget(self.f_name)
        self.f_prompt = QPlainTextEdit(task.prompt)
        self.f_prompt.setPlaceholderText("O que o Piu deve fazer, onde, e o que contar no fim. Escreva como se fosse para alguém "
                                         "que não viu as suas conversas.")
        self.f_prompt.setFixedHeight(S(104))
        self.f_prompt.document().setDocumentMargin(0)
        self.column.addWidget(FieldBox(self.f_prompt))
        self._section("Quando")
        self.b_when = self._choices([(SHORT.get(key, text), key) for key, text in tasks.WHENS.items()], task.when, self.set_when)
        self.f_when = QWidget()
        self.when_box = QVBoxLayout(self.f_when)
        self.when_box.setContentsMargins(0, 0, 0, 0)
        self.when_box.setSpacing(S(6))
        self.column.addWidget(self.f_when)
        self._fill_when()
        self.o_act = self._option("Concluir sem me perguntar",
                                  "Desligado, ele deixa pronto e pede o seu sim antes de enviar, publicar ou gravar.", task.act,
                                  lambda on: (setattr(self, "draft", replace(self.draft, act=on)), self.o_act.switch.set_on(on)))
        self.f_error = self._text("", "error")
        self.f_error.hide()
        self.f_prompt.textChanged.connect(self.f_error.hide)
        self.column.addSpacing(S(6))
        line = QHBoxLayout()
        line.setSpacing(S(6))
        line.addWidget(self.owner._text_button("Criar tarefa" if new else "Salvar", "primary", self.save))
        line.addWidget(self.owner._text_button("Cancelar", "ghost", back))
        line.addStretch(1)
        self.column.addLayout(line)
        self.column.addStretch(1)
        self.scroll.verticalScrollBar().setValue(0)
        (self.f_prompt if task.name else self.f_name).setFocus()

    def _read(self) -> tasks.Task:
        """O formulário como está agora."""
        found = {"name": self.f_name.text(), "prompt": self.f_prompt.toPlainText()}
        for key, field in self.f_extra.items():
            found[key] = field.text()
        return replace(self.draft, **found)

    def set_when(self, when: str) -> None:
        self.draft = replace(self._read(), when=when)
        self.f_error.hide()
        for value, button in self.b_when.items():
            self._mark(button, value == when)
        self._fill_when()

    def _mark(self, button: Button, on: bool) -> None:
        button.setProperty("current", "true" if on else "false")
        button.style().unpolish(button)
        button.style().polish(button)
        button.update()

    def _fill_when(self) -> None:
        """Só os campos que a escolha de "Quando" pede."""
        while self.when_box.count():
            _drop(self.when_box.takeAt(0))
        self.f_extra: dict[str, QLineEdit] = {}
        task, S = self.draft, self.owner.S
        outer, self.column = self.column, self.when_box
        try:
            if task.when == "weekly":
                self.b_day = self._choices([(day.capitalize()[:3], i) for i, day in enumerate(tasks.DAYS)], task.day, self.set_day)
            line = QHBoxLayout()
            line.setSpacing(S(8))
            if task.when == "once":
                date = tasks._date(task.date) if task.date else datetime.now() + timedelta(days=1)
                self.f_extra["date"] = self._field(f"{date:%d/%m/%Y}", "DD/MM/AAAA", 96)
            if task.when in ("once", "daily", "weekdays", "weekly", "hourly"):
                self.f_extra["at"] = self._field(task.at, "HH:MM", 64)
            if self.f_extra:
                line.setContentsMargins(0 if "date" in self.f_extra else self._pad, S(2), 0, 0)
                for key, field in self.f_extra.items():
                    if key == "at":
                        line.addWidget(QLabel("às" if task.when != "hourly" else "aos minutos de", objectName="note"))
                    line.addWidget(field)
                line.addStretch(1)
                self.when_box.addLayout(line)
            if task.event:
                self.f_where = QWidget()
                self.where_box = QVBoxLayout(self.f_where)
                self.where_box.setContentsMargins(0, 0, 0, 0)
                self.where_box.setSpacing(S(4))
                self.when_box.addWidget(self.f_where)
                self._fill_where()
                self._section("De quem" if task.when == "message" else "O que precisa aparecer")
                self.f_extra["word"] = self._field(
                    task.word, "Nome como aparece na conversa. Vazio: qualquer pessoa" if task.when == "message" else
                    "Uma palavra, como Aprovado. Vazio: qualquer mudança", limit=60)
                self.when_box.addWidget(self.f_extra["word"])
        finally:
            self.column = outer
        self.f_when.setVisible(self.when_box.count() > 0)
        if task.event:
            self._again.start()
            self.look()
        else:
            self._again.stop()

    def set_day(self, day: int) -> None:
        self.draft = replace(self._read(), day=day)
        for value, button in self.b_day.items():
            self._mark(button, value == day)

    # ------------------------------------------------- o que acompanhar
    def look(self) -> None:
        """Vê, fora da thread da tela, o que está aberto agora."""
        if self.view != "form" or not self.draft.event or not self.isVisible():
            self._again.stop()
            return
        if self._looking:
            return
        self._looking, pages = True, self.draft.when == "change"

        def job() -> None:
            try:
                found = self.eyes.now(pages)
            except Exception:  # noqa: BLE001 - uma janela fechou no meio: a próxima olhada resolve
                found = None
            self.looked.emit(found)

        threading.Thread(target=job, name="tarefa-procura", daemon=True).start()

    def _show_looked(self, found: list | None) -> None:
        self._looking = False
        if found is None or self.view != "form" or not self.draft.event:
            return
        if self.draft.when == "message":  # quem espera uma mensagem procura primeiro onde se conversa
            order = {name: i for i, name in enumerate(places.CHATS)}
            found = sorted(found, key=lambda place: order.get(place.name, len(order)))
        fresh = [(place.key, place.title, place.shown) for place in found]
        same = self.places is not None and fresh == [(place.key, place.title, place.shown) for place in self.places]
        self.places = found
        task = self.draft
        if task.tab and not task.site:  # a aba escolhida veio à frente: agora se sabe o endereço dela
            hit = next((p for p in found if p.site and tasks.fold(p.title) == tasks.fold(task.tab)), None)
            if hit:
                self.choose(hit)
                return
        elif task.app and not any(task.place) and self._new:  # uma ideia pronta só diz o nome
            hit = next((p for p in found if tasks.fold(p.name) == tasks.fold(task.app)), None)
            if hit:
                self.choose(hit)
                return
        if not same and not self._typing:
            self._fill_where()

    def choose(self, place: places.Place | None) -> None:
        """Escolhe o que acompanhar. None volta para a lista."""
        self._typing = self._more = False
        self.draft = replace(self._read(), app=place.name if place else "", site=place.site if place else "",
                             exe=place.exe if place else "", tab=place.tab if place else "")
        self.f_error.hide()
        self._fill_where()

    def _fill_where(self) -> None:
        """A lista do que está aberto, ou o que já foi escolhido."""
        while self.where_box.count():
            _drop(self.where_box.takeAt(0))
        self.f_name_of = None
        self.where_rows: dict[tuple, QWidget] = {}
        task, S = self.draft, self.owner.S
        outer, self.column = self.column, self.where_box
        try:
            self._section("Onde" if task.when == "message" else "Qual janela ou aba")
            if any(task.place) or (task.app and not self._typing):
                self._chosen(task)
            elif self._typing:
                self.f_name_of = self._field(task.app, "Nome do programa ou endereço do site", limit=200)
                self.f_name_of.returnPressed.connect(self._type)
                self.where_box.addWidget(self.f_name_of)
                line = QHBoxLayout()
                line.setSpacing(S(6))
                line.addWidget(self.owner._text_button("Usar", "ghost", self._type))
                line.addWidget(self.owner._text_button("Ver a lista", "ghost", lambda: self.choose(None)))
                line.addStretch(1)
                self.where_box.addLayout(line)
                self.f_name_of.setFocus()
            elif self.places is None:
                self._text("Procurando o que está aberto…")
            else:
                shown = self.places if self._more else self.places[:FEW]
                for place in shown:
                    self.where_rows[place.key] = row = self._place(place)
                    row.clicked.connect(lambda place=place: self.choose(place))
                    self.where_box.addWidget(row)
                if not shown:
                    self._text("Nada aberto além do Piu. Abra o programa ou a aba, e ela aparece aqui.")
                line = QHBoxLayout()
                line.setSpacing(S(6))
                rest = len(self.places) - len(shown)
                if rest:
                    line.addWidget(self.owner._text_button(f"Mostrar mais {rest}", "ghost", self._show_more))
                line.addWidget(self.owner._text_button("Não está na lista", "ghost", self._type_it))
                line.addStretch(1)
                self.where_box.addLayout(line)
        finally:
            self.column = outer

    def _show_more(self) -> None:
        self._more = True
        self._fill_where()

    def _type_it(self) -> None:
        self._typing = True
        self._fill_where()

    def _type(self) -> None:
        """O nome ou o endereço escrito à mão, para o que está fechado agora."""
        name = " ".join(self.f_name_of.text().split())
        if not name:
            return
        site = places.site_of(name)
        if site:
            site = site if self.draft.when == "change" else places.host_of(site)
            self.choose(places.Place(places.name_of(site), site=site, shown=False))
            return
        hit = next((p for p in self.places or [] if tasks.fold(p.name) == tasks.fold(name)), None)
        self.choose(hit or places.Place(name))

    def _place(self, place: places.Place) -> QWidget:
        S = self.owner.S
        row = ClickFrame()
        row.setObjectName("chatitem")
        row.setAccessibleName(place.name)
        line = QHBoxLayout(row)
        line.setContentsMargins(S(10), S(7), S(10), S(7))
        line.setSpacing(S(10))
        picture = QLabel()
        icon = QFileIconProvider().icon(QFileInfo(place.path)) if place.path else ui.icon("globe", ui.MUTED, S(18))
        picture.setPixmap(icon.pixmap(S(18), S(18)))
        picture.setFixedSize(S(18), S(18))
        line.addWidget(picture)
        texts = QVBoxLayout()
        texts.setSpacing(0)
        name = self._elide(place.name)
        name.setObjectName("itemtitle")
        texts.addWidget(name)
        if place.title and tasks.fold(place.title) != tasks.fold(place.name):
            title = self._elide(place.title)
            title.setObjectName("note")
            texts.addWidget(title)
        line.addLayout(texts, 1)
        return row

    def _chosen(self, task: tasks.Task) -> None:
        open_now = next((p for p in self.places or [] if p.key == task.place), None)
        place = open_now or places.Place(task.app, task.site, task.site, task.exe, task.tab)
        row = self._place(place)
        row.setProperty("current", "true")
        change = self.owner._text_button("Trocar", "ghost", lambda: self.choose(None))
        row.layout().addWidget(change)
        self.where_box.addWidget(row)
        if not any(task.place):
            said = (f"O Piu vai procurar “{task.app}” no título das janelas. Com o programa ou a aba aberta, escolha na lista: é mais "
                    "certeiro, porque o título muda.")
        elif task.tab:
            said = ("O navegador só mostra o endereço da aba que está à frente. Abra esta aba uma vez, e o Piu guarda o endereço "
                    "dela. Até lá, ele a procura pelo título.")
        elif self.places is None:
            said = "Vendo se está aberto…"
        else:
            said = WATCHING[task.when, "closed" if open_now is None else "page" if open_now.shown else "hidden"]
        self._text(said)

    def save(self) -> bool:
        try:
            task = self.runner.store.save(self._read())
        except tasks.TaskError as exc:
            self.f_error.setText(str(exc))
            self.f_error.show()
            QTimer.singleShot(0, lambda: self.scroll.ensureWidgetVisible(self.f_error))
            return False
        self.view = "list"
        self.runner.reload()
        self.open_task(task.id)
        said = f"Próxima vez: {tasks.moment(task.next, datetime.now())}." if task.next else tasks.spoken_when(task) + "."
        self.owner._tell(("Tarefa criada. " if self._new else "Tarefa salva. ") + said)
        return True

    # ---------------------------------------------------------------- ações
    def switch(self, task_id: str, on: bool) -> str:
        """Liga ou desliga. Devolve o que dizer (também usado pelo menu de gestos)."""
        try:
            task = self.runner.store.switch(task_id, on)
        except tasks.TaskError as exc:
            self.owner._tell(str(exc))
            return str(exc)
        self.runner.reload()
        self.refresh()
        if task is None:
            return ""
        return f"{task.name}: {'ligada' if on else 'desligada'}." + (
            f" Próxima vez: {tasks.moment(task.next, datetime.now())}." if task.next else "")

    def set_act(self, task_id: str, on: bool) -> None:
        self.runner.store.update(task_id, lambda task: replace(task, act=on))
        self.runner.reload()
        self.refresh()

    def delete(self, task_id: str) -> None:
        if self.runner.current is not None and self.runner.current.id == task_id:
            self.runner.stop()
        self.runner.store.delete(task_id)
        self.runner.reload()
        self.show_list()
        self.owner._tell("Tarefa apagada.")
