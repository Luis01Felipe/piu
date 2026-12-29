"""Testes da ligação com o Hermes Agent: chat, aprovações, agentes, conversas, MCPs e o plugin.

Não usa o Hermes instalado nem a pasta dele: tudo roda numa pasta temporária, com o ``fake_hermes.py`` no lugar do programa.

    .venv\\Scripts\\python.exe tests\\test_hermes.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "tests"))

TMP = Path(tempfile.mkdtemp(prefix="piu-hermes-"))
HOME = TMP / "hermes"
LOG = TMP / "pedidos.jsonl"
os.environ.update(PIU_CONFIG=str(TMP / "config.json"), HERMES_HOME=str(HOME), FAKE_HERMES_LOG=str(LOG))
os.environ.pop("PIU_GATE", None)

from piu import errors, gate, hermes, hermes_plugin, history, mcpservers  # noqa: E402
from piu.config import Settings  # noqa: E402
from piu.providers import base  # noqa: E402
from piu.providers import hermes as provider  # noqa: E402
from smoke_mcp import check, results  # noqa: E402
from test_providers import RecordingHost  # noqa: E402

# O test_providers aponta o PIU_CONFIG para a pasta dele ao ser importado.
os.environ.update(PIU_CONFIG=str(TMP / "config.json"), HERMES_HOME=str(HOME))
hermes.WORK = TMP / "piu"
FAKE = TMP / "hermes.cmd"
FAKE.write_text(f'@"{sys.executable}" "{ROOT / "tests" / "fake_hermes.py"}" %*\r\n', encoding="utf-8")


def settings_for(**changes) -> Settings:
    return Settings(**{"log_dir": str(TMP / "logs"), "hermes_path": str(FAKE), **changes})


def sent(method: str) -> list[dict]:
    rows = [json.loads(line) for line in LOG.read_text(encoding="utf-8").splitlines()] if LOG.is_file() else []
    return [row["params"] for row in rows if row["method"] == method]


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_home() -> None:
    """Uma pasta do Hermes com dois agentes, skills, servidores MCP e conversas. Nomes inventados."""
    write(HOME / "config.yaml", """
model: {default: modelo-um}
skills: {disabled: [desligada]}
mcp_servers:
  notas: {command: npx, args: [-y, notas-mcp], env: {NOTAS_KEY: "${NOTAS_KEY}"}, trust: untrusted}
  parado: {command: npx, args: [parado], enabled: false}
  conta: {url: "https://exemplo.com/mcp", auth: oauth}
  site: {url: "https://exemplo.org/eventos", transport: sse}
