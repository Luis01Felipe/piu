"""O que está aberto agora, programas e abas do navegador, com uma identidade que não muda quando o título muda.

O título da aba de um chat é o nome da conversa aberta: quem o guardasse perderia a aba na conversa seguinte. Aqui a
identidade é o endereço do site, ou o executável do programa. O navegador só mostra o endereço da aba que está à
frente na janela dele; o das outras se aprende quando o usuário passa por elas, ou pelo título de um site conhecido.

Tudo é lido pela UI Automation, sem mouse, sem trocar de aba e sem a IA. Nada do que se lê sai deste computador.
"""

from __future__ import annotations

import os
import re
import threading
from dataclasses import dataclass, field, replace
from typing import Callable, Iterable
from urllib.parse import unquote, urlsplit

from . import finder, system, uia
from .uia import fold

BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "vivaldi.exe", "brave.exe", "opera.exe", "arc.exe"}
_HOSTED = {"applicationframehost.exe", "?"}  # a moldura de todo programa da Microsoft Store: não diz qual é
# O mesmo serviço em outros endereços.
_SAME = {"outlook.office.com": "Outlook", "outlook.office365.com": "Outlook", "outlook.live.com": "Outlook",
         "teams.live.com": "Teams", "teams.cloud.microsoft": "Teams", "discord.com": "Discord", "docs.google.com": "Google Docs"}
CHATS = ("WhatsApp", "Google Chat", "Gmail", "Outlook", "Teams", "Slack", "Telegram", "Discord", "Messenger", "Instagram",
         "LinkedIn", "Facebook")  # onde se recebe mensagem: vêm primeiro na lista de quem espera uma
_ITEMS = {"row", "listitem", "treeitem", "group", "link"}  # como as páginas de conversa mostram uma mensagem ou um contato


# ------------------------------------------------------------------ endereços ----
def site_of(address: str) -> str:
    """O site de um endereço, com o caminho e sem o que muda a cada visita. "" se não é o endereço de uma página.

    O Google Chat vive em dois endereços: os dois viram ``chat.google.com``."""
    address = (address or "").strip()
    if address.lower().startswith("file:"):
        return "arquivo:" + unquote(address.rstrip("/").rsplit("/", 1)[-1])[:120]
    if address.startswith("arquivo:"):
        return address
    if "://" not in address:
        if not re.match(r"(localhost|[\w-]+(\.[\w-]+)+)(:\d+)?(/|$)", address):
            return ""
        address = "https://" + address
    try:
        parts = urlsplit(address)
        port = parts.port
    except ValueError:
        return ""
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return ""
    host = parts.hostname.removeprefix("www.") + (f":{port}" if port else "")
    if host == "mail.google.com" and (parts.path.startswith("/chat") or parts.fragment.startswith("chat")):
        return "chat.google.com"
    return (host + parts.path.rstrip("/"))[:300]


def host_of(site: str) -> str:
    return site if site.startswith("arquivo:") else site.split("/", 1)[0]


def within(site: str, wanted: str) -> bool:
    """O endereço ``site`` é ``wanted``, ou uma página dentro dele?"""
    return bool(wanted) and (site == wanted or site.startswith(wanted.rstrip("/") + "/"))


def _names() -> dict[str, str]:
    known = {host_of(site_of(address)): name for name, address in finder._SITES.items()}
    return {**_SAME, **known}


def name_of(site: str) -> str:
    """Como se chama o site: "WhatsApp", ou o próprio endereço quando ele não é conhecido."""
    host = host_of(site)
    return _names().get(host) or host.removeprefix("arquivo:")


def site_by_title(title: str) -> str:
    """O site de uma aba que ainda não mostrou o endereço, pelo nome que alguns põem no fim do título."""
    last = fold(re.split(r"\s[-—–|]\s", clean_title(title))[-1])
    if last == "chat":
        return "chat.google.com"
    if last.startswith("e-mail de "):  # o Gmail das empresas troca a marca pelo nome delas
        return "mail.google.com"
    for host, name in _names().items():
        if last in (fold(name), f"{fold(name)} web"):
            return host
    return ""


