"""Hermes Agent, pelo ``hermes acp`` (Agent Client Protocol: JSON-RPC por stdio).

O chat do Piu vira mais uma porta de entrada do Hermes do usuário: a mesma memória, as mesmas skills, os mesmos MCPs,
subagentes e agendamentos, no agente que ele escolher. Nada é gravado na configuração do Hermes. As ferramentas do Piu
vão junto com cada conversa, e quem as aprova é o mascote (``gate.py``): o Hermes só pergunta antes de comandos
perigosos e de editar arquivos.

Protocolo: https://agentclientprotocol.com e https://hermesagent.com/docs/user-guide/features/acp
"""

from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import subprocess
import sys

from .. import hermes, ipc
from ..config import Settings
from .base import (
    LOGIN_NEEDED, NO_MEMORY, PREFIX, SERVER_NAME, Backend, Catalog, Host, ModelInfo, ProviderStatus, SkillInfo,
    describe, free, gesture_server, system_prompt,
)

REQUEST_TIMEOUT = 60.0
OPEN_TIMEOUT = 180.0  # a primeira conversa do dia abre o serviço do Hermes, que leva perto de meio minuto
TOOLS_TIMEOUT = 2.0  # o aviso de que o Hermes leu as ferramentas do Piu chega antes de a conversa abrir, ou logo depois
WHOLE = 60  # um primeiro pedaço maior que isso não está sendo escrito aos poucos: pode ser o aviso de uma falha
HOLD = 0.5  # segundos que ele espera para saber
QUIET = 4.0  # segundos sem novidade que encerram uma resposta que o Hermes começou sozinho

NOTES = """

Você é o Hermes Agent, respondendo pelo Piu:
- A sua memória, as suas skills, os seus servidores MCP e os seus subagentes continuam valendo aqui.
- As ferramentas do Piu citadas neste texto (`run_steps`, `screenshot`, `guide`, `file_search`…) aparecem para você \
com o nome `mcp__editor_piu_<código>__<ferramenta>`. Use o nome completo. Se ela não estiver carregada, `tool_describe` \
com esse nome mostra os parâmetros, e `tool_call` a chama. Se existir também um grupo `mcp__piu__…`, use só o `editor_piu`: é o desta conversa.
- Uma ação do Piu que demora devolve um número. Chame `wait_result` com ele até ela terminar. Não repita a ação.
- Quando o usuário precisa escolher entre opções, use `ask_user`: ele responde com um clique, os dedos ou a voz.
- Aqui, `WebFetch` é `web_extract`, `WebSearch` é `web_search` e a ferramenta de leitura é `read_file`.
- Para lembrar algo do computador ou do jeito de trabalhar do usuário, use `memory_save`: vale para qualquer IA do Piu.
- Para algo que se repete ou que espera um acontecimento, use `task_save`: o Piu roda sozinho e o usuário acompanha. \
Use os seus agendamentos só se ele pedir pelo Hermes.
- No modo "perguntar antes", o `terminal` só pede aprovação sozinho para comandos perigosos. Antes de um comando que \
muda, envia ou instala algo, diga em uma frase o que ele faz e espere o sim.
- O usuário não vê esta pasta de trabalho. Grave o que for para ele na pasta que ele indicar ou em Documentos."""

# Comandos do Hermes que fazem sentido no painel. Os que o Piu já tem num menu, ou que só valem no meio de uma
# resposta, ficam fora da lista, mas continuam funcionando se forem escritos.
COMMANDS = {
    "compress": ("compact", "Resume a conversa até aqui para liberar contexto"),
    "context": ("context", "Mostra quanto do contexto já foi usado"),
    "usage": ("usage", "Mostra os tokens gastos nesta conversa"),
    "status": ("status", "Mostra o estado do Hermes e desta conversa"),
    "tools": ("tools", "Lista as ferramentas que o Hermes tem agora"),
    "retry": ("retry", "Refaz a última resposta"),
    "undo": ("undo", "Tira a última troca de mensagens da memória do Hermes"),
    "title": ("title", "Dá um título à conversa no Hermes"),
    "version": ("version", "Mostra a versão do Hermes"),
}
UNLISTED = {"help", "model", "reset", "steer", "queue"}

