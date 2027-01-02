"""The accounts a member gives as their own, on GitHub and on the networks: which one a message gives, what
somebody asks about theirs, and what stays of one that is seen again.

A league may keep a card for each member, with at most one account of each site, of what the member THEMSELVES
typed. This is the rule of that card. What is not read here is not kept: a doubt is silence::

    from cogno_praxis.league import member_accounts

    words = member_accounts.AccountWords(
        own_account="example-league", examples=("your-login",), own_words=("orion",), greeted=("orion",))
    said = member_accounts.given("Meu GitHub é github.com/ana-example", words=words, ours={})
    said.accounts       # (Given(site="github", strength="said"),), and its account is "ana-example"
    said.whole          # True: the message says nothing else
    member_accounts.merged({}, said.accounts[0], day="2031-03-02", how=member_accounts.PRIVATE,
                           may_keep=lambda site: True)
    # {"account": "ana-example", "strength": "said", "how": "private", "first": "2031-03-02", "last": ...}

* :class:`AccountWords` is what is of ONE community. It has no default, and it is checked when it is built.
* :func:`account_in` reads the account off the address of ONE person's page; :func:`address` writes it back,
  and :func:`is_account` says whether a text has the form of one.
* :func:`given` reads a message: the accounts its writer gives as their own.
* :func:`asks` reads what somebody asks about their own accounts.
* :func:`merged` says what stays when an account is seen again. WHO may have an account of a site kept is a
  decision of the company, by age or by anything else, and ``merged`` asks it: ``may_keep``.

An account is a person's. It is in no ``repr`` and in no exception, and nothing is logged. Nothing here opens
an address. The words are Portuguese, English and Spanish.

Stored forms, which do not change: the keys of :data:`SITES`, :data:`STRENGTHS` and :data:`WAYS`, the account
as :func:`is_account` takes it, and the fields of what :func:`merged` answers.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass, field
from typing import Any, NamedTuple, Optional

from cogno_praxis.league import profile_badge as github
from cogno_praxis.league._words import either, folded
from cogno_praxis.league.networks import NETWORKS, filler, flat, handle_of, names_in, network_of
from cogno_praxis.league.scan import find_tokens
from cogno_praxis.textfold import fold

__all__ = [
    "AccountWords", "GITHUB", "SITES",
    "STRENGTHS", "SENT", "SAID", "READ", "WAYS", "ENTRY", "PRIVATE", "ROOM", "BADGE", "PAST",
    "is_account", "account_in", "address", "Given", "Said", "given",
    "LIST", "FORGET", "ALL", "Asks", "asks", "merged",
]

GITHUB = "github"
#: The sites of a card, in the order they are told, each with its name.
SITES: "dict[str, str]" = {GITHUB: "GitHub", **{key: net.name for key, net in NETWORKS.items()}}

#: How sure it is that the account is the person's, the weakest first: they sent it and did not say whose it
#: is; they said that it is theirs; their hero code was read on the page itself.
STRENGTHS = SENT, SAID, READ = ("sent", "said", "read")
#: The door an account came in by: the form of the entry, what they typed in private or in a room, the badge
#: of a public profile, and the messages of the days before there was a card.
WAYS = ENTRY, PRIVATE, ROOM, BADGE, PAST = ("entry", "private", "room", "badge", "past")


# ── an account and the address of its page ───────────────────────────────────────────────────────────

#: An account of each network as it is kept: small letters, and no room for a sentence beyond what the site
#: itself gives. LinkedIn alone writes a person's name with its accents.
_FORM = {key: re.compile(rf"\A{form}\Z") for key, form in {
    "youtube": r"[a-z0-9._-]{3,30}", "medium": r"[a-z0-9._-]{2,50}",
    "linkedin": r"[a-z0-9\u00e0-\u00ff-]{3,100}", "x": r"[a-z0-9_]{1,15}", "facebook": r"[a-z0-9]{5,50}",
    "instagram": r"[a-z0-9._]{1,30}", "tiktok": r"[a-z0-9._]{2,24}"}.items()}
#: First segments that are pages of the site, where a person's page has nothing to tell it apart.
_PAGES: "dict[str, frozenset[str]]" = {
    "x": frozenset({
        "about", "account", "bookmarks", "communities", "compose", "download", "explore", "hashtag", "home",
        "i", "intent", "jobs", "lists", "login", "logout", "messages", "notifications", "premium", "privacy",
        "search", "settings", "share", "signup", "tos"}),
    "facebook": frozenset({
        "about", "bookmarks", "business", "checkpoint", "dialog", "events", "friends", "fundraisers",
        "gaming", "groups", "hashtag", "homephp", "legal", "login", "loginphp", "marketplace", "media",
        "memories", "messages", "notifications", "pages", "people", "permalink", "photo", "photos", "plugins",
        "policies", "posts", "privacy", "profile", "public", "recover", "reels", "saved", "search",
        "settings", "share", "sharer", "stories", "story", "terms", "video", "videos", "watch"}),
    "instagram": frozenset({
        "about", "accounts", "api", "challenge", "developer", "direct", "directory", "emails", "explore",
        "graphql", "legal", "lite", "oauth", "p", "press", "privacy", "reel", "reels", "session", "share",
        "stories", "terms", "topics", "tv", "web"})}
#: What may follow a person's page in its address. LinkedIn has many, and all of them are of the same person.
_TABS = {"youtube": {"about", "community", "featured", "playlists", "shorts", "streams", "videos"},
         "medium": {"about", "followers", "following", "lists"},
         "x": {"articles", "highlights", "likes", "media", "with_replies"}, "instagram": {"reels", "tagged"}}


def is_account(site: str, account: object) -> bool:
    """Whether ``account`` has the form of an account of ``site``, as it is kept. The form only."""
    if not isinstance(account, str):
        return False
    if site == GITHUB:
        return github.login_form(account) and account == account.lower()
    form = _FORM.get(site)
    return form is not None and form.match(account) is not None


def account_in(link: str, *, words: "AccountWords") -> "Optional[tuple[str, str]]":
    """``(site, account)`` of the address of ONE person's page, or ``None``: a video, a post, a comment, a
    repository, a company, a short address and a page of the site itself say nothing about whose account it
    is. Neither do the league's own account on GitHub and the one of an example."""
    key, host, path, _ = network_of(link)
    if not key:
        got = github.asked(link, own_account=words.own_account)
        return ((GITHUB, got.login) if got is not None and got.alone and got.shape is github.Shape.CLAIM
                and got.login not in words.examples else None)
    page, tabs = link, []
    if key == "linkedin":
        if path[:1] != ["in"]:
            return None
        page = f"{host}/{'/'.join(path[:2])}"
    elif key != "facebook":
        cut = 0 if key == "medium" and not (path and path[0].startswith("@")) else 1
        page, tabs = f"{host}/{'/'.join(path[:cut])}", path[cut:]
    if tabs and (len(tabs) > 1 or tabs[0].lower() not in _TABS.get(key, ())):
        return None
    account = handle_of(key, page)
    if account in _PAGES.get(key, ()) or account in words.examples or not is_account(key, account):
        return None
    return key, account