_COUNT = re.compile(r"^\W*\((\d+)\+?\)\s*|\((\d+)\+?\)")
_BADGE = re.compile(r"(uso de memoria|memory usage|inativa|inactive|reproduzindo audio|audio playing|audio muted|"
                    r"audio desativado|suspensa|sleeping|parte do grupo|part of group)\b")
_DASH = r"\s[-–—]\s"


def clean_title(title: str) -> str:
    """O título de uma aba, sem a contagem de mensagens nem o que o navegador acrescenta."""
    title = " ".join((title or "").split())
    while (ends := list(re.finditer(_DASH, title))) and _BADGE.match(fold(title[ends[-1].end():])):
        title = title[:ends[-1].start()]
    return re.sub(r"^\W*\(\d+\+?\)\s*", "", title).strip()


def count_in(title: str) -> int | None:
    """Quantas mensagens não lidas o título diz que há. None se ele não diz."""
    found = _COUNT.search(title or "")
    return int(found.group(1) or found.group(2)) if found else None


# ------------------------------------------------------------------- mensagens ----
_NOISE = re.compile(
    r"\b\d{1,2}:\d{2}(:\d{2})?( ?[ap]\.?m\.?)?(?!\w)|\b(ha )?\d+ ?(s|seg|segundos?|m|min|minutos?|h|horas?|d|dias?|sem|semanas?)\b"
    r"( atras)?|\b\d{1,2}/\d{1,2}(/\d{2,4})?\b|\b(agora|hoje|ontem|now|today|yesterday|ativ[ao]|ausente|online|offline|disponivel|"
    r"ocupad[ao]|nao perturbe|active|away|busy|digitando|typing|gravando audio|fixad[ao]|pinned|silenciad[ao]|muted|"
    r"seg|ter|qua|qui|sex|sab|dom|segunda|terca|quarta|quinta|sexta|sabado|domingo)\b(-feira)?")
_UNREAD = re.compile(r"(?:(\d+) )?(?:novas? )?(?:mensage(?:m|ns) |messages? )?(?:nao lid[ao]s?|unread)(?: mensage(?:m|ns)| messages?)?(?: (\d+)\b)?")
_MINE = re.compile(r"^(voce|you|eu)\b|\b(voce|you)\s?:")


@dataclass(frozen=True)
class Item:
    """Uma linha da página que pode ser uma mensagem ou uma conversa da lista."""

    key: str  # o texto sem o que muda sozinho: hora, "online", "3 não lidas"
    text: str
    unread: int = 0
    row: bool = False  # uma linha de lista, e não um pedaço da conversa

    @property
    def mine(self) -> bool:
        return bool(_MINE.search(self.key))


def item_of(name: str, kind: str = "group") -> Item | None:
    plain = " ".join(_NOISE.sub(" ", fold(name)).split())  # antes de contar: o "00" de 11:00 não é uma contagem
    found = _UNREAD.search(plain)
    unread = int(found.group(1) or found.group(2) or 1) if found else 0
    key = " ".join(re.sub(r"[^\w@:]+", " ", _UNREAD.sub(" ", plain)).split())
    return Item(key, uia.shorten(name, 400), unread, kind != "group") if len(key) > 1 else None


def arrived(before: list[Item], now: list[Item], who: str = "") -> list[str]:
    """As mensagens que apareceram entre duas olhadas na mesma página, com o texto como ela o mostra.

    Conta o que está marcado como não lido. Com um nome, conta também o que essa pessoa escreveu numa conversa que está
    aberta: a fala nova entra depois da última, e a linha dela na lista troca de texto. O que o próprio usuário escreveu
    não conta, nem o que só apareceu porque ele rolou a página ou abriu outra conversa.
    """
    words = fold(who).split()

    def hers(item: Item) -> bool:
        return not item.mine and all(word in item.key for word in words)

    old, new = [i for i in before if hers(i)], [i for i in now if hers(i)]
    known: dict[str, int] = {}
    for item in old:
        known[item.key] = max(known.get(item.key, 0), item.unread)
    keys = {item.key for item in new}
    spoken = [item.key for item in old if not item.row]  # sem nada da conversa antes, ela acabou de ser aberta
    last = max((at for at, item in enumerate(new) if spoken and not item.row and item.key == spoken[-1]), default=-1)

    def head(item: Item) -> str:
        return item.key[:item.key.find(words[-1]) + len(words[-1])]

    gone = {head(item) for item in old if words and item.row and item.key not in keys}
    found: dict[str, str] = {}
    for at, item in enumerate(new):
        if item.unread > known.get(item.key, 0) or (words and item.key not in known and (
                (item.row and head(item) in gone) or (not item.row and 0 <= last < at))):
            found.setdefault(item.key, item.text)
    # A mesma mensagem aparece na linha e em cada pedaço dela: fica o texto mais completo.
    return [text for key, text in found.items() if not any(key != other and key in other for other in found)][:12]