# O que cada ferramenta do Hermes faz, para a lista de ações. Vazio = não aparece.
TOOLS = {
    "terminal": "Executar no terminal", "process_manage": "Acompanhar um comando em segundo plano",
    "execute_code": "Rodar um código", "read_file": "Ler", "write_file": "Gravar o arquivo", "patch": "Editar",
    "search_files": "Procurar nos arquivos", "web_search": "Pesquisar na web", "web_extract": "Ler a página",
    "browser_exec": "Usar o navegador do Hermes", "browser_vault": "Preencher um login guardado no Hermes",
    "browser_navigate": "Navegador: abrir", "browser_snapshot": "Navegador: ler a página",
    "browser_click": "Navegador: clicar", "browser_type": "Navegador: digitar", "browser_press": "Navegador: teclar",
    "browser_scroll": "Navegador: rolar", "browser_back": "Navegador: voltar",
    "browser_vision": "Navegador: ver a página", "browser_get_images": "Navegador: ver as imagens",
    "browser_console": "Navegador: ler o console", "vision_analyze": "Olhar a imagem",
    "image_generate": "Criar uma imagem", "video_generate": "Criar um vídeo", "text_to_speech": "Gerar um áudio", "memory": "Memória do Hermes",
    "session_search": "Procurar nas conversas do Hermes", "skill_view": "Usar a skill",
    "skills_list": "Ver as skills do Hermes", "skill_manage": "Mudar uma skill do Hermes",
    "delegate_task": "Delegar a um subagente", "cronjob_manage": "Agendamentos do Hermes",
    "manage_connections": "Contas e MCPs ligados ao Hermes",
    "send_message": "Enviar uma mensagem pelo Hermes", "todo_list": "", "clarify": "", "tool_describe": "",
    "tool_call": "", "tool_search": "Procurar ferramentas", "_thinking": "",
}
_BARE = {"tool_search", "browser_snapshot", "browser_vision", "skills_list"}  # o resumo delas não diz nada ao usuário
_PIU_TOOL = re.compile(rf"mcp__(?:editor_{SERVER_NAME}_[0-9a-f]+|{SERVER_NAME})__(\w+)")
_MCP_ASKS = re.compile(r"MCP tool '([^']+)' on (?:UNTRUSTED )?server '([^']+)'")
_DISCARD = re.compile(r"/discard ([\w-]+)")
_SETUP = re.compile(r"not connected to any ai provider|rejected your api key|hermes (?:setup|model|auth)\b|"
                    r"no (?:api key|credentials|provider)", re.I)
_TRAILER = re.compile(r"\s*Your request was not processed\..*\Z", re.S)
_TOOLS_NOTICE = re.compile(r"\bMCP\b.*\btools?\b|\btools?\b.*\b(?:changed|added|removed)\b", re.I | re.S)


class HermesError(RuntimeError):
    pass