#: The address of a person's page on each site, up to the account.
_ADDRESS = {GITHUB: "github.com/", "youtube": "youtube.com/@", "medium": "medium.com/@",
            "linkedin": "linkedin.com/in/", "x": "x.com/", "facebook": "facebook.com/",
            "instagram": "instagram.com/", "tiktok": "tiktok.com/@"}


def address(site: str, account: str) -> str:
    """The address of an account, as a person types it."""
    if site == "facebook" and account.isdigit():
        return f"facebook.com/profile.php?id={account}"
    return _ADDRESS[site] + account


# ── the words of a message ───────────────────────────────────────────────────────────────────────────

_MAX_TEXT, _MAX_VALUES, _MAX_QUESTION = 4000, 200, 160
#: While its words are read, each value of a message is one character that no keyboard writes.
_FIRST = 0xE000
_VALUE = "[\ue000-\uf8ff]"
_AT = re.compile(r"(?<![\w.@/=&?+-])@([A-Za-z0-9_](?:[A-Za-z0-9._-]{0,98}[A-Za-z0-9_-])?)", re.ASCII)
#: A line of a conversation pasted from an app: the words are of whoever is named in it.
_PASTED = re.compile(
    r"^[^\S\n]*(?:>|\[?\d{1,2}[:/.]\d{2})"
    r"|\[\d{1,4}[/.-]\d{1,2}[/.-]\d{2,4}[^\]\n]{0,20}\][^\S\n]*$", re.MULTILINE)
#: What is between quotation marks. A mark that is never closed quotes all that is left.
_QUOTED = re.compile(
    "\"[^\"]*(?:\"|\\Z)|\u201c[^\u201d]*(?:\u201d|\\Z)|\u2018[^\u2019]*(?:\u2019|\\Z)"
    "|\u00ab[^\u00bb]*(?:\u00bb|\\Z)")
_CLAUSE = re.compile(r"([^\n;?!]*?)(\n|;|\?|!|\.(?=\s|\Z)|\Z)")

_OWN = r"(?:meu|minha|meus|minhas|my|mi|mis)"
#: What an account is called, and what is said of it.
_KIND = (r"(?:perfil|perfis|conta|contas|pagina|link|links|url|endereco|user|username|usuari[oa]|nome|login"
         r"|nick|arroba|canal|profile|account|handle|page|name|perfiles|cuenta)")