# --------------------------------------------------------------------- lugares ----
@dataclass(frozen=True)
class Place:
    """Um programa ou uma aba que dá para escolher."""

    name: str  # "WhatsApp", "Bloco de notas"
    title: str = ""  # o que o título diz agora
    site: str = ""
    exe: str = ""
    tab: str = ""  # o título de uma aba cujo endereço ainda não se sabe
    shown: bool = True  # está à frente na janela dela
    path: str = ""  # o arquivo do programa, de onde sai o ícone

    @property
    def key(self) -> tuple[str, str, str]:
        return self.site, self.exe, self.tab


@dataclass
class Reading:
    """O que se vê de um lugar agora."""

    state: str = "closed"  # "page" = dá para ler; "hidden" = aberto, mas atrás de outra aba ou minimizado; "closed"
    items: list[Item] = field(default_factory=list)
    text: str | None = None
    count: int | None = None  # as não lidas que o título mostra
    site: str = ""  # o endereço de uma aba que só se conhecia pelo título


@dataclass
class _Look:
    """Uma janela, lida uma vez por olhada."""

    window: dict
    tabs: list[tuple[str, str, bool]] = field(default_factory=list)  # (título, site ou "", está à frente)
    sites: list[str] = field(default_factory=list)  # as páginas à mostra, a que ocupa mais espaço primeiro
    pages: list[uia.Element] = field(default_factory=list)
    elements: list[uia.Element] = field(default_factory=list)


_described: dict[str, str] = {}


def program_name(window: dict, path: str = "") -> str:
    """O nome do programa como o Windows o mostra: "Microsoft Excel"."""
    exe = window["process"]
    if exe.lower() == "explorer.exe":
        return "Explorador de Arquivos"
    if path not in _described:
        name = ""
        try:
            import win32api

            for lang, page in win32api.GetFileVersionInfo(path, r"\VarFileInfo\Translation")[:1]:
                name = str(win32api.GetFileVersionInfo(path, rf"\StringFileInfo\{lang:04x}{page:04x}\FileDescription") or "")
        except Exception:  # noqa: BLE001 - sem versão no arquivo, ou sem acesso a ele: vale o nome do executável
            pass
        _described[path] = " ".join(name.split())[:40]
    return _described[path] or re.sub(r"\.exe$", "", exe, flags=re.I).capitalize()


def _path(pid: int) -> str:
    import psutil

    try:
        return psutil.Process(pid).exe()
    except (psutil.Error, OSError):
        return ""