class HermesBackend(Backend):
    id = "hermes"
    label = "Hermes"
    who = "o Hermes"

    def __init__(self, settings: Settings, host: Host) -> None:
        super().__init__(settings, host)
        self.agent = hermes.chosen(settings)
        self._proc: asyncio.subprocess.Process | None = None
        self._reader: asyncio.Task | None = None
        self._errors: asyncio.Task | None = None
        self._next_id = 0
        self._waiting: dict[int, asyncio.Future] = {}
        self._gate = asyncio.Lock()  # abrir a conversa: o aquecimento e a primeira mensagem podem chegar juntos
        self._session: str | None = None
        self._loading = False  # retomando: o Hermes reenvia a conversa inteira, que o painel já mostra
        self._ready = True  # há um provedor de modelos configurado no Hermes
        self._halt = False  # o usuário parou antes de a mensagem sair
        self._refused = ""  # o modelo que ele não aceitou, para não insistir a cada mensagem
        self._offered: list[dict] = []  # os modelos que ele oferece
        self._default_model = ""
        self._current_model = ""
        self._levels: list[str] = []
        self._current_level = ""
        self._mode = ""
        self._commands: list[dict] = []
        self._catalog = Catalog()
        self._tools_seen = asyncio.Event()  # o Hermes já leu a lista de ferramentas do Piu
        self.check_tools = (ipc.read_info(settings.log_dir) or {}).get("pid") == os.getpid()  # só o mascote ouve o aviso
        self._turning = False
        self._alone: asyncio.TimerHandle | None = None  # o fim de uma resposta que ele começou sozinho
        self._message = ""
        self._text = ""  # o bloco de texto que está chegando
        self._held = ""
        self._release: asyncio.TimerHandle | None = None
        self._plan = ""

    @classmethod
    def status(cls, settings: Settings) -> ProviderStatus:
        if hermes.find(settings):
            return ProviderStatus(cls.id, cls.label, True)
        return ProviderStatus(cls.id, cls.label, False, hermes.INSTALL)

    # ------------------------------------------------------------ processo
    def _env(self) -> dict[str, str]:
        # Se o serviço do Hermes estiver desligado, ele abre um só para conversas: ligar os mensageiros e os
        # agendamentos do usuário é escolha dele, não um efeito de abrir o chat do Piu.
        return {**hermes.environment(), "HERMES_SINGLE_QUERY_SESSION": "1"}

    def _workspace(self) -> str:
        """A pasta da conversa, com as instruções do Piu no arquivo que o Hermes lê ao abri-la."""
        folder = hermes.WORK / (hermes.TASK_FOLDER if self.task else hermes.CHAT_FOLDER)
        folder.mkdir(parents=True, exist_ok=True)
        text = system_prompt(self.who, "o da sua ferramenta `terminal`", task=self.task) + NOTES + "\n"
        path = folder / ".hermes.md"
        try:
            same = path.read_text(encoding="utf-8") == text
        except OSError:
            same = False
        if not same:
            path.write_text(text, encoding="utf-8")
        return str(folder)

    async def _start(self) -> None:
        if self._proc is not None and self._proc.returncode is None:
            return
        path = hermes.find(self.settings)
        if path is None:
            raise HermesError(hermes.NOT_FOUND)
        self._lost()
        self._deaf()
        self._proc = await asyncio.create_subprocess_exec(
            *hermes.command(path, self.agent, "acp"), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, cwd=self._workspace(), env=self._env(), limit=32 * 1024 * 1024,
            creationflags=hermes.NO_WINDOW)
        self._reader = asyncio.create_task(self._read(self._proc))
        self._errors = asyncio.create_task(self._read_errors(self._proc))
        try:
            await self._greet()
        except HermesError:  # abriu e não conversa: a próxima tentativa começa com outro processo
            await self.close()
            raise

    async def _greet(self) -> None:
        from .. import __version__

        hello = await self._request("initialize", {
            "protocolVersion": 1,
            "clientCapabilities": {"fs": {"readTextFile": False, "writeTextFile": False}, "terminal": False,
                                   "elicitation": {"form": {}}},
            "clientInfo": {"name": "piu", "title": "Piu", "version": __version__},
        })
        # Sem provedor de modelos, a única entrada que ele oferece é a configuração num terminal.
        methods = [str(item.get("id") or "") for item in hello.get("authMethods") or [] if isinstance(item, dict)]
        self._ready = not methods or any(method != "hermes-setup" for method in methods)

    def _send(self, message: dict) -> None:
        if self._proc is None or self._proc.stdin is None or self._proc.returncode is not None:
            raise HermesError("O Hermes não está rodando.")
        line = json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False)
        self._proc.stdin.write((line + "\n").encode("utf-8"))

    async def _request(self, method: str, params: dict, timeout: float | None = REQUEST_TIMEOUT) -> dict:
        self._next_id += 1
        request_id = self._next_id
        future = asyncio.get_running_loop().create_future()
        self._waiting[request_id] = future
        try:
            self._send({"id": request_id, "method": method, "params": params})
            return await asyncio.wait_for(future, timeout)
        except asyncio.TimeoutError:
            raise HermesError(f"O Hermes demorou demais para responder ({method}).") from None
        finally:
            self._waiting.pop(request_id, None)

    async def _read(self, proc: asyncio.subprocess.Process) -> None:
        try:
            while True:
                line = await proc.stdout.readline()
                if not line:
                    break
                try:
                    message = json.loads(line.decode("utf-8", "replace"))
                except ValueError:
                    continue
                if not isinstance(message, dict):
                    continue
                if "method" in message and "id" in message:
                    asyncio.create_task(self._answer(message))
                elif message.get("method") == "session/update":
                    params = message.get("params") or {}
                    try:
                        self._on_update(str(params.get("sessionId") or ""), params.get("update") or {})
                    except Exception as exc:  # um aviso inesperado não derruba a conversa
                        print(f"[hermes] aviso ignorado: {type(exc).__name__}: {exc}", file=sys.stderr)
                elif "id" in message:
                    future = self._waiting.get(message["id"])
                    if future is not None and not future.done():
                        if message.get("error"):
                            future.set_exception(HermesError(_message(message["error"])))
                        else:
                            future.set_result(message.get("result") or {})
        finally:
            gone = HermesError("O Hermes fechou a conexão.")
            for future in list(self._waiting.values()):
                if not future.done():
                    future.set_exception(gone)
            if self._proc is proc:
                self._lost()

    def _lost(self) -> None:
        """A conversa aberta não vale mais (o processo caiu, ou o Hermes a fechou): a próxima mensagem a retoma."""
        if self._session is not None:
            self._session, self.resume = None, self.session_id

    async def _read_errors(self, proc: asyncio.subprocess.Process) -> None:
        # O registro dele cita conversas e caminhos: fica no Hermes, em logs. Aqui só se esvazia o cano.
        while proc.stderr is not None and await proc.stderr.readline():
            pass

    async def close(self) -> None:
        proc, self._proc = self._proc, None
        self._session = None
        self._drop_timers()
        self._deaf()
        if proc is not None and proc.returncode is None:
            try:
                proc.stdin.close()
                await asyncio.wait_for(proc.wait(), 4)
            except (asyncio.TimeoutError, OSError):
                await asyncio.to_thread(hermes.stop, proc.pid)

    def _deaf(self) -> None:
        """Para de ouvir o processo. O ``hermes.exe`` só abre o Python do Hermes: se ele cair, o Python pode seguir
        falando, e a conversa apareceria em dobro."""
        for task in (self._reader, self._errors):
            if task is not None:
                task.cancel()
        self._reader = self._errors = None

    async def reset(self, resume: str | None = None) -> None:
        await self.interrupt()
        self._finish_alone()
        old, self._session = self._session, None
        self.resume = self.session_id = resume
        # Uma conversa guardada volta para o agente que a teve; uma nova é do agente escolhido.
        agent = hermes.valid(resume.rpartition("/")[0]) if resume else hermes.chosen(self.settings)
        if agent != self.agent:  # outro agente é outro Hermes: memória, skills e contas próprias
            self.agent = agent
            await self.close()
        elif old is not None:
            try:  # solta as ferramentas que ele mantinha abertas para a conversa anterior
                await self._request("session/close", {"sessionId": old}, timeout=10)
            except HermesError:
                pass

    # ------------------------------------------------------------- conversa
    def _servers(self) -> list[dict]:
        server = gesture_server(self.task)
        env = {**server["env"], "PIU_GATE": "1"}
        if os.environ.get("PIU_CONFIG"):  # o Hermes abre o servidor com o ambiente dele, não com o do mascote
            env["PIU_CONFIG"] = os.environ["PIU_CONFIG"]
        return [{"name": SERVER_NAME, "command": server["command"], "args": server["args"],
                 "env": [{"name": key, "value": value} for key, value in sorted(env.items())]}]

    def tools_ready(self) -> None:
        """O servidor do Piu avisou que entregou a lista de ferramentas ao Hermes."""
        self._tools_seen.set()

    async def _open(self, method: str, extra: dict) -> dict:
        """Abre ou retoma a conversa, com as ferramentas do Piu junto."""
        self._tools_seen.clear()
        params = {"cwd": self._workspace(), "mcpServers": self._servers(), **extra}
        return await self._request(method, params, OPEN_TIMEOUT)

    async def _has_tools(self) -> bool:
        if not self.check_tools:
            return True
        try:
            await asyncio.wait_for(self._tools_seen.wait(), TOOLS_TIMEOUT)
            return True
        except asyncio.TimeoutError:
            return False

    async def connect(self) -> None:
        async with self._gate:
            await self._connect()

    async def _connect(self) -> None:
        await self._start()
        if self._session is not None:
            return
        opened = None
        if self.resume:
            wanted, self.resume = self.resume.rpartition("/")[2], None
            self._loading = True
            try:
                opened = await self._open("session/resume", {"sessionId": wanted})
                self._session = wanted
            except HermesError:
                self.host.tool(NO_MEMORY)
            finally:
                self._loading = False
        if self._session is None:
            opened = await self._open("session/new", {})
            if not await self._has_tools():
                # O Hermes dá cinco segundos para um servidor abrir. Num computador frio pode não bastar; na segunda
                # vez, o Python já está na memória.
                first = str(opened.get("sessionId") or "")
                again = await self._open("session/new", {})
                if first:
                    self._later("session/close", {"sessionId": first})
                opened = again
                if not await self._has_tools():
                    self.host.note("O Hermes abriu sem as ferramentas do Piu (tela, mouse e janelas): elas demoraram demais "
                                   "para carregar. Comece uma conversa nova para tentar de novo.")
            self._session = str(opened.get("sessionId") or "")
            if not self._session:
                self._session = None
                raise HermesError("O Hermes não abriu a conversa.")
            self._default_model = str((opened.get("models") or {}).get("currentModelId") or "")
        self._learn(opened or {})
        key = f"{self.agent}/{self._session}" if self.agent else self._session
        if key != self.session_id:
            self.session_id = key
            self.host.session(key)
        await self._choose()

    def _later(self, method: str, params: dict) -> None:
        """Um pedido cuja resposta não importa."""
        async def ask() -> None:
            try:
                await self._request(method, params, timeout=20)
            except HermesError:
                pass

        asyncio.create_task(ask())

    def _learn(self, opened: dict) -> None:
        models = opened.get("models") or {}
        self._offered = [item for item in models.get("availableModels") or [] if isinstance(item, dict)]
        self._current_model = str(models.get("currentModelId") or "")
        self._mode = str((opened.get("modes") or {}).get("currentModeId") or "")
        self._options(opened.get("configOptions"))

    def _options(self, options) -> None:
        for option in options if isinstance(options, list) else []:
            if not isinstance(option, dict):
                continue
            if option.get("id") == "reasoning_effort":
                self._levels = [str(item.get("value")) for item in option.get("options") or []
                                if isinstance(item, dict) and item.get("value")]
                self._current_level = str(option.get("currentValue") or "")
            elif option.get("id") == "model" and option.get("currentValue"):
                self._current_model = str(option["currentValue"])
        model = self._catalog.model(self._current_model)
        if model is not None:  # cada modelo aceita os seus níveis
            model.efforts = self._efforts()

    def _efforts(self) -> list[str]:
        return [level for level in self._levels if level != "default"]

    async def _choose(self) -> None:
        """Leva para a conversa o modelo, a inteligência e o modo de permissões escolhidos no Piu."""
        wanted = self.model or self._default_model
        if wanted and wanted not in (self._current_model, self._refused):
            self._refused = ""
            try:
                await self._request("session/set_model", {"sessionId": self._session, "modelId": wanted}, 120)
                self._current_model = wanted
            except HermesError as exc:
                self._refused = wanted
                self.host.note(f"O Hermes não aceitou o modelo {wanted.partition(':')[2] or wanted}. Continuo no de antes.")
                print(f"[hermes] modelo {wanted}: {exc}", file=sys.stderr)
        level = self.effort or "default"
        if level != self._current_level and level in self._levels:
            await self._config("reasoning_effort", level)
        await self._apply_mode()

    async def _config(self, key: str, value: str) -> None:
        try:
            result = await self._request("session/set_config_option",
                                         {"sessionId": self._session, "configId": key, "value": value})
            self._options(result.get("configOptions"))
        except HermesError as exc:
            print(f"[hermes] ajuste {key}: {exc}", file=sys.stderr)

    async def _apply_mode(self) -> None:
        wanted = "dont_ask" if self.auto else "default"
        if self._session is None or wanted == self._mode:
            return
        try:
            await self._request("session/set_mode", {"sessionId": self._session, "modeId": wanted})
            self._mode = wanted
        except HermesError as exc:
            print(f"[hermes] modo de permissões: {exc}", file=sys.stderr)

    async def apply(self, model: str, effort: str) -> None:
        self.model, self.effort = model, effort
        if self._session is not None:
            await self._choose()

    async def set_auto(self, auto: bool) -> None:
        self.auto = auto
        await self._apply_mode()

    # ------------------------------------------------------------- catálogo
    async def catalog(self) -> Catalog:
        await self.connect()
        skills = [SkillInfo(*COMMANDS["compress"], "", "command")]
        for _ in range(10):  # a lista chega logo depois de a conversa abrir
            if self._commands:
                break
            await asyncio.sleep(0.1)
        for command in self._commands:
            name = str(command.get("name") or "")
            if not name or name in UNLISTED or name == "compress":
                continue
            shown, about = COMMANDS.get(name, (name, " ".join(str(command.get("description") or "").split())[:300]))
            hint = str((command.get("input") or {}).get("hint") or "")
            skills.append(SkillInfo(shown, about, "" if name in COMMANDS else hint, "command"))
        # As skills são do Hermes, e ele as usa por conta própria: o ajuste "Usar skills" não vale aqui.
        taken = {skill.name for skill in skills}
        found = await asyncio.to_thread(hermes.skills, self.agent)
        skills += [SkillInfo(name, about) for name, about in found if name not in taken]
        agent = next((item for item in await asyncio.to_thread(hermes.agents) if item.name == self.agent), None)
        self._catalog = Catalog(parse_models(self._offered, self._default_model or self._current_model, self._efforts()),
                                skills, f"Agente {agent.label}" if agent is not None else "")
        return self._catalog

    # ---------------------------------------------------------------- turno
    def _blocks(self, text: str, images: list[bytes]) -> list[dict]:
        stripped = text.strip()
        if re.match(r"/compact\b", stripped):
            text = "/compress" + stripped[len("/compact"):]
        blocks: list[dict] = [{"type": "text", "text": text}]
        for data in images:
            blocks.append({"type": "image", "data": base64.b64encode(data).decode("ascii"),
                           "mimeType": "image/png" if data[:4] == b"\x89PNG" else "image/jpeg"})
        return blocks

    async def turn(self, text: str, images: list[bytes]) -> tuple[bool, str]:
        self._halt = False
        if not self._ready:  # ele pode ter sido configurado depois: só um processo novo percebe
            await self.close()
        await self.connect()
        if not self._ready:
            return True, LOGIN_NEEDED
        await self._choose()  # o que mudou no menu durante a resposta anterior
        if self._halt:
            return False, ""
        self._finish_alone()
        self._plan = ""
        quiet = bool(re.match(r"\s*/compact\b", text))
        error, detail = await self._prompt(self._blocks(text, images), quiet)
        if error and detail in ("not_found", "session_closed"):  # o serviço do Hermes reiniciou e soltou a conversa
            self._lost()
            await self.connect()
            error, detail = await self._prompt(self._blocks(text, images), quiet)
        lost = _DISCARD.findall(detail) if error else []
        if lost:
            # O serviço do Hermes reiniciou no meio de uma resposta e a conversa espera alguém reconhecer isso.
            for number in dict.fromkeys(lost):
                await self._prompt([{"type": "text", "text": f"/discard {number}"}], quiet=True)
            if "nothing was submitted" in detail:
                return await self._prompt(self._blocks(text, images), quiet)
            return True, "O Hermes reiniciou no meio da resposta. Confira o que ele já fez e envie de novo."
        return error, detail

    async def _prompt(self, blocks: list[dict], quiet: bool = False) -> tuple[bool, str]:
        """Uma mensagem até o fim da resposta. ``quiet``: a resposta é de um comando, e não da IA."""
        self._turning, self._message, self._text, self._held = True, "", "", ""
        self._muted = quiet
        try:
            await self._request("session/prompt", {"sessionId": self._session, "prompt": blocks}, timeout=None)
        except HermesError as exc:
            said = (self._held or self._text).strip()
            if self._held:  # o motivo da falha vai no aviso, não como uma fala
                self._drop_timers()
                self._held = ""
            self._flush()
            return True, trouble(str(exc), said)
        finally:
            self._turning = False
            said = (self._text + self._held).strip()
            self._muted, muted = False, self._muted
            if muted:
                self._drop_timers()
                self._text = self._held = ""
        if quiet:
            if blocks[0]["text"].startswith("/compress"):
                self.host.tool("A conversa ainda é curta: não havia o que resumir" if re.search(r"no changes|nothing to compress", said, re.I) else
                               "Contexto compactado: o começo da conversa virou um resumo")
        else:
            self._flush()
        return False, ""

    _muted = False

    async def interrupt(self) -> None:
        self._halt = True
        if self._session and self._turning:
            try:
                self._send({"method": "session/cancel", "params": {"sessionId": self._session}})
            except HermesError:
                pass

    # --------------------------------------------------------------- texto
    def _drop_timers(self) -> None:
        for timer in (self._release, self._alone):
            if timer is not None:
                timer.cancel()
        self._release = self._alone = None

    def _chunk(self, text: str, message: str) -> None:
        if not text or (self._halt and self._turning):  # depois de parar, ele ainda manda um aviso em inglês
            return
        if message != self._message:
            self._flush()
            self._message = message
        if self._muted:
            self._text += text
            return
        if not self._text and not self._held and len(text) > WHOLE and self._turning:
            self._held = text
            self._release = asyncio.get_running_loop().call_later(HOLD, self._let_go)
            return
        self._let_go()
        self._text += text
        self.host.delta(text)

    def _let_go(self) -> None:
        if self._release is not None:
            self._release.cancel()
            self._release = None
        if self._held:
            text, self._held = self._held, ""
            self._text += text
            self.host.delta(text)

    def _flush(self) -> None:
        """Fecha o bloco de texto: o que vier depois é outra fala."""
        self._let_go()
        text, self._text = self._text.strip(), ""
        if text:
            self.host.text(text)

    # -------------------------------------------------------- notificações
    def _on_update(self, session: str, update: dict) -> None:
        kind = update.get("sessionUpdate")
        if kind == "available_commands_update":
            self._commands = [item for item in update.get("availableCommands") or [] if isinstance(item, dict)]
            return
        if self._loading or self._session is None or session != self._session:
            return
        if kind == "agent_message_chunk":
            content = update.get("content") or {}
            text = str(content.get("text") or "") if content.get("type", "text") == "text" else ""
            if not self._turning and not self._by_itself(text):
                return
            self._chunk(text, str(update.get("messageId") or ""))
        elif kind == "tool_call":
            if not self._turning:
                self._by_itself()
            summary = summarize(str(update.get("title") or ""), update.get("rawInput"))
            if not self._muted:
                self._flush()
            if summary:
                self.host.tool(summary)
        elif kind == "plan":
            self._on_plan(update.get("entries") or [])
        elif kind == "config_option_update":
            self._options(update.get("configOptions"))
        elif kind == "current_mode_update":
            self._mode = str(update.get("currentModeId") or self._mode)

    def _on_plan(self, entries: list) -> None:
        entries = [item for item in entries if isinstance(item, dict)]
        doing = next((item for item in entries if item.get("status") == "in_progress"), None)
        if doing is None:
            return
        done = sum(1 for item in entries if item.get("status") == "completed")
        line = f"Plano, passo {done + 1} de {len(entries)}: {' '.join(str(doing.get('content') or '').split())}"
        if line != self._plan:
            self._plan = line
            self.host.tool(line)

    def _by_itself(self, text: str = "") -> bool:
        """O Hermes falou sem uma mensagem do usuário: um trabalho em segundo plano acabou. O protocolo não avisa o fim
        dessa resposta, então ela termina quando ele fica quieto."""
        if self._alone is None:
            if text and _TOOLS_NOTICE.search(text) and len(text) < 400:  # aviso técnico de servidor MCP
                return False
            self.host.background(True)
        else:
            self._alone.cancel()
        self._alone = asyncio.get_running_loop().call_later(QUIET, self._finish_alone)
        return True

    def _finish_alone(self) -> None:
        if self._alone is not None:
            self._alone.cancel()
            self._alone = None
            self._flush()
            self.host.background(False)

    # --------------------------------------------------- pedidos do Hermes
    async def _answer(self, message: dict) -> None:
        method, params = str(message["method"]), message.get("params") or {}
        try:
            if method == "session/request_permission":
                result = await self._permit(params)
            elif method == "elicitation/create":
                result = await self._elicit(params)
            else:
                result = None
        except Exception as exc:
            result = None
            print(f"[hermes] pedido {method}: {type(exc).__name__}: {exc}", file=sys.stderr)
        try:
            if result is None:
                self._send({"id": message["id"], "error": {"code": -32601, "message": f"Sem suporte a {method}"}})
            else:
                self._send({"id": message["id"], "result": result})
        except HermesError:
            pass

    async def _permit(self, params: dict) -> dict:
        call = params.get("toolCall") or {}
        options = [item for item in params.get("options") or [] if isinstance(item, dict)]
        ids = {str(item.get("optionId")) for item in options}

        def pick(option: str) -> dict:
            return {"outcome": {"outcome": "selected", "optionId": option}}

        if any(option.startswith("choice-") for option in ids):  # uma pergunta com opções, em forma de cartão
            choices = {str(item.get("name")): str(item["optionId"]) for item in options
                       if str(item.get("optionId")).startswith("choice-")}
            answer = await self._ask(str(call.get("title") or "Qual opção?"), list(choices))
            return pick(choices.get(answer, "skip"))
        key, summary, args, must_ask = permission(call, self.auto)
        allowed = key is None or await self.host.approve(key, summary, args, must_ask=must_ask)
        for item in options:
            kind = str(item.get("kind") or "")
            if kind == ("allow_once" if allowed else "reject_once"):
                return pick(str(item["optionId"]))
        return pick("allow_once" if allowed else "deny")

    async def _ask(self, question: str, choices: list[str], multi: bool = False) -> str:
        answers = await self.host.ask([{"question": question, "options": [{"label": choice} for choice in choices],
                                        "multiSelect": multi}])
        return str(next(iter(answers.values()), "")) if answers else ""

    async def _elicit(self, params: dict) -> dict:
        """Uma pergunta do Hermes: com opções, com várias escolhas ou de resposta livre."""
        fields = (params.get("requestedSchema") or {}).get("properties") or {}
        name = "answer" if "answer" in fields else next(iter(fields), "answer")
        field = fields.get(name) or {}
        multi = field.get("type") == "array"
        source = (field.get("items") or {}) if multi else field
        choices = [str(item) for item in source.get("enum") or []]
        answer = await self._ask(str(params.get("message") or "O Hermes quer saber"), choices, multi)
        if not answer:
            return {"action": "decline"}
        return {"action": "accept", "content": {name: _split(answer, choices) if multi else answer}}