_SAID_OF = r"(?:nov[oa]|atual|pessoal|profissional|oficial|principal|new|personal|main|nuev[oa]|actual)"
_LINKING = r"(?:do|da|no|na|de|em|on|at|in|of|del|en|el|la|o|a|the)"
#: How a site is called right after «my»: the names of :func:`names_in`, and the short ones only this place
#: explains.
_SHORT = {"git": GITHUB, "face": "facebook", "ig": "instagram", "x": "x"}
_NAME = (r"(?:git ?hub|git|you ?tube|yt|medium|linked ?in|twitter|x|facebook|face|fb|instagram|insta|ig"
         r"|tik ?tok)")
#: «My GitHub», «my user on Instagram», «the link of my LinkedIn». Never «on my GitHub», which tells of
#: something that is there.
_MINE = (rf"(?:(?:{_KIND}) (?:do|da|no|na|de|of|del) "
         r"|(?<!\bno )(?<!\bna )(?<!\bdo )(?<!\bda )(?<!\bde )(?<!\bem )(?<!\bao )(?<!\bcom )(?<!\bon )"
         r"(?<!\bin )(?<!\bto )(?<!\ben )(?<!\bpelo )(?<!\bpela ))"
         rf"\b{_OWN}(?: (?:{_KIND}|{_SAID_OF}|{_LINKING})){{0,4}}")
_NAMED = rf"{_MINE} (?P<name>{_NAME})(?: (?:{_KIND}|{_SAID_OF}))?"
_UNNAMED = rf"(?<!\bdo )(?<!\bda )(?<!\bno )(?<!\bna )\b{_OWN}(?: {_SAID_OF})? {_KIND}(?: {_SAID_OF})?"
_IS = r"(?P<is>(?: (?:eh|e|is|es|esta|fica|em|agora|aqui|este|esse|o|a|at|now|here|ahora|[:=,>-])){0,5})"
_ENDS = (r"(?=\Z| [,>-]| (?:e|and|y|mas|but|pero|pra|para|obrigad[oa]|valeu|vlw|ok|blz|beleza|viu|por favor"
         rf"|pf|abs|abracos?|aqui|tambem|tb|thanks|gracias)\b| {_VALUE})")
_FORWARD = tuple(re.compile(rf"{mine}{_IS} (?P<value>{_VALUE}){_ENDS}") for mine in (_NAMED, _UNNAMED))
_BACKWARD = tuple(re.compile(rf"\A(?P<before>(?:[a-z]+ |[,:] )*)(?P<value>{_VALUE})"
                             rf"(?P<is>(?: (?:eh|is|es|[:=,-]))?) (?:(?:o|a|the|el) )?{mine}{_ENDS}")
                  for mine in (_NAMED, _UNNAMED))
#: The same phrase with nothing after it, when the address is in the next line.
_OPEN = tuple(re.compile(rf"{mine}{_IS}\Z") for mine in (_NAMED, _UNNAMED))
#: What ties an «@name» to the phrase, when in a room it could be somebody being called.
_TIES = re.compile(r" (?:eh|e|is|es|[:=>])(?: |\Z)")
#: A second one right after the first: «my GitHub is one or another».
_AND_ANOTHER = re.compile(rf"(?<={_VALUE})(?: (?:e|ou|and|or|y|o|,))+ ({_VALUE})")
#: «My GitHub is not…», «my old GitHub was…», «she said: my GitHub is…», «forget my GitHub…».
_BLOCKS = re.compile(r"\b(?:nao|nunca|nem|era|foi|antig[oa]|velh[oa]|ex|old|was|not|isn|wasn|no es|ya no"
                     r"|diss?e|disseram|fal(?:ou|aram)|mand(?:ou|aram)|escreveu|pergunt(?:ou|aram)|said|wrote"
                     r"|told|dijo|escribio|apag(?:ue|a|ar)|esque(?:ca|ce|cer)|remov[ae]|remover|exclu[ai]r?"
                     r"|tir[ae]|delete|forget|borra)\b")
#: Before the phrase, what makes it another person's, an example or a supposition: anywhere before it, and
#: only right before it.
_NOT_THEIRS = re.compile(
    r"\b(?:segundo|conforme|de acordo com|according to|segun|por exemplo|for example|por ejemplo)\b"
    r"|(?:\A|[,:] )(?:[a-z]+ )*?(?:se|caso|quando|if|when|si|cuando|imagin[ae]|supo(?:nha|nhamos|ndo)"
    r"|finj[ao]|suppose|dig[ae]|digite|escrev[ae]|escrever|responda|write|say|type|escrib[ae])"
    r"(?: (?:que|assim|o|a|that|the|el))* \Z")
