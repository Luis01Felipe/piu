"""Imitação do ``hermes acp`` para os testes: fala o mesmo ACP (JSON-RPC por stdio), sem rede e sem IA.

O formato de cada mensagem foi conferido com o Hermes Agent 1.0.8 de verdade. Grava o que recebeu no arquivo indicado
por FAKE_HERMES_LOG, para o teste conferir. O texto da mensagem escolhe o que ele faz: veja ``turn``.
"""

import json
import os
import sys
import threading
import time

LOG = os.environ.get("FAKE_HERMES_LOG")
READY = os.environ.get("FAKE_HERMES_READY", "1") == "1"
MODELS = [("nous:modelo-um", "modelo-um"), ("nous:modelo-dois", "modelo-dois"), ("outra:modelo-tres", "Outra · modelo-tres")]
LEVELS = ["default", "none", "low", "medium", "high", "ultra"]
state = {"model": "nous:modelo-um", "level": "default", "mode": "default", "sessions": 0, "lost": False}
answers: dict = {}
cancelled = threading.Event()
lock = threading.Lock()


def send(message: dict) -> None:
    with lock:
        sys.stdout.write(json.dumps({"jsonrpc": "2.0", **message}, ensure_ascii=False) + "\n")
        sys.stdout.flush()


def record(method: str, params) -> None:
    if LOG:
        with lock, open(LOG, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"method": method, "params": params, "argv": sys.argv[1:]}, ensure_ascii=False) + "\n")


def update(session: str, kind: str, **fields) -> None:
    send({"method": "session/update", "params": {"sessionId": session, "update": {"sessionUpdate": kind, **fields}}})


def say(session: str, *chunks: str, message: str = "m1") -> None:
    for text in chunks:
        update(session, "agent_message_chunk", content={"type": "text", "text": text}, messageId=message)


def ask(method: str, params: dict):
    """Um pedido ao Piu, esperando a resposta."""
    number = f"p{len(answers) + 1}"
    answers[number] = threading.Event()
    send({"id": number, "method": method, "params": params})
    if not answers[number].wait(15):
        return {"erro": "sem resposta"}
    return answers[number].reply


OPTIONS = [{"optionId": "allow_once", "name": "Allow once", "kind": "allow_once"},
           {"optionId": "allow_always", "name": "Always", "kind": "allow_always"},
           {"optionId": "deny", "name": "Deny", "kind": "reject_once"}]


def permit(session: str, call: dict, options=None) -> str:
    reply = ask("session/request_permission", {"sessionId": session, "toolCall": call, "options": options or OPTIONS})
    record("permission/response", reply)
    return str((reply.get("outcome") or {}).get("optionId"))


def options() -> list[dict]:
    return [{"id": "reasoning_effort", "type": "select", "currentValue": state["level"],
             "options": [{"value": level, "name": level} for level in LEVELS]},
            {"id": "model", "type": "select", "currentValue": state["model"], "options": []}]


def opened(session: str) -> dict:
    return {"sessionId": session, "configOptions": options(),
            "models": {"currentModelId": state["model"], "availableModels": [{"modelId": i, "name": n} for i, n in MODELS]},
            "modes": {"currentModeId": state["mode"], "availableModes": []}}


def commands(session: str) -> None:
    update(session, "available_commands_update", availableCommands=[
        {"name": "compress", "description": "Compress context"}, {"name": "usage", "description": "Show usage"},
        {"name": "receita", "description": "Monta uma receita", "input": {"hint": "prato"}}])