def _split(answer: str, choices: list[str]) -> list[str]:
    """As opções marcadas, que chegam juntas e separadas por vírgula. O que não é opção foi escrito pelo usuário."""
    picked = [choice for choice in choices if re.search(rf"(?:^|, ){re.escape(choice)}(?=, |$)", answer)]
    return picked or [answer]


def _message(error) -> str:
    """O motivo de uma falha: o ACP põe o texto geral em ``message`` e o que interessa em ``data``."""
    if not isinstance(error, dict):
        return str(error or "")[:600]
    data = error.get("data")
    details = data.get("details") if isinstance(data, dict) else data
    return str(details or error.get("message") or "")[:600]


def trouble(code: str, said: str) -> str:
    """O que contar ao usuário. ``said`` é a explicação que o Hermes escreveu antes de desistir."""
    if code == "admitted_turn_failed":
        said = _TRAILER.sub("", said).strip().removeprefix("⚠️").strip()
        if _SETUP.search(said):
            return LOGIN_NEEDED
        return said[:600] or "O Hermes não concluiu a resposta."
    return code or "O Hermes não concluiu a resposta."


def parse_models(offered: list[dict], default: str, efforts: list[str]) -> list[ModelInfo]:
    """Os modelos de todas as contas ligadas ao Hermes. Os da conta em uso vêm primeiro; os outros, em "Mais modelos"."""
    provider = default.partition(":")[0]
    models = []
    for item in offered:
        model_id = str(item.get("modelId") or "")
        if not model_id:
            continue
        name = str(item.get("name") or model_id)
        account, _, bare = name.partition(" · ")
        same = model_id.partition(":")[0] == provider
        models.append(ModelInfo(id=model_id, label=(bare or name) if same else name, description=account if bare else "",
                                efforts=list(efforts), is_default=model_id == default, extra=not same, short=bare or name))
    return models