#: One account in a line of a list: «Instagram: @name», «GitHub: name», «LinkedIn <link>».
_LABELLED = re.compile(rf"\A(?:(?P<name>{_NAME})(?: [:=-])? )?(?P<value>{_VALUE})\Z")
_HEADER = re.compile(rf"\A(?:[a-z]+ ){{0,3}}{_OWN} (?:redes?|perfis|perfiles|contas?|links?|socials?)"
                     r"(?: sociais| sociales)?(?: (?:sao|are|son))?(?: :)?(?: |\Z)")
#: A name with nothing to say that it is one: only when the message is «my GitHub is <word>» and nothing else,
#: which is answered with what was kept, or after the colon of a list.
_WORD = re.compile(r"(?<![\w@./-])([A-Za-z0-9_][A-Za-z0-9._-]{1,38}[A-Za-z0-9_])\W*\Z", re.ASCII)
_BARE = re.compile(rf"\A(?P<before>(?:[a-z]+ |, )*?){_NAMED} (?P<is>eh|e|is|es|[:=]) name\Z")
#: What somebody says of an account, in the place where its name would be.
_NOT_A_NAME = frozenset({
    "esse", "este", "essa", "esta", "isso", "isto", "aquele", "qual", "quem", "que", "assim", "igual",
    "nenhum", "novo", "nova", "velho", "velha", "antigo", "antiga", "atual", "privado", "privada", "publico",
    "publica", "vazio", "vazia", "feio", "feia", "bonito", "bonita", "lindo", "linda", "bom", "boa", "ruim",
    "legal", "otimo", "top", "show", "massa", "simples", "completo", "incompleto", "horrivel", "incrivel",
    "perfeito", "pessoal", "profissional", "principal", "secundario", "outro", "outra", "grande", "pequeno",
    "melhor", "pior", "segredo", "secreto", "normal", "real", "fake", "fraco", "forte", "new", "old",
    "private", "public", "empty", "nuevo", "vacio", "ese", "ainda", "sempre", "muito", "tudo", "nada",
    "nosso", "nossa", "seu", "sua", "teu", "tua", "dele", "dela", "mine", "igualzinho", "diferente", "mesmo",
    "mesma", "importante", "opcional", "oficial", "official", "comercial", "gratuito", "gratis", "free",
    "pro", "premium", "pago", "paga", "lento", "lenta", "confuso", "confusa", "estranho", "estranha",
    "excelente", "maravilhoso", "infantil", "inexistente", "ativo", "ativa", "inativo", "inativa", "suspenso",
    "suspensa", "aberto", "aberta", "online", "offline", "locked", "hacked", "broken", "down", "open",
    "closed", "good", "bad", "nice", "great", "cool", "feo", "bueno", "malo", "abierto", "cerrado", "cerrada",
    "errado", "errada", "certinho", "facil", "dificil", "seguro", "segura", "corporativo",
    "corporativa"}) | frozenset(
        f"{said}{end}" for end in "oa" for said in (           # «my Instagram is blocked»
            "fechad", "trancad", "bloquead", "travad", "bugad", "zoad", "complicad", "compartilhad",
            "desatualizad", "atualizad", "desativad", "hackead", "clonad", "invadid", "roubad", "perdid",
            "banid", "parad", "abandonad", "privad", "verificad", "monetizad", "apagad", "excluid", "deletad",
            "cancelad", "conectad", "restrit", "limitad", "liberad", "separad"))
#: What is said beside an account and asks for nothing.
_POLITE = frozenset({
    "tudo", "bem", "agora", "la", "vai", "este", "esse", "eh", "prof", "professor", "professora", "novo",
    "atualizado", "anota", "pode", "anotar", "hi", "hello", "hey", "hola", "thanks", "gracias", "blz",
    "beleza", "vlw", "ok"})
#: What the writer may put before a colon and go on speaking. Any other word there is who speaks, or an
#: example.
_OPENS = frozenset({
    "gente", "pessoal", "equipe", "dados", "cadastro", "contato", "contatos", "atualizacao", "correcao",
    "redes", "rede", "sociais", "sociales", "perfil", "perfis", "perfiles", "conta", "contas", "link",
    "links", "sao", "are", "son", "meus", "minhas", "my", "mi", "mis", "nome", "name", "nombre", "ps", "obs",
    "so", "avisar", "here", "is", "the", "these"})
#: The ones of them that hand something over, or tell what was done: an «e» after one of these is «and».
_HANDS_OVER = frozenset({
    "segue", "seguem", "olha", "veja", "anota", "anotar", "pode", "avisar", "fiz", "feito", "foi"})
#: What opens a message that is the address of somebody's page, and says whose it may be.
_POINTS_OUT = frozenset({"olha", "veja", "meu", "minha"})


# ── the words of a question about one's own ──────────────────────────────────────────────────────────

