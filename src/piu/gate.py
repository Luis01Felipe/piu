"""Quem aprova e quem espera as ferramentas do Piu quando a IA do chat é o Hermes.

O Claude Code e o Codex perguntam ao mascote antes de usar uma ferramenta. O Hermes não pergunta: ele chama direto os
servidores que vêm com a conversa. Então o próprio servidor do Piu pergunta, pelo canal local do mascote, e só faz
depois do sim. Sem mascote para perguntar, a resposta é não.

O Hermes também desiste de uma ferramenta em 30 segundos. O que demora mais (uma sequência longa, um pedido esperando o
usuário) continua aqui, e a IA busca o resultado com ``wait_result``.

As perguntas com opções passam pelo mesmo canal (``ask``): o Hermes não entrega a ferramenta de perguntas dele a quem
conversa de fora do terminal, e o cartão do mascote responde com clique, voz ou dedos.

Liga com ``PIU_GATE=1`` no ambiente do servidor, que o ``providers/hermes.py`` põe.
"""

from __future__ import annotations

import asyncio
import os
import sys
import threading
from typing import Any, Awaitable, Callable

from . import ipc
from .providers.base import PREFIX, TASK_CHAT, describe, free

ON = os.environ.get("PIU_GATE") == "1"
WAIT = 24.0  # segundos de espera em cada chamada, com folga até o limite do Hermes
KEEP = 20  # quantos resultados não buscados ficam guardados
DENIED = "O usuário não aprovou esta ação. Não tente de novo nem por outro caminho: pergunte o que ele prefere."
UNANSWERED = "O usuário não respondeu à pergunta. Não insista: siga com a opção mais segura ou pergunte em texto."
ALONE = "O mascote do Piu não está aberto, e é nele que o usuário aprova. Não fiz nada."


class Refused(Exception):
    """A ação não foi feita. A mensagem vai para a IA."""


class Gate:
    def __init__(self, log_dir: Callable[[], str], task: bool | None = None,
                 call: Callable[..., Any] = ipc.call) -> None:
        self._log_dir = log_dir
        self._task = os.environ.get("PIU_CHAT") == TASK_CHAT if task is None else task
        self._call = call
        self._jobs: dict[str, asyncio.Task] = {}
        self._count = 0

    def allowed(self, name: str, args: dict) -> bool:
        """Pergunta ao mascote. Ele decide como nas outras IAs: modo automático, "Sempre" ou o cartão na tela."""
        tool = PREFIX + name
        try:
            return bool(self._call(self._log_dir(), "chat", "approve", self._task, tool, describe(tool, args, full=True), args))
        except ipc.CompanionError as exc:
            raise Refused(ALONE) from exc

    def ask(self, question: str, options: list[str], several: bool = False) -> str:
        """Mostra a pergunta no cartão do mascote e devolve a resposta do usuário."""
        choices = list(dict.fromkeys(option.strip() for option in options if option.strip()))
        if not question.strip() or len(choices) < 2:
            raise Refused("Mande a pergunta e pelo menos duas opções diferentes. Para uma resposta livre, pergunte em texto.")
        asked = [{"question": question.strip(), "options": [{"label": choice} for choice in choices], "multiSelect": several}]
        try:
            answers = self._call(self._log_dir(), "chat", "ask", self._task, asked)
        except ipc.CompanionError as exc:
            raise Refused(ALONE) from exc
        return next(iter(answers.values()), "") if answers else UNANSWERED

    def listed(self) -> None:
        """Avisa o mascote de que o Hermes recebeu a lista de ferramentas."""
        def tell() -> None:
            try:
                self._call(self._log_dir(), "chat", "tools_ready", self._task)
            except Exception as exc:  # só um aviso: sem mascote, não há a quem avisar
                print(f"[piu] aviso ao mascote: {exc}", file=sys.stderr)

        threading.Thread(target=tell, name="piu-aviso", daemon=True).start()

    async def run(self, name: str, args: dict, work: Callable[[], Awaitable[Any]]) -> Any:
        async def job() -> Any:
            if not free(PREFIX + name, args) and not await asyncio.to_thread(self.allowed, name, args):
                raise Refused(DENIED)
            return await work()

        self._count += 1
        number = str(self._count)
        self._jobs[number] = asyncio.ensure_future(job())
        for old in [key for key, task in self._jobs.items() if task.done()][:-KEEP]:
            self._jobs.pop(old).exception()  # ninguém veio buscar
        return await self._wait(number)

    async def result(self, number: str) -> Any:
        """A continuação de ``run``, para a ferramenta ``wait_result``."""
        number = str(number).strip()
        if number not in self._jobs:
            raise Refused("Não há ação em andamento com este número. O resultado já foi entregue, ou o servidor reiniciou.")
        return await self._wait(number)

    async def _wait(self, number: str) -> Any:
        task = self._jobs[number]
        try:
            done, _ = await asyncio.wait({task}, timeout=WAIT)
        except asyncio.CancelledError:  # o usuário parou a resposta: o que ainda não começou não começa
            task.cancel()
            self._jobs.pop(number, None)
            raise
        if not done:
            return (f"Ainda em andamento: a ação está sendo feita ou espera o usuário aprovar. Não a repita. Chame "
                    f"wait_result(number=\"{number}\") para receber o resultado.")
        self._jobs.pop(number, None)
        return task.result()