def _piu(tool: str) -> str:
    """O nome de uma ferramenta do Piu como o resto do projeto a conhece, ou o próprio nome."""
    match = _PIU_TOOL.fullmatch(tool)
    return PREFIX + match.group(1) if match else tool


def summarize(title: str, raw=None) -> str:
    """Uma ação do Hermes em português. O título vem como ``ferramenta: resumo``."""
    name, _, preview = title.partition(": ")
    name, preview = name.strip(), preview.strip()
    if name.startswith("mcp__"):
        tool = _piu(name)
        if tool.removeprefix(PREFIX) in ("wait_result", "ask_user", "list_resources", "read_resource", "list_prompts", "get_prompt"):
            return ""
        return describe(tool, raw if isinstance(raw, dict) else {})
    if name.startswith("kanban_"):
        label = "Quadro de tarefas do Hermes"
    elif name in TOOLS:
        label = TOOLS[name]
        if not label:
            return ""
    else:
        label = name.replace("_", " ")
    return label if not preview or name in _BARE else f"{label}: {preview}"


def permission(call: dict, auto: bool) -> tuple[str | None, str, dict | None, bool]:
    """O pedido de aprovação do Hermes, para o cartão do mascote: (chave do "Sempre", resumo, argumentos, precisa de
    uma pessoa mesmo no automático?). Chave None = não precisa perguntar."""
    raw = call.get("rawInput") if isinstance(call.get("rawInput"), dict) else {}
    title = str(call.get("title") or "")
    changes = [item for item in call.get("content") or [] if isinstance(item, dict) and item.get("type") == "diff"]
    if changes or str(call.get("toolCallId") or "").startswith("edit-approval"):
        told = []
        for item in changes:
            before, after = str(item.get("oldText") or ""), str(item.get("newText") or "")
            told.append(f"{item.get('path')}\n" + (f"Sai:\n{before}\n\nEntra:\n{after}" if before else after))
        # No automático ele só pergunta por arquivos delicados, como as próprias instruções e chaves.
        return "Edit", "Editar arquivos:\n" + ("\n\n".join(told) or title), None, auto
    command, reason = str(raw.get("command") or ""), " ".join(str(raw.get("description") or "").split())
    asks = _MCP_ASKS.match(command)
    if asks:  # um servidor MCP que o usuário marcou no Hermes para perguntar sempre. O do Piu entra assim como plugin.
        name = f"mcp__{asks[2]}__{asks[1]}"
        given = command.partition("Arguments:")[2].strip()
        args = _arguments(given)
        ours = name.startswith(PREFIX)
        if ours and args is not None and free(name, args):
            return None, "", None, False
        told = describe(name, args or {}, full=True) + (f"\n{given}" if args is None else "")
        return name, told, args, not ours
    if command:
        # A chave leva o motivo: "Sempre" para um tipo de comando perigoso não libera os outros tipos.
        return (f"terminal: {reason}", describe("Bash", {"command": command}, full=True), {"command": command}, True)
    return f"hermes: {title}", title or "Uma ação do Hermes", None, True


def _arguments(text: str) -> dict | None:
    """Os argumentos que vieram no pedido. None quando vieram cortados: aí não dá para saber o que a ação faz."""
    try:
        value = json.loads(text) if text else {}
    except ValueError:
        return None
    return value if isinstance(value, dict) else None