LIST, FORGET = "list", "forget"
#: ``Asks.site`` of a question about all of them.
ALL = ""

_GREETING = frozenset({"oi", "ola", "opa", "pf", "hi", "hola", "please"})
_THEIRS = (rf"(?:(?:tod[oa]s|all) )?(?:(?:o|a|os|as|the|el|la|mis?) )?{_OWN}"
           rf"(?: (?:{_KIND}|{_SAID_OF}|{_LINKING}))*? ")
_NETS = r"(?P<all>redes(?: sociais| sociales)?|perfis|perfiles|social networks|socials)"
_WHAT = rf"(?:{_NETS}|(?P<name>{_NAME}))"
_HERE = (r"(?: (?:que )?(?:voce|vc|tu|you|do you)?(?: ja)?"
         r" ?(?:tem|tens|guardou|sabe|salvou|anotou|have|tienes)?"
         r"(?: aqui| ai| guardad[oa]s?| salv[oa]s?| here)?)?")
#: Who asks to have one forgotten may say that they want it, or ask whether it can be done.
_WANTS = (r"(?:(?:eu )?(?:quero|queria)(?: que)? |(?:(?:voce|vc|tu) )?(?:pode|poderia|puedes) "
          r"|quiero(?: que)? |(?:can|could) you |i want to )?")
_QUESTIONS = (
    (LIST, rf"(?:quais|qual|which|what|cuales|cual)(?: (?:sao|eh|e|are|is|son|es))? {_THEIRS}{_WHAT}{_HERE}"),
    (LIST, rf"(?:voce|vc|tu)(?: ja)? (?:tem|sabe|guardou|salvou|anotou|tienes) {_THEIRS}{_WHAT}{_HERE}"),
    (LIST, rf"(?:do you have|do you know) {_THEIRS}{_WHAT}{_HERE}"),
    (FORGET, rf"{_WANTS}(?:apag(?:ue|a|ar)|delet(?:e|a|ar)|esque(?:ca|ce|cer)|remov(?:a|e|er)|exclu(?:a|i|ir)"
             rf"|tir(?:e|a|ar)|forget|borra|borrar|olvida) {_THEIRS}{_WHAT}{_HERE}"),
    (FORGET, rf"(?:ess[ea]|est[ea]|isso|this|that|ese)(?: (?:git ?hub|perfil|conta|insta(?:gram)?))? "
             rf"(?:nao eh|nao e|is not|isn t|no es)(?: mais)? {_THEIRS}(?P<name>{_NAME})(?: mais| anymore)?"))


# ── the words of one community ───────────────────────────────────────────────────────────────────────

class _Lists(NamedTuple):
    """The lists of this module, with the words of one community in them."""

    filler: "frozenset[str]"
    polite: "frozenset[str]"
    opens: "frozenset[str]"
    #: What may come before «my GitHub e …», where the «e» may be «é» with no accent. After any other word it
    #: is «and».
    greets: "frozenset[str]"
    not_a_name: "frozenset[str]"
    questions: "tuple[tuple[str, re.Pattern[str]], ...]"


@dataclass(frozen=True, kw_only=True)
class AccountWords:
    """What is of ONE community in the reading of an account. What has the wrong form is a ``ValueError``,
    which never says what it was."""

    #: The league's own account on GitHub, as :func:`cogno_praxis.league.profile_badge.asked` takes it:
    #: nobody's.
    own_account: str
    #: The account in the examples that the answers of the application give, in each language of theirs:
    #: nobody's, when it comes back as it was written. As an account is kept, in small letters.
    examples: "Collection[str]"
    #: What people call the assistant by, one word each in small letters and with no accent. They say nothing
    #: beside an account, and «my GitHub is <one of them>» gives none.
    own_words: "Collection[str]"
    #: Which of ``own_words`` may open a question of :func:`asks`, as «oi» does.
    greeted: "Collection[str]"
    _lists: _Lists = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        if not github.login_form(self.own_account):
            raise ValueError("own_account is a login, with no @ and no address")
        examples = self.examples
        if isinstance(examples, str) or not isinstance(examples, Collection) or not all(
                any(is_account(site, example) for site in SITES) for example in examples):
            raise ValueError("examples: each is an account of a site, in small letters")
        own = folded("own_words", self.own_words, one=True)
        greeted = folded("greeted", self.greeted, one=True)
        if not set(greeted) <= set(own):
            raise ValueError("greeted: each is one of own_words")
        for name, value in (("examples", tuple(examples)), ("own_words", own), ("greeted", greeted)):
            object.__setattr__(self, name, value)
        nothing = filler(own)
        opens = nothing | _POLITE | _OPENS
        hello = rf"\A(?:(?:{either(_GREETING.union(greeted))}|por favor) )*"
        object.__setattr__(self, "_lists", _Lists(
            filler=nothing, polite=nothing | _POLITE, opens=opens, greets=opens - _HANDS_OVER,
            not_a_name=nothing | _NOT_A_NAME,
            questions=tuple((what, re.compile(rf"{hello}(?:{said})(?: por favor| pf| please)?\Z"))
                            for what, said in _QUESTIONS)))


