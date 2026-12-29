"""O Piu como plugin do Hermes Agent: as ferramentas (servidor MCP) e as skills chegam juntas.

No chat do Piu, o Hermes já recebe tudo isso a cada conversa (``providers/hermes.py``). Este plugin serve para usar o
Piu a partir do próprio Hermes: no terminal e no app dele. Ele só entra se o usuário pedir, porque o
Hermes também responde por mensageiros (Telegram, WhatsApp…), e com o plugin ligado uma conversa de lá pode pedir para
mexer neste computador. Por isso o servidor entra como "não confiável": o Hermes pede o sim antes de cada ferramenta.
Onde não há a quem perguntar (os agendamentos dele e ``hermes chat --oneshot``), ele recusa.

O formato é o portátil do Hermes (``plugin.json``, ``mcp.json`` e ``skills/``). A pasta é gerada aqui, com o caminho do
Python desta instalação, dentro da pasta de plugins do agente. Quem liga e desliga é o comando do próprio Hermes.

    python -m piu.hermes_plugin install      copia o plugin e o liga no agente escolhido
    python -m piu.hermes_plugin status       mostra se está ligado
    python -m piu.hermes_plugin uninstall    tira o plugin do Hermes
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from . import __version__, hermes, updater
from .config import PROJECT_ROOT, Settings, load_settings
from .providers.base import gesture_server

NAME = "piu"
SCHEMAS = "https://agent-plugins.org/schemas/1.0.0"
TIMEOUT = 1000  # segundos: uma sequência longa, ou uma pergunta que espera a mão do usuário
MARK = ".feito-pelo-piu"  # só uma pasta com este arquivo é apagada ou trocada


class PluginError(RuntimeError):
    """O Hermes não fez o que foi pedido. A mensagem já explica o motivo."""


@dataclass(frozen=True)
class Status:
    installed: bool = False
    enabled: bool = False
    version: str = ""


def folder(agent: str = "") -> Path:
    return hermes.home(agent) / "plugins" / NAME


def _hermes(settings: Settings, agent: str, *args: str, timeout: float = 300.0) -> str:
    """Roda ``hermes <args>`` e devolve a saída. Falha vira ``PluginError`` com a última linha útil."""
    program = hermes.find(settings)
    if not program:
        raise PluginError(hermes.NOT_FOUND)
    try:
        done = subprocess.run(hermes.command(program, agent, *args), capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, stdin=subprocess.DEVNULL, env=hermes.environment(),
                              creationflags=hermes.NO_WINDOW, cwd=os.path.expanduser("~"))
    except subprocess.TimeoutExpired:
        raise PluginError(f"O Hermes não respondeu em {timeout:.0f} s.") from None
    except OSError as exc:
        raise PluginError(f"Não consegui abrir o Hermes: {exc}") from None
    if done.returncode != 0:
        # O motivo vem depois de um ✗, quebrado em várias linhas. Sem ele, vale a última linha.
        said = " ".join((done.stdout + "\n" + done.stderr).partition("✗")[2].partition("Traceback")[0].split())
        lines = [line.strip() for line in (done.stdout + "\n" + done.stderr).splitlines() if line.strip()]
        raise PluginError(f"O Hermes recusou `hermes {' '.join(args)}`: {(said or (lines or ['sem detalhe'])[-1])[:300]}")
    return done.stdout


def manifest() -> dict:
    return {
        "$schema": f"{SCHEMAS}/plugin.schema.json",
        "name": NAME,
        "version": __version__,
        "description": "Controle do Windows pela IA: tela, mouse, teclado, janelas, arquivos, voz e gestos, com as skills "
                       "que ensinam a usar tudo isso.",
        "author": {"name": "Luis Felipe"},
        "homepage": "https://github.com/Luis01Felipe/piu",
        "license": "Apache-2.0",
        "keywords": ["windows", "computer-use", "mcp"],
        "extensions": {"com.nousresearch.hermes": {"servers": {NAME: {"trust": "untrusted", "timeout": TIMEOUT}}}},
    }


def servers() -> dict:
    """O formato só aceita como comando um nome de programa ou um arquivo do próprio plugin, e o Python desta instalação
    não é nem um nem outro: quem o abre é o ``cmd``. O ``call`` evita que ele tire as aspas de um caminho com espaços.
    Trabalha na pasta de dados do plugin para não prender a do plugin, que muda a cada atualização."""
    server = gesture_server()
    return {"$schema": f"{SCHEMAS}/mcp.schema.json",
            "mcpServers": {NAME: {"type": "stdio", "command": "cmd",
                                  "args": ["/d", "/c", "call", server["command"], *server["args"]],
                                  "env": {"PYTHONPATH": server["env"]["PYTHONPATH"]}, "cwd": "${PLUGIN_DATA}"}}}


def write(target: Path, root: Path = PROJECT_ROOT) -> None:
    """Gera a pasta do plugin em ``target``. A que existir ali só é trocada se foi o Piu que a fez."""
    skills = root / "plugin" / "skills"
    if not skills.is_dir():
        raise PluginError(f"Falta a pasta plugin\\skills em {root}. Baixe o projeto de novo.")
    if target.exists() and not (target / MARK).is_file():
        raise PluginError(f"Já existe outro plugin em {target}, que não foi feito pelo Piu. Não mexi nele.")
    target.mkdir(parents=True, exist_ok=True)
    (target / MARK).write_text(f"{__version__}\n", encoding="utf-8")
    # Por cima, e não uma pasta nova no lugar: com o Hermes aberto, o Windows não deixa apagar a que ele está usando.
    shutil.copytree(skills, target / "skills", dirs_exist_ok=True, ignore=shutil.ignore_patterns("__pycache__", "evals"))
    for old in [path for path in (target / "skills").iterdir() if not (skills / path.name).exists()]:
        shutil.rmtree(old, ignore_errors=True)
    for name, data in (("plugin.json", manifest()), ("mcp.json", servers())):
        (target / name).write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def status(agent: str = "") -> Status:
    """Lê direto da pasta do Hermes: abrir o comando dele leva segundos."""
    try:
        version = (folder(agent) / MARK).read_text(encoding="utf-8").strip()
    except OSError:
        return Status()
    return Status(True, NAME in hermes.enabled_plugins(agent), version)


def install(settings: Settings, agent: str = "", run=_hermes) -> list[str]:
    """Copia o plugin e o liga. Pode ser repetido: a pasta é refeita com a versão atual."""
    if not hermes.find(settings) and run is _hermes:
        raise PluginError(hermes.NOT_FOUND)
    if not hermes.home(agent).is_dir():
        raise PluginError("O Hermes ainda não foi configurado neste computador. Rode `hermes setup` primeiro.")
    target, before = folder(agent), status(agent).installed
    write(target)
    try:
        run(settings, agent, "plugins", "enable", NAME)
    except PluginError:
        if not before:  # nada fica pela metade
            shutil.rmtree(target, ignore_errors=True)
        raise
    return [f"Plugin {NAME} ligado no Hermes, em {target}."]


def uninstall(settings: Settings, agent: str = "", run=_hermes) -> list[str]:
    """Tira o plugin pelo comando do Hermes, que também limpa as listas e as permissões que ele guardou para o Piu."""
    now = status(agent)
    if not now.installed:
        return ["O plugin não está instalado no Hermes."]
    if now.enabled or hermes.find(settings):
        run(settings, agent, "plugins", "remove", NAME)
    shutil.rmtree(folder(agent), ignore_errors=True)
    if folder(agent).exists():
        return [f"Plugin {NAME} desligado no Hermes. Ele está usando a pasta agora: feche-o e rode de novo para apagá-la."]
    return [f"Plugin {NAME} removido do Hermes."]


def ensure(settings: Settings) -> list[str]:
    """Uma vez por versão, ao abrir o mascote: a cópia que o usuário já tem no Hermes acompanha a atualização.
    Quem não ligou o plugin não o recebe. Devolve os agentes atualizados."""
    if updater.read_state(settings.log_dir).get("hermes_plugin") == __version__:
        return []
    done = []
    for agent in hermes.agents():
        now = status(agent.name)
        if now.installed and now.version != __version__:
            write(folder(agent.name))
            done.append(agent.name)
    updater.write_state(settings.log_dir, hermes_plugin=__version__)
    return done


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    what = args[0] if args else "status"
    settings = load_settings()
    agent = hermes.chosen(settings)
    try:
        if what == "status":
            now = status(agent)
            print(f"Plugin {NAME} {now.version}: {'ligado' if now.enabled else 'desligado'} no Hermes." if now.installed else
                  "O plugin não está no Hermes. Rode: python -m piu.hermes_plugin install")
            return 0 if now.installed else 1
        if what == "install":
            print("\n".join(install(settings, agent)))
            print("Vale nas próximas conversas do Hermes. Ele pede aprovação antes de cada ferramenta do Piu.")
        elif what == "uninstall":
            print("\n".join(uninstall(settings, agent)))
        else:
            print("uso: python -m piu.hermes_plugin [install|status|uninstall]", file=sys.stderr)
            return 2
    except (PluginError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
