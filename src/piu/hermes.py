"""O Hermes Agent deste computador: onde ele está, os agentes, as skills, os servidores MCP e as conversas.

Tudo aqui é leitura. O Hermes guarda a pasta dele em ``%LOCALAPPDATA%\\hermes`` (ou em ``HERMES_HOME``). O agente
``default`` mora na raiz, e cada agente criado com ``hermes profile create`` tem uma pasta igual em ``profiles``, com
memória, skills, MCPs e conversas próprias. Chaves e tokens ficam em outros arquivos, que este módulo não abre.

Quem conversa com o Hermes é ``providers/hermes.py``. Quem leva as ferramentas do Piu para ele é ``hermes_plugin.py``.
"""

from __future__ import annotations

import os
import re
import shutil
import sqlite3
import subprocess
import sys
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

import psutil
import yaml

from . import ipc
from .config import Settings

DEFAULT = "default"
_NOT_HIS = ("__PYVENV_LAUNCHER__", "PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "PIU_WINDOWLESS")
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
NOT_FOUND = "O Hermes Agent não está instalado nesta conta do Windows (o comando `hermes` não foi encontrado)."
INSTALL = "Instale o Hermes Agent (hermesagent.com) e rode `hermes setup`."
_NAME = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
_SYSTEMS = {"macos": "darwin", "windows": "win32"}  # como a skill escreve -> como o Python chama
SKIP = {".git", ".archive", ".hub", "node_modules", "__pycache__"}
SKILL_LIMIT = 400
# Conversas que a pessoa teve com o Hermes neste computador. As dos mensageiros (Telegram, WhatsApp…) têm outras
# pessoas dentro, e as dos agendamentos não são conversa: nenhuma das duas entra na lista.
OWN_SOURCES = ("local", "cli", "tui", "gui", "desktop", "acp", "webapp")
WORK = Path(os.path.expanduser("~")) / ".piu"  # as pastas em que as conversas do Piu com o Hermes trabalham
CHAT_FOLDER, TASK_FOLDER = "hermes", "hermes-tarefas"
_VARIABLE = re.compile(r"\$\{(\w+)\}")
_CONTEXT = re.compile(r"\s*<contexto-do-mascote>.*?</contexto-do-mascote>", re.S)


@dataclass(frozen=True)
class Agent:
    """Um agente do Hermes (um *profile*). ``name`` vai em ``hermes -p``."""

    name: str
    title: str = ""
    description: str = ""

    @property
    def label(self) -> str:
        return self.title or ("Padrão" if self.name == DEFAULT else self.name)


# -------------------------------------------------------------- onde ele está ----
def root() -> Path:
    """A pasta do Hermes. ``HERMES_HOME`` pode apontar para a de um agente: a raiz fica dois níveis acima."""
    chosen = os.environ.get("HERMES_HOME", "").strip()
    if chosen:
        home = Path(os.path.expandvars(os.path.expanduser(chosen)))
        return home.parent.parent if home.parent.name == "profiles" else home
    if sys.platform == "win32":
        local = os.environ.get("LOCALAPPDATA", "").strip()
        return (Path(local) if local else Path.home() / "AppData" / "Local") / "hermes"
    return Path.home() / ".hermes"


def home(agent: str = "") -> Path:
    return root() if agent in ("", DEFAULT) else root() / "profiles" / agent


def find(settings: Settings) -> str | None:
    """O executável do Hermes. O instalador o deixa numa pasta que só entra no PATH dos programas abertos depois."""
    if settings.hermes_path:
        path = os.path.expandvars(os.path.expanduser(settings.hermes_path))
        return path if os.path.isfile(path) else None
    found = shutil.which("hermes")
    if found:
        return found
    for name in ("hermes.exe", "hermes.cmd", "hermes"):
        path = root() / "bin" / name
        if path.is_file():
            return str(path)
    return None


def command(path: str, agent: str, *args: str) -> list[str]:
    """``hermes [-p agente] …``, do jeito que o Windows consegue abrir."""
    line = [path, *(["-p", agent] if agent not in ("", DEFAULT) else []), *args]
    if path.lower().endswith((".cmd", ".bat")):
        line = [os.environ.get("COMSPEC", "cmd.exe"), "/c", *line]
    return line


def environment() -> dict[str, str]:
    """O ambiente para abrir o Hermes: o do mascote, sem o que aponta para o Python e para a sessão dele."""
    return {key: value for key, value in ipc.clean_env().items() if key.upper() not in _NOT_HIS}


def stop(pid: int) -> None:
    """Encerra um Hermes que o Piu abriu e não saiu sozinho, com o que ele abriu."""
    try:
        process = psutil.Process(pid)
        for each in [*process.children(recursive=True), process]:
            each.kill()
    except psutil.Error:
        pass


# ------------------------------------------------------------------- agentes ----
def _yaml(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8-sig", errors="replace"))
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _agent(name: str, folder: Path) -> Agent:
    meta = _yaml(folder / "profile.yaml")
    return Agent(name, " ".join(str(meta.get("display_name") or "").split())[:60],
                 " ".join(str(meta.get("description") or "").split())[:200])


def agents() -> list[Agent]:
    """Os agentes que existem: o padrão primeiro, os outros pelo nome. Vazio se o Hermes nunca foi usado aqui."""
    base = root()
    if not base.is_dir():
        return []
    found = [_agent(DEFAULT, base)]
    try:
        folders = sorted(path for path in (base / "profiles").iterdir() if path.is_dir())
    except OSError:
        folders = []
    return found + [_agent(path.name, path) for path in folders if _NAME.fullmatch(path.name)]


def valid(name: str) -> str:
    """O nome de um agente que existe, ou vazio (o padrão). Um que foi apagado no Hermes volta para o padrão."""
    name = (name or "").strip()
    if name in ("", DEFAULT):
        return ""
    return name if _NAME.fullmatch(name) and home(name).is_dir() else ""


def chosen(settings: Settings) -> str:
    """O agente escolhido no Piu."""
    return valid(settings.hermes_agent)


# -------------------------------------------------------------------- skills ----
def slug(name: str) -> str:
    """O nome da skill como comando: o Hermes escreve ``/meu-relatorio`` para "Meu Relatorio"."""
    text = re.sub(r"[^\w-]", "", str(name).lower().replace(" ", "-").replace("_", "-"))
    return re.sub(r"-{2,}", "-", text).strip("-")


def _names(value) -> set[str]:
    if isinstance(value, str):
        try:  # `hermes config set` grava a lista como texto
            value = yaml.safe_load(value) if value.strip().startswith("[") else [value]
        except yaml.YAMLError:
            return set()
    return {str(item).strip() for item in value if str(item).strip()} if isinstance(value, list) else set()


def _here(platforms) -> bool:
    wanted = platforms if isinstance(platforms, list) else [platforms] if platforms else []
    return not wanted or any(sys.platform.startswith(_SYSTEMS.get(str(item).lower().strip(), str(item).lower().strip()))
                             for item in wanted)


def _skill_files(folder: Path):
    for parent, folders, files in os.walk(folder):
        if "SKILL.md" in files:
            folders[:] = []  # o que está dentro de uma skill é dela
            yield Path(parent) / "SKILL.md"
        else:
            folders[:] = sorted(name for name in folders if name not in SKIP)


def skills(agent: str = "") -> list[tuple[str, str]]:
    """(comando, descrição) das skills que o agente tem ligadas, em ordem alfabética."""
    base = home(agent)
    config = _yaml(base / "config.yaml").get("skills")
    config = config if isinstance(config, dict) else {}
    off = _names(config.get("disabled"))
    folders = [base / "skills"]
    for extra in sorted(_names(config.get("external_dirs"))):
        path = Path(os.path.expandvars(os.path.expanduser(extra)))
        folders.append(path if path.is_absolute() else base / path)
    found: dict[str, str] = {}
    for folder in folders:
        for path in _skill_files(folder):
            if len(found) >= SKILL_LIMIT:
                break
            try:
                with open(path, encoding="utf-8-sig", errors="replace") as handle:
                    head = handle.read(8000)
            except OSError:
                continue
            match = re.match(r"\s*---\r?\n(.*?)\r?\n---", head, flags=re.S)
            try:
                meta = yaml.safe_load(match.group(1)) if match else {}
            except yaml.YAMLError:
                continue
            meta = meta if isinstance(meta, dict) else {}
            name = str(meta.get("name") or path.parent.name).strip()
            key = slug(name)
            if key and key not in found and name not in off and _here(meta.get("platforms")):
                found[key] = " ".join(str(meta.get("description") or "").split())[:300]
    return sorted(found.items())


def enabled_plugins(agent: str = "") -> set[str]:
    """Os plugins que o agente tem ligados."""
    plugins = _yaml(home(agent) / "config.yaml").get("plugins")
    return _names(plugins.get("enabled")) if isinstance(plugins, dict) else set()


# ------------------------------------------------------------ servidores MCP ----
def mcp_servers(agent: str = "") -> dict[str, dict]:
    """Os servidores MCP ligados no agente. Os que entram com a conta pelo Hermes (OAuth) só funcionam nele."""
    servers = _yaml(home(agent) / "config.yaml").get("mcp_servers")
    found = {}
    for name, entry in (servers.items() if isinstance(servers, dict) else ()):
        if isinstance(entry, dict) and entry.get("enabled", True) is not False and entry.get("auth") != "oauth":
            found[str(name)] = entry
    return found


def fill(entry: dict, agent: str = "") -> dict:
    """A mesma entrada com cada ``${NOME}`` trocado pelo valor, como o Hermes faz ao abrir o servidor: a variável vem
    do ambiente ou do ``.env`` do agente. Só é chamada para um servidor que o usuário ligou no Piu."""
    values: dict[str, str] = {}
    try:
        for line in (home(agent) / ".env").read_text(encoding="utf-8-sig", errors="replace").splitlines():
            key, eq, value = line.strip().removeprefix("export ").partition("=")
            if eq and not key.startswith("#"):
                values[key.strip()] = value.strip().strip("'\"")
    except OSError:
        pass

    def full(value):
        if isinstance(value, str):
            return _VARIABLE.sub(lambda found: os.environ.get(found[1]) or values.get(found[1]) or found[0], value)
        if isinstance(value, dict):
            return {key: full(each) for key, each in value.items()}
        return [full(each) for each in value] if isinstance(value, list) else value

    return full(entry)


# ----------------------------------------------------------------- conversas ----
def _open(agent: str) -> sqlite3.Connection | None:
    path = home(agent) / "state.db"
    if not path.is_file():
        return None
    try:
        # Só leitura: o Hermes continua gravando no arquivo enquanto o Piu lê.
        connection = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True, timeout=2)
        connection.row_factory = sqlite3.Row
        return connection
    except sqlite3.Error:
        return None


def _query(agent: str, sql: str, values: tuple = ()) -> list[sqlite3.Row]:
    connection = _open(agent)
    if connection is None:
        return []
    with closing(connection):
        try:
            return connection.execute(sql, values).fetchall()
        except sqlite3.Error:  # uma versão do Hermes com outro formato: melhor sem a lista do que com erro
            return []


def _plain(content) -> str:
    """O texto de uma mensagem, sem o bloco de contexto que o Piu acrescenta. Com imagem, o conteúdo é uma lista."""
    text = str(content or "")
    if text.lstrip().startswith("[{"):
        try:
            parts = yaml.safe_load(text) if len(text) < 20000 else None
        except yaml.YAMLError:
            parts = None
        if isinstance(parts, list):
            text = "\n".join(str(part.get("text") or "") for part in parts if isinstance(part, dict))
    return _CONTEXT.sub("", text).strip()


def conversations(limit: int = 30) -> list[dict]:
    """As conversas que a pessoa teve com o Hermes neste computador, da mais recente para a mais antiga. As feitas pelo
    Piu ficam de fora: já estão entre as do mascote."""
    own = [str(WORK / name) for name in (CHAT_FOLDER, TASK_FOLDER)]
    marks = ",".join("?" * len(OWN_SOURCES))
    found = []
    for agent in agents():
        rows = _query(agent.name, f"""
            SELECT id, title, cwd, COALESCE(last_activity_at, started_at) AS updated FROM sessions
            WHERE source IN ({marks}) AND message_count > 0 AND COALESCE(archived, 0) = 0 AND COALESCE(hidden, 0) = 0
              AND LOWER(COALESCE(cwd, '')) NOT IN (LOWER(?), LOWER(?))
            ORDER BY updated DESC LIMIT ?""", (*OWN_SOURCES, *own, limit))
        for row in rows:
            title = " ".join(_plain(row["title"]).split())
            found.append({
                "id": f"hermes:{agent.name}/{row['id']}", "source": "hermes", "updated": float(row["updated"] or 0),
                "title": (title[:79] + "…") if len(title) > 80 else (title or "Conversa sem título"),
                "project": os.path.basename(str(row["cwd"] or "").rstrip("\\/")),
                "origin": "Hermes" if agent.name == DEFAULT else f"Hermes, agente {agent.label}",
                "session": str(row["id"]),
            })
    return sorted(found, key=lambda item: item["updated"], reverse=True)[:limit]


def messages(key: str, last: int = 12, query: str = "") -> list[dict] | None:
    """As últimas mensagens de uma conversa (``agente/id``), ou as que contêm ``query``. None = não existe."""
    agent, _, session = str(key).partition("/")
    if not session or (agent != DEFAULT and not _NAME.fullmatch(agent)):
        return None
    marks = ",".join("?" * len(OWN_SOURCES))
    if not _query(agent, f"SELECT 1 FROM sessions WHERE id = ? AND source IN ({marks})", (session, *OWN_SOURCES)):
        return None
    needle = query.casefold().strip()
    rows = _query(agent, """
        SELECT role, content, timestamp FROM messages
        WHERE session_id = ? AND role IN ('user', 'assistant') AND COALESCE(active, 1) = 1 AND content <> ''
        ORDER BY id DESC LIMIT ?""", (session, 2000 if needle else last * 4))
    found = []
    for row in rows:
        text = _plain(row["content"])
        if text and (not needle or needle in text.casefold()):
            found.append({"role": "Usuário" if row["role"] == "user" else "Hermes", "text": text,
                          "when": float(row["timestamp"] or 0)})
            if len(found) >= last:
                break
    return found[::-1]