# ── what a message gives ─────────────────────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Given:
    """One account somebody gave as their own."""

    site: str
    account: str = field(repr=False)
    strength: str = SAID
    #: It is a word, with nothing that says it is an account: it fills an empty place and never takes
    #: another's.
    word: bool = False


@dataclass(frozen=True)
class Said:
    """What a message gives."""

    accounts: "tuple[Given, ...]" = ()
    #: It says nothing else, so it can be answered with what was kept. Any other goes on to whoever answers
    #: it.
    whole: bool = False


@dataclass(frozen=True)
class _Value:
    """An address or an «@name» of a message. ``site`` is empty for an «@name», and `-` for an address that is
    nobody's page."""

    site: str
    account: str = field(repr=False)
    at: bool = False


_Clauses = list[tuple[str, str]]


def _site(name: str) -> str:
    found = names_in(name)
    return found[0] if found else _SHORT.get(name, "")


def _read(raw: str, site: str, words: AccountWords) -> "Optional[tuple[str, str]]":
    """The account a name typed for ``site`` is, asked of the address it makes."""
    if site not in SITES:
        return None
    name = raw.removeprefix("@").lower()
    if site == "facebook":
        name = name.replace(".", "")
    got = account_in(address(site, name), words=words) if name else None
    return got if got is not None and got[0] == site else None


def _spoken(text: str) -> str:
    """``text`` with the verb «é» written as «eh», so that with no accents it is never taken for «e». The
    accent may be a character of its own."""
    return re.sub("(?<!\\w)(?:[\u00e9\u00c9]|[eE]\u0301)(?!\\w)", " eh ", text)


def _words_of(clause: str) -> str:
    """``clause`` for the lists above: small letters without accents and one space between two of its
    pieces."""
    return " ".join(re.findall(rf"[a-z0-9_]+|{_VALUE}|[:=,>-]", fold(_spoken(clause))))


def _another_speaks(before: str, lists: _Lists) -> bool:
    """Whether what is written before a colon makes the rest somebody else's words: a name, «the answer of my
    friend», «example», «write». A colon with nothing the writer says before it is a doubt too."""
    who, colon, _ = before.rpartition(":")
    if not colon:
        return False
    said = re.sub(rf"\b{_NAME}\b", " ", who).split()
    return not who.strip() or not all(
        w in lists.opens or w in ",:=>-" or w.isdigit() and len(w) < 3 for w in said)


def _may_be_and(tie: str, before: str, lists: _Lists) -> bool:
    """Whether the «e» of ``tie`` may be «and», and what follows it one more thing: «sigam meu Instagram e o
    @…», «veja meu GitHub e comenta». It is «é» with no accent only when the phrase opens what the writer
    says."""
    said = set(tie.split())
    return ("e" in said and not said & {"eh", "is", "es", ":", "="}
            and not set(re.findall(r"[a-z0-9_]+", before)) <= lists.greets)


def _clauses(marked: str) -> _Clauses:
    """The clauses of a message with what ends each. «My GitHub is:» and the address of the next line are
    one."""
    out: _Clauses = []
    for said, end in ((_words_of(said), end) for said, end in _CLAUSE.findall(marked) if said.strip()):
        if out and out[-1][1] == "\n" and re.match(_VALUE, said) and any(
                shape.search(out[-1][0]) for shape in _OPEN):
            out[-1] = f"{out[-1][0]} {said}", end
        else:
            out.append((said, end))
    return out