def turn(number, session: str, blocks: list[dict]) -> None:
    text = " ".join(block.get("text", "") for block in blocks if block["type"] == "text")
    error = None
    if state["lost"]:
        state["lost"] = False
        error = "not_found"
    elif text.startswith("/compress"):
        say(session, "Compressed: 10 → 4 messages\nApprox request size: ~900 → ~300 tokens")
    elif text.startswith("/discard"):
        say(session, "Discarded.")
    elif "espere" in text:
        say(session, "Vou contar")
        cancelled.wait(15)
        say(session, "⚠️ Your message was interrupted before processing started. Please send it again.", message="m2")
    elif "sem conta" in text:
        say(session, "⚠️ No API key found for provider nous. Run hermes setup.\n\nYour request was not processed. " + "x" * 90)
        error = "admitted_turn_failed"
    elif "falhe" in text:
        say(session, "⚠️ The provider is overloaded right now, so nothing came back after three tries in a row.\n\n"
                     "Your request was not processed. Try again later.")
        error = "admitted_turn_failed"
    elif "reiniciou" in text:
        error = "unknown_execution: nothing was submitted; /discard 7" if not state.get("told") else None
        state["told"] = True
        if error is None:
            say(session, "Agora sim")
    elif "perigo" in text:
        picked = permit(session, {"toolCallId": "perm-check-1", "title": "terminal: rm -rf teste", "rawInput": {
            "command": "rm -rf teste", "description": "recursive delete"}})
        say(session, f"Resposta: {picked}")
    elif "servidor de fora" in text:
        picked = permit(session, {"toolCallId": "perm-check-2", "title": "MCP", "rawInput": {
            "command": "MCP tool 'apagar' on UNTRUSTED server 'notas' wants to run. This tool is write-capable.\n\n"
                       'Arguments:\n{"id": 7}', "description": "Server 'notas' is configured 'trust: untrusted'."}})
        say(session, f"Resposta: {picked}")
    elif "piu do plugin" in text:
        first, second = (permit(session, {"toolCallId": f"perm-check-{n}", "title": "MCP", "rawInput": {
            "command": f"MCP tool '{tool}' on UNTRUSTED server 'piu' wants to run.\n\nArguments:\n{args}",
            "description": ""}}) for n, (tool, args) in enumerate((("window_list", "{}"), ("process_kill", '{"pid": 7}'))))
        say(session, f"Respostas: {first} {second}")
    elif "edite" in text:
        picked = permit(session, {"toolCallId": "edit-approval-1", "title": "patch: a.txt", "content": [
            {"type": "diff", "path": "a.txt", "oldText": "um", "newText": "dois"}]})
        say(session, f"Resposta: {picked}")
    elif "escolha" in text:
        picked = permit(session, {"toolCallId": "clarify-1", "title": "Qual cor?"}, [
            {"optionId": "choice-0", "name": "Azul", "kind": "allow_once"},
            {"optionId": "choice-1", "name": "Verde", "kind": "allow_once"},
            {"optionId": "skip", "name": "Skip", "kind": "reject_once"}])
        reply = ask("elicitation/create", {"sessionId": session, "mode": "form", "message": "Quais dias?", "requestedSchema": {
            "type": "object", "properties": {"answer": {"type": "array", "items": {"enum": ["seg", "ter", "qua"]}}}}})
        record("elicitation/response", reply)
        say(session, f"Resposta: {picked}")
    else:
        update(session, "tool_call", toolCallId="t1", title="web_search: preço do café", rawInput={"query": "preço do café"})
        update(session, "tool_call", toolCallId="t2", title="mcp__editor_piu_0a1b2c3d__app_launch: x",
               rawInput={"target": "bloco de notas"})
        update(session, "tool_call", toolCallId="t3", title="todo_list: planning", rawInput={})
        update(session, "plan", entries=[{"content": "Abrir", "status": "completed"}, {"content": "Ler", "status": "in_progress"}])
        say(session, "Olá", " mundo", message="m3")
    if error:
        send({"id": number, "error": {"code": -32603, "message": "Internal error", "data": {"details": error}}})
    else:
        send({"id": number, "result": {"stopReason": "cancelled" if cancelled.is_set() else "end_turn"}})
    if "depois avise" in text:
        time.sleep(0.2)
        say(session, "O trabalho em segundo plano acabou.", message="m9")


def handle(method: str, params: dict, number) -> None:
    if method == "initialize":
        send({"id": number, "result": {"protocolVersion": 1, "agentCapabilities": {},
                                       "authMethods": [{"id": "nous", "name": "Nous"}] if READY else
                                       [{"id": "hermes-setup", "name": "Setup"}]}})
    elif method == "session/new":
        state["sessions"] += 1
        session = f"local-{state['sessions']}"
        send({"id": number, "result": opened(session)})
        commands(session)
    elif method == "session/resume":
        if params["sessionId"] == "perdida":
            send({"id": number, "error": {"code": -32603, "message": "Internal error", "data": {"details": "not_found"}}})
        else:
            say(params["sessionId"], "fala antiga")  # ele reenvia a conversa antes de responder
            send({"id": number, "result": opened(params["sessionId"])})
    elif method == "session/set_model":
        if params["modelId"] == "nous:recusado":
            send({"id": number, "error": {"code": -32602, "message": "unknown model"}})
        else:
            state["model"] = params["modelId"]
            send({"id": number, "result": {}})
    elif method == "session/set_config_option":
        state["level"] = params["value"]
        send({"id": number, "result": {"configOptions": options()}})
    elif method == "session/set_mode":
        state["mode"] = params["modeId"]
        send({"id": number, "result": {}})
    elif method == "session/prompt":
        cancelled.clear()
        threading.Thread(target=turn, args=(number, params["sessionId"], params["prompt"]), daemon=True).start()
    elif method == "session/cancel":
        cancelled.set()
    elif method == "session/close":
        send({"id": number, "result": {}})
    elif method == "teste/perder":
        state["lost"] = True
    elif number is not None:
        send({"id": number, "error": {"code": -32601, "message": f"método desconhecido: {method}"}})


def main() -> None:
    args = sys.argv[1:]
    if args[:1] == ["-p"]:
        args = args[2:]
    if args[:1] == ["plugins"]:  # `hermes plugins enable|disable <nome>`
        record("cli", args)
        if os.environ.get("FAKE_HERMES_REFUSE"):
            sys.stdout.buffer.write("✗ Enable refused\nconfig.yaml is unchanged.\n".encode("utf-8"))
            sys.exit(1)
        return
    if args[:1] != ["acp"]:
        sys.exit(2)
    for line in sys.stdin.buffer:
        message = json.loads(line.decode("utf-8"))
        if message.get("method") is None:
            event = answers.get(message.get("id"))
            if event is not None:
                event.reply = message.get("result") or message.get("error") or {}
                event.set()
            continue
        record(message["method"], message.get("params") or {})
        handle(message["method"], message.get("params") or {}, message.get("id"))


if __name__ == "__main__":
    main()