class Eyes:
    """Olha as janelas abertas. ``glance`` começa uma olhada: até a próxima, cada janela é lida uma vez só."""

    def __init__(self, windows: Callable[[], list[dict]] = system.list_windows,
                 elements: Callable[..., list[uia.Element]] = uia.elements,
                 text: Callable[..., str | None] = uia.text_of) -> None:
        self._windows, self._elements, self._text = windows, elements, text
        self._learned: dict[tuple, str] = {}  # (janela, aba) -> site, do que já esteve à frente
        self._open: list[dict] | None = None
        self._looks: dict[int, _Look] = {}
        self.lock = threading.RLock()

    def glance(self) -> None:
        with self.lock:
            self._open, self._looks = None, {}

    def now(self, pages: bool = False) -> list[Place]:
        """O que está aberto neste instante."""
        with self.lock:
            self.glance()
            return self.places(pages)

    def windows(self) -> list[dict]:
        if self._open is None:
            self._open = [w for w in self._windows() if w.get("pid") != os.getpid()]
        return self._open

    # ---------------------------------------------------------------- uma janela
    def look(self, window: dict) -> _Look:
        hwnd = window["hwnd"]
        if hwnd not in self._looks:
            try:
                found = self._elements(hwnd, visible_only=False, timeout=8)
            except uia.UiaError:
                found = []
            self._looks[hwnd] = self._browser(window, found) if window["process"].lower() in BROWSERS else _Look(
                window, elements=found)
        return self._looks[hwnd]

    def _browser(self, window: dict, found: list[uia.Element]) -> _Look:
        pages = [e for e in found if e.kind == "document" and e.visible and site_of(e.value)]
        pages.sort(key=lambda e: -(e.rect[2] * e.rect[3]))
        sites = list(dict.fromkeys(site_of(e.value) for e in pages))
        if len(pages) > 1:  # uma página que é só a moldura de outra: o lugar é o que está dentro
            outer, host = pages[0], host_of(sites[0])
            inner: dict[str, int] = {}
            for e in pages[1:]:
                name = host_of(site_of(e.value))
                if name != host:
                    inner[name] = inner.get(name, 0) + e.rect[2] * e.rect[3]
            best = max(inner, key=inner.get, default="")
            if best and inner[best] > outer.rect[2] * outer.rect[3] / 2:
                sites.sort(key=lambda site: host_of(site) != best)
        tabs = [e for e in found if e.kind == "tab" and e.name and not any(_inside(e, page) for page in pages)]
        if any(e.automation_id.startswith("tab-") for e in tabs):  # o Vivaldi é ele mesmo uma página, com guias próprias
            tabs = [e for e in tabs if e.automation_id.startswith("tab-")]
        look = _Look(window, sites=sites, pages=pages, elements=found)
        chosen = [e for e in tabs if "selecionad" in e.state]
        front = chosen[0] if len(chosen) == 1 else None
        for e in tabs:
            mark = (window["hwnd"], e.automation_id or e.runtime_id)
            if e is front and sites:
                self._learned[mark] = sites[0]
            look.tabs.append((" ".join(e.name.split()), self._learned.get(mark) or site_by_title(e.name), e is front))
        if sites and front is None:  # abas que não dizem qual está à frente: vale o título da janela
            look.tabs.append((_page_title(window["title"]), sites[0], True))
        return look

    def _browsers(self) -> Iterable[_Look]:
        for window in self.windows():
            if window["process"].lower() in BROWSERS:
                yield _Look(window) if window["minimized"] else self.look(window)

    # ------------------------------------------------------------------ a lista
    def places(self, pages: bool = False) -> list[Place]:
        """O que está aberto, na ordem das janelas. ``pages``: cada página é um lugar, e não só cada site."""
        found: dict[tuple, Place] = {}
        for window in self.windows():
            exe = window["process"].lower()
            if exe in BROWSERS:
                for place in self._tabs(window, pages):
                    known = found.get(place.key)
                    if known is None or place.shown and not known.shown:
                        found[place.key] = place
                continue
            title = " ".join(window["title"].split())
            if exe in _HOSTED:
                place = Place(title, tab=title, shown=not window["minimized"])
            else:
                path = _path(window["pid"])
                place = Place(program_name(window, path), title, exe=exe, shown=not window["minimized"], path=path)
            found.setdefault(place.key, place)
        return list(found.values())

    def _tabs(self, window: dict, pages: bool) -> list[Place]:
        look = _Look(window) if window["minimized"] else self.look(window)
        rows = look.tabs or [(_page_title(window["title"]), site_by_title(_page_title(window["title"])), False)]
        out = []
        for title, site, front in rows:
            plain = clean_title(title)
            if site:
                site = site if pages else host_of(site)
                out.append(Place(name_of(site), plain, site=site, shown=front))
            elif plain and not re.match(r"(nova (guia|aba)|new tab|pagina inicial|start page)$", fold(plain)):
                out.append(Place(plain, "", tab=plain, shown=front))
        return out

    def named(self, name: str, pages: bool = False) -> Place | None:
        """O lugar de que se fala: um endereço, o nome de um site ou programa aberto, ou o que está no título dele."""
        if site_of(name):
            site = site_of(name)
            return Place(name_of(site), site=site if pages else host_of(site), shown=False)
        words = fold(name).split()
        if not words:
            return None

        def rank(place: Place) -> int:
            if fold(place.name) == " ".join(words):
                return 0
            if all(word in fold(place.name) for word in words):
                return 1
            return 2 if all(word in fold(f"{place.name} {place.title}") for word in words) else 9

        best = min(self.now(pages), key=rank, default=None)
        return best if best and rank(best) < 9 else None

    # ---------------------------------------------------------------- um lugar
    def read(self, site: str = "", exe: str = "", tab: str = "", text: bool = False) -> Reading:
        """O que se vê agora do site, do programa ou da aba. ``text``: também o texto inteiro, para comparar."""
        with self.lock:
            return self._program(exe.lower(), text) if exe and not site else self._page(site, tab, text)

    def _page(self, site: str, tab: str, text: bool) -> Reading:
        got, counts, wanted = Reading(), [], fold(clean_title(tab))
        for look in self._browsers():
            rows = look.tabs or [(_page_title(look.window["title"]), site_by_title(look.window["title"]), False)]
            if not site:  # só se conhece o título: quando ela estiver à frente, o endereço aparece
                mine = [row for row in rows if fold(clean_title(row[0])) == wanted]
                for _title, address, front in mine:
                    if address:
                        return replace(self._page(address if "/" not in address or text else host_of(address), "", text),
                                       site=address)
                if mine:
                    got.state = "hidden" if got.state == "closed" else got.state
                    counts += [count_in(row[0]) for row in mine]
                continue
            mine = [row for row in rows if within(row[1], site)]
            counts += [count_in(row[0]) for row in mine]
            if any(within(address, site) for address in look.sites):
                self._add(got, look, text, [p for p in look.pages if within(site_of(p.value), site)])
            elif mine and got.state == "closed":
                got.state = "hidden"
        known = [count for count in counts if count is not None]
        got.count = sum(known) if known else (0 if got.state != "closed" else None)
        return got

    def _program(self, exe: str, text: bool) -> Reading:
        got, counts = Reading(), []
        for window in sorted(self.windows(), key=lambda w: w["hwnd"]):  # a ordem não muda quando o usuário troca de janela
            if window["process"].lower() != exe:
                continue
            counts.append(count_in(window["title"]) or 0)
            if window["minimized"]:
                got.state = "hidden" if got.state == "closed" else got.state
            else:
                self._add(got, self.look(window), text, [])
        got.count = sum(counts) if counts else None
        return got

    def _add(self, got: Reading, look: _Look, text: bool, pages: list[uia.Element]) -> None:
        got.state = "page"
        inside = [e for e in look.elements if e.kind in _ITEMS and e.name]
        got.items += [item for item in (item_of(e.name, e.kind) for e in inside) if item]
        if text:
            parts = [self._text(page, limit=60_000) or "" for page in pages[:3]]
            if not any(part.strip() for part in parts):
                big = sorted((e for e in look.elements if e.kind == "document" or (e.kind == "edit" and e.rect[3] > 120)),
                             key=lambda e: -(e.rect[2] * e.rect[3]))
                parts = [self._text(e, limit=60_000) or "" for e in big[:1]]
            if len("".join(parts).strip()) < 60:  # um programa sem página: o que está escrito nos elementos dele
                parts += [e.name for e in look.elements if e.name and e.kind != "tab"]
            got.text = "\n".join(filter(None, [got.text, *(part.replace("\ufffc", " ") for part in parts)]))


def _inside(e: uia.Element, page: uia.Element) -> bool:
    x, y = e.center
    left, top, width, height = page.rect
    return e.rect[2] > 0 and left <= x < left + width and top <= y < top + height


def _page_title(title: str) -> str:
    """O título da página, sem o nome do navegador no fim."""
    return re.split(r"\s[-—–]\s(?=[^-—–]*$)", " ".join(title.split()))[0]