def given(text: object, *, words: AccountWords, ours: "Mapping[str, Collection[str]]", room: bool = False,
          aloud: bool = False) -> Said:
    """The accounts ``text`` gives as its writer's own, at most one of each site; none for any other message.

    :data:`SAID`: the first person is tied to the site or to the profile («my GitHub is …», «the link of my
    Instagram: …», a list under «my networks»). :data:`SENT`: the message is the address of a person's page
    and nothing else, or a list of them. In a ``room`` only GitHub's counts so: any other page alone is
    something people show one another, and an «@name» beside the phrase may be somebody being called.

    Nothing is read from a question, from what is denied, past, supposed or told of somebody else, from
    between quotation marks, from a pasted conversation, from what follows the name of who speaks and a colon,
    or from a message with a code of the league in it. Two accounts of one site are none. ``aloud``: the
    caller tells the person what was kept, so a plain word may be a name. ``ours`` are the league's own
    accounts by the key of their site, as :func:`cogno_praxis.league.networks.handle_of` reads them, and they
    are nobody's. Pass only what the person TYPED: never what a model read in a picture or heard in a voice
    message."""
    if any(isinstance(own, str) or not isinstance(own, Collection) for own in ours.values()):
        raise ValueError("ours: the accounts of each site, as a collection")
    if not isinstance(text, str) or not text.strip() or len(text) > _MAX_TEXT or find_tokens(text):
        return Said()
    plain, lists = github.plain(text), words._lists
    if _PASTED.search(plain):
        return Said()
    values: "list[_Value]" = []

    def mark(value: _Value) -> str:
        values.append(value)
        return f" {chr(_FIRST + len(values) - 1)} " if len(values) <= _MAX_VALUES else " "

    def link(m: "re.Match[str]") -> str:
        page = github.trimmed(m.group(0))
        found_there = account_in(page, words=words) or ("-", "")
        return mark(_Value(*found_there)) + m.group(0)[len(page):]                 # «?» is the sentence's

    plain = re.sub(_VALUE, " ", _QUOTED.sub(" ", plain))
    marked = _AT.sub(lambda m: mark(_Value("", m.group(1), True)), github.LINK.sub(link, plain))
    found: "dict[tuple[str, str], str]" = {}

    def value(character: str) -> _Value:
        return values[ord(character) - _FIRST]

    def add(site: str, character: str, strength: str) -> None:
        one = value(character)
        got = (_read(one.account, site, words) if one.at
               else (one.site, one.account) if one.site in SITES and site in ("", one.site) else None)
        if got is not None and got[1] not in ours.get(got[0], ()):
            found[got] = strength

    clauses = _clauses(marked)
    rest = _own_phrases(clauses, value, add, room, lists)
    spoken = bool(found)       # in a sentence: what follows reads the whole message, as a list or as one word
    if not found:
        _list(clauses, add, room, lists)
    if not found:
        alone = github.asked(text, own_account=words.own_account)
        got = (_read(alone.login, GITHUB, words)
               if alone is not None and alone.alone and alone.shape is github.Shape.CLAIM else None)
        if got is not None and got[1] not in ours.get(GITHUB, ()):
            found[got] = SENT
    word = not found and aloud and not values
    if word:
        found.update(_plain_word(plain, ours, words))
    sites = [site for site, _ in found]
    accounts = tuple(Given(site, account, strength, word) for (site, account), strength in found.items()
                     if sites.count(site) == 1)
    left = set(re.findall(rf"[a-z0-9_?]+|{_VALUE}", rest)) if spoken else set()
    return Said(accounts, bool(accounts) and left <= lists.polite)


def _own_phrases(clauses: _Clauses, value: "Callable[[str], _Value]", add: "Callable[[str, str, str], None]",
                 room: bool, lists: _Lists) -> str:
    """Adds what the first person is tied to in each clause, and gives back the words that are left; a `?`
    stands for a clause that was not read."""
    rest, told = "", False
    for said, end in clauses:
        hands_over = said.endswith(":") and _another_speaks(said, lists)
        if told or end == "?" or _BLOCKS.search(said):
            rest, told = rest + " ?", told or hands_over
            continue
        told, left, adds = hands_over, said, False
        there = [value(v).site for v in re.findall(_VALUE, said)]
        for shape in _FORWARD:
            at = 0
            for m in shape.finditer(said):
                before, at, one = said[at:m.start()], m.end(), value(m["value"])
                adds = adds or _may_be_and(m["is"], before, lists)             # and so is every «e» after it
                if (_another_speaks(before, lists) or _NOT_THEIRS.search(before)
                        or adds and "e" in m["is"].split()):
                    left += " ?"
                    continue
                left = left.replace(m.group(0), " ", 1)
                site, other = _site(m.groupdict().get("name") or ""), _AND_ANOTHER.match(said, m.end())
                if (other is not None and (value(other.group(1)).at
                                           or value(other.group(1)).site == (site or one.site))
                        or not one.at and there.count(one.site) != 1
                        or one.at and room and not _TIES.search(m["is"])):
                    left += " ?"
                    continue
                add(site, m["value"], SAID)
        for shape in _BACKWARD:
            back = shape.match(said)
            if back and all(word in lists.filler for word in re.findall(r"[a-z]+", back["before"])):
                if value(back["value"]).at and not _TIES.search(back["is"]):
                    continue                                   # «@name my GitHub …» calls somebody
                left = left.replace(back.group(0), " ", 1)
                add(_site(back.groupdict().get("name") or ""), back["value"], SAID)
        rest += left
    return rest