""")
    write(HOME / ".env", "# chaves\nNOTAS_KEY='segredo-de-teste-123'\n")
    write(HOME / "profiles" / "pesquisa" / "profile.yaml", "display_name: Pesquisa\ndescription: Procura na web\n")
    write(HOME / "profiles" / "pesquisa" / "config.yaml", "mcp_servers: {busca: {command: uvx, args: [busca-mcp]}}\n")
    write(HOME / "profiles" / "nome inválido!" / "profile.yaml", "display_name: X\n")
    write(HOME / "skills" / "cozinha" / "receita" / "SKILL.md", "---\nname: Meu Relatorio\ndescription: Monta o relatório\n---\n")
    write(HOME / "skills" / "desligada" / "SKILL.md", "---\nname: desligada\ndescription: Não aparece\n---\n")
    write(HOME / "skills" / "so-mac" / "SKILL.md", "---\nname: so-mac\ndescription: Outro sistema\nplatforms: [macos]\n---\n")
    now = time.time()
    with sqlite3.connect(HOME / "state.db") as db:
        db.execute("CREATE TABLE sessions (id TEXT, source TEXT, title TEXT, cwd TEXT, started_at REAL, last_activity_at REAL, "
                   "message_count INT, archived INT, hidden INT)")
        db.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, timestamp REAL, active INT)")
        db.executemany("INSERT INTO sessions VALUES (?,?,?,?,?,?,?,?,?)", [
            ("s1", "cli", "Plano da horta", "C:\\projetos\\horta", now - 90, now - 60, 3, 0, 0),
            ("s2", "telegram", "Conversa de mensageiro", "", now, now, 5, 0, 0),
            ("s3", "local", "Feita pelo Piu", str(hermes.WORK / hermes.CHAT_FOLDER), now, now, 2, 0, 0),
            ("s4", "cli", "Arquivada", "", now, now, 2, 1, 0),
        ])
        db.executemany("INSERT INTO messages (session_id, role, content, timestamp, active) VALUES (?,?,?,?,?)", [
            ("s1", "user", "Quero plantar tomate <contexto-do-mascote>janela</contexto-do-mascote>", now - 80, 1),
            ("s1", "tool", "resultado interno", now - 75, 1),
            ("s1", "assistant", "Comece pelo canteiro.", now - 70, 1),
            ("s1", "assistant", "versão apagada", now - 65, 0),
            ("s2", "user", "mensagem de outra pessoa sobre tomate", now, 1),
        ])


# ------------------------------------------------------------------ leitura ----
def test_reading() -> None:
    check("sem a pasta do Hermes, não há agentes nem erro", hermes.agents() == [] and hermes.conversations() == [])
    make_home()
    found = hermes.agents()
    check("os agentes do Hermes aparecem com o nome que a pessoa deu", [(a.name, a.label) for a in found] ==
          [("default", "Padrão"), ("pesquisa", "Pesquisa")] and found[1].description == "Procura na web", str(found))
    check("um agente apagado no Hermes volta para o padrão", hermes.chosen(Settings(hermes_agent="sumiu")) == ""
          and hermes.chosen(Settings(hermes_agent="pesquisa")) == "pesquisa" and hermes.valid("../fora") == "")
    check("skills do Hermes: viram comando, sem as desligadas nem as de outro sistema",
          hermes.skills() == [("meu-relatorio", "Monta o relatório")], str(hermes.skills()))
    check("HERMES_HOME de um agente leva à mesma raiz", _root_of(HOME / "profiles" / "pesquisa") == HOME)
    check("o comando escolhe o agente", hermes.command("hermes.exe", "pesquisa", "acp") == ["hermes.exe", "-p", "pesquisa", "acp"]
          and hermes.command("hermes.exe", "", "acp") == ["hermes.exe", "acp"])
    os.environ["PYTHONHOME"], kept = "x", os.environ.get("PYTHONHOME")
    check("o Hermes abre sem o Python do mascote no ambiente", "PYTHONHOME" not in hermes.environment()
          and hermes.environment()["HERMES_HOME"] == str(HOME))
    os.environ.pop("PYTHONHOME") if kept is None else os.environ.update(PYTHONHOME=kept)


def _root_of(path: Path) -> Path:
    os.environ["HERMES_HOME"] = str(path)
    try:
        return hermes.root()
    finally:
        os.environ["HERMES_HOME"] = str(HOME)


def test_conversations() -> None:
    logs = str(TMP / "logs")
    said = history.listing(logs, "hermes")
    check("chats_list mostra as conversas do Hermes, sem mensageiros, arquivadas nem as do próprio Piu",
          "hermes:default/s1" in said and "Plano da horta" in said and "pasta horta" in said
          and not any(other in said for other in ("mensageiro", "Feita pelo Piu", "Arquivada")), said)
    said = history.reading(logs, "hermes:default/s1")
    check("chats_read traz só o que foi dito", "Quero plantar tomate" in said and "[Hermes" in said and "Comece pelo canteiro" in said
          and not any(other in said for other in ("resultado interno", "versão apagada", "contexto-do-mascote")), said)
    check("uma conversa de mensageiro não é lida nem pelo id", "Não achei" in history.reading(logs, "hermes:default/s2"))
    check("um id que sai da pasta é recusado", "Não achei" in history.reading(logs, "hermes:../../x/s1"))
    said = history.searching(logs, "tomate", "hermes")
    check("chats_search procura no Hermes", "hermes:default/s1" in said and "outra pessoa" not in said, said)


def test_mcps() -> None:
    settings = settings_for(mcp_config=str(TMP / "mcp.json"))
    keep = mcpservers.external_files
    mcpservers.external_files = list  # só os do Hermes: os outros programas deste computador não entram no teste
    try:
        found = {server.name: server for server in mcpservers.discover(settings)}
        check("a aba MCPs lista os servidores do Hermes, sem os desligados e os que entram pela conta dele",
              set(found) == {"notas", "site", "busca"}, str(sorted(found)))
        check("e diz de que agente vieram", found["notas"].source == "Hermes" and found["busca"].source == "Hermes · agente Pesquisa")
        check("servidor com transporte SSE é reconhecido", found["site"].entry["type"] == "sse")
        check("vêm desligados até a pessoa ligar", mcpservers.enabled_servers(settings) == {})
        settings.mcp_enabled = {"notas": "on"}
        entry = mcpservers.enabled_servers(settings)["notas"]
        check("ligado, recebe a variável do .env do Hermes", entry["env"] == {"NOTAS_KEY": "segredo-de-teste-123"})
        check("e o valor não aparece na tela nem nos avisos", "segredo" not in found["notas"].secrets()
              and "segredo" not in mcpservers.scrub("erro com segredo-de-teste-123", entry))
    finally:
        mcpservers.external_files = keep


# --------------------------------------------------------------------- chat ----
async def _chat() -> None:
    settings = settings_for()
    check("Hermes instalado é reconhecido", provider.HermesBackend.status(settings).available)
    missing = provider.HermesBackend.status(settings_for(hermes_path=str(TMP / "nao-existe.exe")))
    check("sem o Hermes, diz como instalar", not missing.available and "hermes" in missing.reason.lower(), missing.reason)

    host = RecordingHost({"Edit": True})
    backend = provider.HermesBackend(settings, host)
    catalog = await asyncio.wait_for(backend.catalog(), 30)
    check("modelos do Hermes: os da conta em uso primeiro, os outros em “Mais modelos”",
          [(m.label, m.extra, m.is_default) for m in catalog.models] ==
          [("modelo-um", False, True), ("modelo-dois", False, False), ("Outra · modelo-tres", True, False)], str(catalog.models))
    check("níveis de raciocínio, até o ultra", catalog.default().efforts == ["none", "low", "medium", "high", "ultra"])
    check("comandos e skills do Hermes no menu", [s.name for s in catalog.skills] == ["compact", "usage", "receita", "meu-relatorio"],
          str([s.name for s in catalog.skills]))
    opened = sent("session/new")[0]
    server = opened["mcpServers"][0]
    env = {item["name"]: item["value"] for item in server["env"]}
    check("a conversa abre com as ferramentas do Piu, com aprovação pelo mascote",
          server["name"] == "piu" and server["args"] == ["-m", "piu"] and env["PIU_GATE"] == "1"
          and env["PIU_CONFIG"] == os.environ["PIU_CONFIG"], str(server))
    text = (Path(opened["cwd"]) / ".hermes.md").read_text(encoding="utf-8")
    check("e com as instruções do Piu no arquivo que ele lê", Path(opened["cwd"]) == hermes.WORK / "hermes"
          and "Hermes" in text and "wait_result" in text and len(text) < 20000, str(len(text)))

    error, detail = await asyncio.wait_for(backend.turn("bom dia", [b"\x89PNGimagem"]), 20)
    check("turno pelo Hermes termina sem erro", not error, detail)
    blocks = sent("session/prompt")[0]["prompt"]
    check("a mensagem leva o texto e a imagem", [b["type"] for b in blocks] == ["text", "image"] and blocks[1]["mimeType"] == "image/png")
    check("as ações aparecem em português, e o plano no lugar da lista de tarefas interna", host.of("tool") ==
          ["Pesquisar na web: preço do café", base.describe("mcp__piu__app_launch", {"target": "bloco de notas"}), "Plano, passo 2 de 2: Ler"],
          str(host.of("tool")))
    check("a resposta chega aos poucos", host.of("delta") == ["Olá", " mundo"] and host.of("text") == ["Olá mundo"])
    check("o id da conversa é guardado", host.of("session") == ["local-1"])

    await backend.apply("nous:modelo-dois", "high")
    await backend.set_auto(True)
    check("modelo, inteligência e modo automático chegam ao Hermes",
          sent("session/set_model")[-1]["modelId"] == "nous:modelo-dois" and sent("session/set_config_option")[-1]["value"] == "high"
          and sent("session/set_mode")[-1]["modeId"] == "dont_ask")
    await backend.apply("nous:recusado", "")
    tries = len(sent("session/set_model"))
    await asyncio.wait_for(backend.turn("oi", []), 20)
    check("modelo recusado: avisa uma vez e segue no de antes", len(sent("session/set_model")) == tries
          and any("não aceitou o modelo recusado" in note for note in host.of("note")), str(host.of("note")))
    await backend.apply("", "")
    await backend.set_auto(False)

    host.asked.clear(), host.calls.clear()
    await asyncio.wait_for(backend.turn("perigo", []), 20)
    check("comando perigoso pede aprovação e a recusa volta ao Hermes", "rm -rf teste" in host.asked[0][1]
          and host.calls[0][2] is True and sent("permission/response")[-1]["outcome"]["optionId"] == "deny", str(host.calls))
    await asyncio.wait_for(backend.turn("edite", []), 20)
    check("edição de arquivo mostra o que sai e o que entra", "um" in host.asked[-1][1] and "dois" in host.asked[-1][1]
          and sent("permission/response")[-1]["outcome"]["optionId"] == "allow_once", str(host.asked[-1]))
    await asyncio.wait_for(backend.turn("servidor de fora", []), 20)
    check("servidor não confiável: o pedido leva a ferramenta e os dados", host.asked[-1][0] == "mcp__notas__apagar"
          and "id: 7" in host.asked[-1][1] and host.calls[-1][2] is True, str(host.asked[-1]))
    host.asked.clear()
    await asyncio.wait_for(backend.turn("piu do plugin", []), 20)
    answers = [item["outcome"]["optionId"] for item in sent("permission/response")[-2:]]
    check("Piu instalado como plugin: ler passa direto, agir pergunta", answers == ["allow_once", "deny"]
          and [tool for tool, _ in host.asked] == ["mcp__piu__process_kill"], f"{answers} {host.asked}")

    host.reply = {"Qual cor?": "Verde", "Quais dias?": "seg, qua"}
    host.ask = _by_question(host)
    await asyncio.wait_for(backend.turn("escolha", []), 20)
    check("pergunta com opções vira cartão do mascote", sent("permission/response")[-1]["outcome"]["optionId"] == "choice-1")
    check("e a de várias escolhas também", sent("elicitation/response")[-1] == {"action": "accept", "content": {"answer": ["seg", "qua"]}},
          str(sent("elicitation/response")))

    host.events.clear()
    task = asyncio.create_task(backend.turn("espere", []))
    await asyncio.sleep(0.5)
    await backend.interrupt()
    error, detail = await asyncio.wait_for(task, 10)
    check("parar encerra o turno, sem o aviso em inglês do Hermes", not error and host.of("text") == ["Vou contar"], str(host.events))
    host.events.clear()
    error, detail = await asyncio.wait_for(backend.turn("/compact", []), 20)
    check("/compact vira o /compress do Hermes", not error and sent("session/prompt")[-1]["prompt"][0]["text"] == "/compress"
          and any("compactado" in item for item in host.of("tool")) and host.of("text") == [], str(host.events))
    host.events.clear()
    error, detail = await asyncio.wait_for(backend.turn("falhe", []), 20)
    check("falha: o motivo vai no aviso, e não como fala", error and detail.startswith("The provider is overloaded")
          and "not processed" not in detail and host.of("text") == [], f"{detail} {host.events}")
    error, detail = await asyncio.wait_for(backend.turn("sem conta", []), 20)
    check("conta vencida pede a configuração do Hermes", error and detail == base.LOGIN_NEEDED, detail)
    host.events.clear()
    error, detail = await asyncio.wait_for(backend.turn("reiniciou", []), 20)
    check("serviço reiniciado no meio: libera a conversa e envia de novo", not error and host.of("text") == ["Agora sim"]
          and any(p["prompt"][0]["text"] == "/discard 7" for p in sent("session/prompt")), f"{detail} {host.events}")
    backend._send({"method": "teste/perder", "params": {}})
    before = len(sent("session/resume"))
    error, detail = await asyncio.wait_for(backend.turn("bom dia", []), 20)
    check("conversa que o serviço soltou é retomada sozinha", not error and len(sent("session/resume")) == before + 1, detail)

    provider.QUIET, quiet = 0.5, provider.QUIET
    host.events.clear()
    await asyncio.wait_for(backend.turn("depois avise", []), 20)
    await asyncio.sleep(1.5)
    provider.QUIET = quiet
    check("trabalho em segundo plano do Hermes: a fala aparece e a resposta termina", host.of("text")[-1] ==
          "O trabalho em segundo plano acabou." and [item[0] for item in host.of("background")] == [True, False], str(host.events))

    backend._proc.kill()
    await asyncio.sleep(0.6)
    error, detail = await asyncio.wait_for(backend.turn("bom dia", []), 20)
    check("o Hermes caiu: a próxima mensagem o reabre e retoma a conversa", not error
          and sent("session/resume")[-1]["sessionId"] == "local-1" and "fala antiga" not in "".join(host.of("text")), detail)
    host.events.clear()
    await backend.reset("perdida")
    await backend.connect()
    check("conversa perdida avisa e abre uma nova", backend.session_id.startswith("local-") and any("retomar" in t for t in host.of("tool")),
          str(host.events))
    await backend.close()
    check("fechar encerra o processo do Hermes", backend._proc is None)


def _by_question(host: RecordingHost):
    async def ask(questions: list[dict]) -> dict[str, str] | None:
        host.questions.append(questions)
        name = questions[0]["question"]
        return {name: host.reply[name]} if name in host.reply else None
    return ask


async def _agents_and_setup() -> None:
    host = RecordingHost()
    backend = provider.HermesBackend(settings_for(hermes_agent="pesquisa"), host)
    catalog = await asyncio.wait_for(backend.catalog(), 30)
    last = json.loads(LOG.read_text(encoding="utf-8").splitlines()[-1])
    check("o agente escolhido é o que responde", last["argv"] == ["-p", "pesquisa", "acp"] and catalog.account == "Agente Pesquisa",
          f"{last['argv']} {catalog.account}")
    check("a conversa guarda de que agente é", host.of("session") == ["pesquisa/local-1"])
    await backend.close()
    os.environ["FAKE_HERMES_READY"] = "0"
    try:
        backend = provider.HermesBackend(settings_for(), RecordingHost())
        error, detail = await asyncio.wait_for(backend.turn("oi", []), 20)
        check("Hermes sem modelo configurado pede a configuração", error and detail == base.LOGIN_NEEDED, detail)
        os.environ["FAKE_HERMES_READY"] = "1"
        error, detail = await asyncio.wait_for(backend.turn("oi", []), 20)
        check("configurado depois, a mensagem seguinte já funciona", not error, detail)
        await backend.close()
    finally:
        os.environ["FAKE_HERMES_READY"] = "1"
    problem = errors.explain(hermes.NOT_FOUND, "o Hermes")
    check("sem o Hermes, o cartão diz o que houve e não oferece repetir", "Hermes" in problem.title and errors.RETRY not in problem.actions,
          str(problem))


def test_chat() -> None:
    asyncio.run(_chat())
    asyncio.run(_agents_and_setup())


# -------------------------------------------------------- aprovação no servidor ----
async def _gate() -> None:
    asked, allow = [], {"value": True, "answer": {"Qual cor?": "Verde"}}

    def call(_logs, target, method, *args, **_kw):
        asked.append((target, method, args))
        return allow["answer"] if method == "ask" else allow["value"] if method == "approve" else True

    door = gate.Gate(lambda: str(TMP / "logs"), None, call)
    check("leitura não pergunta", await door.run("window_list", {}, _work("lista")) == "lista" and not asked)
    check("ação pergunta ao mascote e roda com o sim", await door.run("process_kill", {"pid": 7}, _work("feito")) == "feito"
          and asked[0][:2] == ("chat", "approve"), str(asked))
    allow["value"] = False
    try:
        await door.run("process_kill", {"pid": 7}, _work("feito"))
        said = ""
    except gate.Refused as exc:
        said = str(exc)
    check("com o não, a ação não roda", said == gate.DENIED, said)

    asked.clear()
    said = door.ask(" Qual cor? ", ["Azul", "Verde", "Verde", " "])
    check("a pergunta com opções vai para o cartão do mascote, sem opção repetida nem vazia", said == "Verde" and asked == [
        ("chat", "ask", (False, [{"question": "Qual cor?", "options": [{"label": "Azul"}, {"label": "Verde"}],
                                  "multiSelect": False}]))], f"{said} {asked}")
    allow["answer"] = None
    check("sem resposta, a IA fica sabendo que não deve insistir", door.ask("Qual cor?", ["Azul", "Verde"]) == gate.UNANSWERED)
    try:
        said = door.ask("Qual cor?", ["Azul"])
    except gate.Refused as exc:
        said = str(exc)
    check("com uma opção só não há o que escolher", "duas opções" in said and len(asked) == 2, said)

    gate.WAIT, wait = 0.3, gate.WAIT
    try:
        first = await door.run("window_list", {}, _work("demorou", 0.8))
        number = str(first).partition('number="')[2].partition('"')[0]
        check("ação longa devolve um número antes do limite do Hermes", "wait_result" in str(first) and number, str(first))
        gate.WAIT = 5
        check("e o resultado vem depois", await door.result(number) == "demorou")
        try:
            again = str(await door.result("999")) and ""
        except gate.Refused as exc:
            again = str(exc)
        check("número que não existe é explicado", "Não há ação" in again, again)
    finally:
        gate.WAIT = wait


def _work(value: str, seconds: float = 0.0):
    async def work():
        await asyncio.sleep(seconds)
        return value
    return work


def test_gate() -> None:
    check("fora do Hermes, o servidor não muda nada", gate.ON is False)
    asyncio.run(_gate())


async def _server() -> None:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    from piu import ipc

    asked, logs = [], str(TMP / "logs-servidor")
    os.makedirs(logs, exist_ok=True)
    ready = threading.Event()

    def handle(target, method, args, _kw):
        if (target, method) == ("chat", "approve"):
            asked.append(args)
            return False
        if (target, method) == ("chat", "ask"):
            return {args[1][0]["question"]: "Verde"}
        if (target, method) == ("chat", "tools_ready"):
            ready.set()
        return True

    write(TMP / "servidor.json", json.dumps({"log_dir": logs}))
    mascot = ipc.CompanionServer(logs, handle)
    mascot.start()
    server = base.gesture_server()
    env = {**os.environ, **server["env"], "PIU_GATE": "1", "PIU_CONFIG": str(TMP / "servidor.json"), "PYTHONUTF8": "1"}
    try:
        async with stdio_client(StdioServerParameters(command=server["command"], args=server["args"], env=env)) as (read, out):
            async with ClientSession(read, out) as session:
                await session.initialize()
                names = [tool.name for tool in (await session.list_tools()).tools]
                check("no modo do Hermes o servidor oferece wait_result", "wait_result" in names)
                await asyncio.sleep(0.5)
                check("e avisa o mascote que as ferramentas chegaram", ready.is_set())
                said = await session.call_tool("process_kill", {"pid": 4194300})
                check("a recusa volta como texto, para o Hermes não pausar o servidor", "não aprovou" in said.content[0].text
                      and not getattr(said, "is_error", getattr(said, "isError", False)) and len(asked) == 1, str(said))
                guide = await session.call_tool("guide", {"topic": ""})
                check("a leitura responde sem perguntar", "controlar-o-windows" in guide.content[0].text and len(asked) == 1)
                said = await session.call_tool("ask_user", {"question": "Qual cor?", "options": ["Azul", "Verde"]})
                check("a pergunta com opções devolve a escolha, sem pedir aprovação antes", said.content[0].text == "Verde"
                      and len(asked) == 1, str(said))
                said = await session.call_tool("ask_user", {"question": "Qual cor?", "options": ["Azul"]})
                check("pergunta malfeita volta com o que falta", "duas opções" in said.content[0].text
                      and "interno" not in said.content[0].text, str(said))
        env["PIU_CHAT"] = base.TASK_CHAT
        async with stdio_client(StdioServerParameters(command=server["command"], args=server["args"], env=env)) as (read, out):
            async with ClientSession(read, out) as session:
                await session.initialize()
                names = [tool.name for tool in (await session.list_tools()).tools]
                check("numa tarefa agendada não há a quem perguntar", "wait_result" in names and "ask_user" not in names)
    finally:
        mascot.close()


def test_server() -> None:
    asyncio.run(asyncio.wait_for(_server(), 60))


# ------------------------------------------------------------------- plugin ----
def test_plugin() -> None:
    settings, target = settings_for(), hermes_plugin.folder()
    check("o plugin não entra sozinho", not hermes_plugin.status().installed and hermes_plugin.ensure(settings) == [])
    hermes_plugin.install(settings)
    manifest = json.loads((target / "plugin.json").read_text(encoding="utf-8"))
    servers = json.loads((target / "mcp.json").read_text(encoding="utf-8"))
    entry = servers["mcpServers"]["piu"]
    check("instalar liga pelo comando do próprio Hermes", sent("cli")[-1] == ["plugins", "enable", "piu"])
    check("o servidor entra como não confiável: o Hermes pergunta antes de cada ferramenta",
          manifest["extensions"]["com.nousresearch.hermes"]["servers"]["piu"]["trust"] == "untrusted")
    check("o mcp.json segue o formato portátil", set(servers) == {"$schema", "mcpServers"}
          and set(entry) <= {"type", "command", "args", "env", "cwd"} and entry["command"] == "cmd" and entry["cwd"] == "${PLUGIN_DATA}")
    names = sorted(path.name for path in (ROOT / "plugin" / "skills").iterdir())
    check("as skills do Piu vão junto", sorted(path.name for path in (target / "skills").iterdir()) == names and len(names) >= 11)
    done = subprocess.run([entry["command"], *entry["args"][:-2], "-c", "import piu; print('ok')"], capture_output=True, text=True,
                          env={**hermes.environment(), **entry["env"]}, stdin=subprocess.DEVNULL, timeout=30)
    check("o comando do plugin abre o Python desta instalação", done.stdout.strip() == "ok", done.stdout + done.stderr)
    check("instalado, mas o Hermes ainda não o ligou", hermes_plugin.status() == hermes_plugin.Status(True, False, hermes_plugin.__version__))
    config = (HOME / "config.yaml").read_text(encoding="utf-8")
    write(HOME / "config.yaml", config + "plugins: {enabled: [piu]}\n")
    check("ligado no Hermes", hermes_plugin.status().enabled)

    write(target / hermes_plugin.MARK, "0.0.1\n")
    write(target / "skills" / "antiga" / "SKILL.md", "---\nname: antiga\n---\n")
    hermes_plugin.updater.write_state(settings.log_dir, hermes_plugin="0.0.1")
    check("versão nova do Piu atualiza a cópia que está no Hermes", hermes_plugin.ensure(settings) == ["default"]
          and hermes_plugin.status().version == hermes_plugin.__version__ and not (target / "skills" / "antiga").exists())
    hermes_plugin.uninstall(settings)
    check("tirar usa o comando do Hermes, que não deixa rastro na configuração, e a pasta some",
          sent("cli")[-1] == ["plugins", "remove", "piu"] and not target.exists())
    write(HOME / "config.yaml", config)

    write(target / "plugin.json", "{}")
    try:
        hermes_plugin.install(settings)
        said = ""
    except hermes_plugin.PluginError as exc:
        said = str(exc)
    check("um plugin de outra pessoa com o mesmo nome não é tocado", "não foi feito pelo Piu" in said
          and (target / "plugin.json").read_text(encoding="utf-8") == "{}", said)
    (target / "plugin.json").unlink()
    target.rmdir()
    os.environ["FAKE_HERMES_REFUSE"] = "1"
    try:
        hermes_plugin.install(settings)
        said = ""
    except hermes_plugin.PluginError as exc:
        said = str(exc)
    finally:
        del os.environ["FAKE_HERMES_REFUSE"]
    check("recusa do Hermes chega com o motivo", "recusou" in said and "Enable refused" in said and not target.exists(), said)
    try:
        hermes_plugin.install(settings_for(hermes_path=str(TMP / "nao-existe.exe")))
        said = ""
    except hermes_plugin.PluginError as exc:
        said = str(exc)
    check("sem o Hermes instalado, o plugin explica", said == hermes.NOT_FOUND, said)


def main() -> None:
    for step in (test_reading, test_conversations, test_mcps, test_chat, test_gate, test_server, test_plugin):
        print(f"\n== {step.__name__}")
        step()
    failed = [name for name, ok, _detail in results if not ok]
    print(f"\n{len(results) - len(failed)}/{len(results)} verificações passaram")
    if failed:
        print("FALHAS:\n  " + "\n  ".join(failed))
    sys.stdout.flush()
    os._exit(1 if failed else 0)


if __name__ == "__main__":
    main()