def _list(clauses: _Clauses, add: "Callable[[str, str, str], None]", room: bool, lists: _Lists) -> None:
    """The addresses that are the whole message, one a line or one after the other, under «my networks» or
    not."""
    own, rows, said_first = SENT, [], lists.filler - _POINTS_OUT
    for n, (said, end) in enumerate(clauses):
        if end == "?":
            return
        header = _HEADER.match(said) if n == 0 else None
        if header is not None:
            own, said = SAID, said[header.end():]
        pieces = [piece for piece in said.split() if piece != ","]
        while len(pieces) > 1 and pieces[0] in said_first:
            pieces.pop(0)
        row = _LABELLED.match(" ".join(pieces))
        if row is not None:
            rows.append((_site(row["name"] or ""), row["value"]))
        elif all(re.fullmatch(_VALUE, piece) or piece in ("e", "and", "y") for piece in pieces):
            rows += [("", piece) for piece in pieces if re.fullmatch(_VALUE, piece)]
        else:
            return
    for site, value in rows if own == SAID or not room else ():
        add(site, value, own)


def _plain_word(plain: str, ours: "Mapping[str, Collection[str]]", words: AccountWords
                ) -> "dict[tuple[str, str], str]":
    """«My GitHub is name», as the whole message: the word, when it can be an account and is no word of the
    language."""
    line, lists = plain.strip(), words._lists
    word = _WORD.search(line)
    if word is None or "\n" in line or "?" in line:
        return {}
    said = _words_of(line[:word.start(1)]) + " name"
    m = _BARE.match(said)
    if (m is None or m["name"] in _SHORT or _BLOCKS.search(said) or _NOT_THEIRS.search(m["before"])
            or _may_be_and(m["is"], m["before"], lists) or word.group(1).lower() in lists.not_a_name):
        return {}                                              # «my x is ten» is no account
    got = _read(word.group(1), _site(m["name"]), words)
    return {got: SAID} if got is not None and got[1] not in ours.get(got[0], ()) else {}


# ── what somebody asks about their own ───────────────────────────────────────────────────────────────

@dataclass(frozen=True)
class Asks:
    """What somebody asks: :data:`LIST` or :data:`FORGET`, of one site or of :data:`ALL`."""

    what: str
    site: str = ALL


def asks(text: object, *, words: AccountWords) -> "Optional[Asks]":
    """What the WHOLE message asks about its writer's own accounts, or ``None``: to hear them (:data:`LIST`)
    or to have one forgotten (:data:`FORGET`). It names a site or «my networks»; «that one is not mine» names
    neither, and goes on."""
    if not isinstance(text, str) or len(text) > _MAX_QUESTION:
        return None
    said = flat(_spoken(text))
    for what, shape in words._lists.questions:
        m = shape.match(said)
        if m:
            name = m.groupdict().get("name")
            return Asks(what, _site(name) if name else ALL)
    return None


# ── what stays ───────────────────────────────────────────────────────────────────────────────────────

def merged(kept: "Mapping[str, Any]", seen: Given, *, day: str, how: str, may_keep: "Callable[[str], bool]"
           ) -> "Optional[dict[str, Any]]":
    """What the leaf ``kept`` of one site becomes when ``seen`` is given on ``day``, an ISO date, through the
    door ``how`` (one of :data:`WAYS`), or ``None``: it stays as it is. The leaf has one account and no
    history, and ``{}`` is the one of somebody who gave none. ``{"removed": <day>}`` is the one of somebody
    who had it forgotten, and is written by the application. A ``rev`` in it is the number the store gives to
    what it wrote, and does not come back.

    ``may_keep`` is asked about the site, and nothing is kept unless it answers ``True``.

    The same account keeps the older first day, the newer last one and the greater strength. Another account
    takes its place when it was said or read; one that was only sent takes the place of one that was only
    sent, and a plain word (``seen.word``) takes no place at all. One the person had forgotten comes back by
    their own word and by nothing else."""
    if how not in WAYS or seen.strength not in STRENGTHS:
        raise ValueError("how is one of WAYS, and a strength one of STRENGTHS")
    if may_keep(seen.site) is not True:
        return None
    if kept.get("removed") and not (seen.strength == SAID and how in (PRIVATE, ROOM)):
        return None
    leaf = {"account": seen.account, "strength": seen.strength, "how": how, "first": day, "last": day}
    old = kept.get("account")
    if not old or kept.get("removed"):
        return leaf
    rank = STRENGTHS.index
    if old == seen.account:
        stronger = rank(seen.strength) > rank(kept["strength"])
        before = {k: v for k, v in kept.items() if k != "rev"}
        leaf = {**before, "first": min(kept["first"], day), "last": max(kept["last"], day),
                **({"strength": seen.strength, "how": how} if stronger else {})}
        return leaf if leaf != before else None
    if seen.word or seen.strength == SENT and kept["strength"] != SENT:
        return None
    return leaf
