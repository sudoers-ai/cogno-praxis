"""``cogno_praxis.league`` has no sentence in it: what is said is the application's, and comes in through
``league.texts``. A sentence here is a constant of three words or more that is not a docstring, the message
of an exception or an annotation."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import pytest

LEAGUE = Path(__file__).resolve().parents[2] / "cogno_praxis" / "league"
WORDS = 3
_WORD = re.compile(r"[^\W\d_]\w+")
#: What is there and is not a sentence, by the file and the constant.
NOT_WORDING = {
    ("narration.py", "tuple[bytes, str]"),                              # a type
    ("scan.py", r"(?:@\d+ ?)?(?:(?:letra|alternativa|[ée] a) ?)?[(\[]? ?([abcd]) ?[)\].:]?"),   # a pattern
    # Patterns: how people write the name of a site, and what they say when they hand a link in.
    ("networks.py", "you ?tube|yt"),
    ("networks.py", "twitter|tweets?|tuitei|(?:no|do|pelo|rede|insignia) x"),
    ("networks.py", "facebook|fb|(?:no|do|pelo) face"),
    ("networks.py", r"\b(?:insignias?|badges?|missao|missoes|comentei|comentarios?|comentad[oa]"
                    r"|(?:meu|o|do|de|link) link|link (?:do|da|de|para|pra|aqui))\b"),
    # A pattern: the code of a hero, however it is written.
    ("profile_badge.py", "(?<![^\\W_])(?ai:LIGA[ \\-_.\u00b7\u2010-\u2015\u2212]?([A-Z0-9]{6}))(?![^\\W_])"),
    # Patterns: what was done and where, and the words that may stand around a chapter.
    ("proof_words.py", r"\b(?:inscrevi|inscrit[oa]|inscricao|(?:segui|sigo|seguindo)(?! (?:(?:os?|as?"
                       "|uma?|ess[ea]|est[ea]|seu|sua) )*(?:passos?|tutoria(?:l|is)|videos?|aulas?"
                       "|episodios?|guias?|exemplos?|dicas?|conselhos?|instruc(?:ao|oes)|roteiros?"
                       r"|materia(?:l|is)|tudo|sem)\b))\b"),
    ("proof_words.py", r"\b(?:telegram|whats ?app|zap|discord|twitch|spotify|cursos?|grupos?|newsletter"
                       r"|site|aula|vagas?)\b"),
    ("proof_words.py", r"\bperguntas? (?:(?:|) )*(?:||capitulos?|cap)\b(?: (?:|)\b)?"),
    ("proof_words.py", r"\b(?:capitulos?|cap)(?:(?: e)? (?:\d+||))* (?:de|do|da|dos|das) (?!(?:historia"
                       r"|novo|hoje||)\b)"),
    # A pattern: how many parts of a story somebody read.
    ("story_question.py", r"\b(?:cinco|seis|sete|oito|nove|dez|[5-9]|10) (?=(?:textos|capitulos)\b)"),
    # Patterns: how people say, in three languages, that an account is theirs, or that it is not, and what they ask
    # about it. In the ones with an `|` and nothing beside it, another pattern goes there.
    ("member_accounts.py", "(?:git ?hub|git|you ?tube|yt|medium|linked ?in|twitter|x|facebook|face|fb"
                           "|instagram|insta|ig|tik ?tok)"),
    ("member_accounts.py", r"(?:(?:|) (?:do|da|no|na|de|of|del) |(?<!\bno )(?<!\bna )(?<!\bdo )(?<!\bda )"
                           r"(?<!\bde )(?<!\bem )(?<!\bao )(?<!\bcom )(?<!\bon )(?<!\bin )(?<!\bto )"
                           r"(?<!\ben )(?<!\bpelo )(?<!\bpela ))\b|(?: (?:|||||)){0,4}"),
    ("member_accounts.py", r"(?<!\bdo )(?<!\bda )(?<!\bno )(?<!\bna )\b|(?: |)? |(?: |)?"),
    ("member_accounts.py", "(?P<is>(?: (?:eh|e|is|es|esta|fica|em|agora|aqui|este|esse|o|a|at|now|here"
                           "|ahora|[:=,>-])){0,5})"),
    ("member_accounts.py", r"(?=\Z| [,>-]| (?:e|and|y|mas|but|pero|pra|para|obrigad[oa]|valeu|vlw|ok|blz"
                           r"|beleza|viu|por favor|pf|abs|abracos?|aqui|tambem|tb|thanks|gracias)\b| |)"),
    ("member_accounts.py", "(?:(?:tod[oa]s|all) )?(?:(?:o|a|os|as|the|el|la|mis?) )?|(?: (?:|||||))*? "),
    ("member_accounts.py", "(?P<all>redes(?: sociais| sociales)?|perfis|perfiles|social networks|socials)"),
    ("member_accounts.py", "(?: (?:que )?(?:voce|vc|tu|you|do you)?(?: ja)? ?(?:tem|tens|guardou|sabe"
                           "|salvou|anotou|have|tienes)?(?: aqui| ai| guardad[oa]s?| salv[oa]s?| here)?)?"),
    ("member_accounts.py", "(?:(?:eu )?(?:quero|queria)(?: que)? |(?:(?:voce|vc|tu) )?(?:pode|poderia"
                           "|puedes) |quiero(?: que)? |(?:can|could) you |i want to )?"),
    ("member_accounts.py", r" (?:eh|e|is|es|[:=>])(?: |\Z)"),
    ("member_accounts.py", "(?<=|)(?: (?:e|ou|and|or|y|o|,))+ (|)"),
    ("member_accounts.py", r"\b(?:nao|nunca|nem|era|foi|antig[oa]|velh[oa]|ex|old|was|not|isn|wasn|no es"
                           "|ya no|diss?e|disseram|fal(?:ou|aram)|mand(?:ou|aram)|escreveu|pergunt(?:ou"
                           "|aram)|said|wrote|told|dijo|escribio|apag(?:ue|a|ar)|esque(?:ca|ce|cer)"
                           r"|remov[ae]|remover|exclu[ai]r?|tir[ae]|delete|forget|borra)\b"),
    ("member_accounts.py", r"\b(?:segundo|conforme|de acordo com|according to|segun|por exemplo"
                           r"|for example|por ejemplo)\b|(?:\A|[,:] )(?:[a-z]+ )*?(?:se|caso|quando|if"
                           "|when|si|cuando|imagin[ae]|supo(?:nha|nhamos|ndo)|finj[ao]|suppose|dig[ae]"
                           "|digite|escrev[ae]|escrever|responda|write|say|type|escrib[ae])(?: (?:que"
                           r"|assim|o|a|that|the|el))* \Z"),
    ("member_accounts.py", r"\A(?:[a-z]+ ){0,3}| (?:redes?|perfis|perfiles|contas?|links?|socials?)"
                           r"(?: sociais| sociales)?(?: (?:sao|are|son))?(?: :)?(?: |\Z)"),
    ("member_accounts.py", r"\A(?P<before>(?:[a-z]+ |, )*?)| (?P<is>eh|e|is|es|[:=]) name\Z"),
    ("member_accounts.py", "(?:quais|qual|which|what|cuales|cual)(?: (?:sao|eh|e|are|is|son|es))? "),
    ("member_accounts.py", "(?:voce|vc|tu)(?: ja)? (?:tem|sabe|guardou|salvou|anotou|tienes) "),
    ("member_accounts.py", "(?:do you have|do you know) "),
    ("member_accounts.py", "(?:apag(?:ue|a|ar)|delet(?:e|a|ar)|esque(?:ca|ce|cer)|remov(?:a|e|er)"
                           "|exclu(?:a|i|ir)|tir(?:e|a|ar)|forget|borra|borrar|olvida) "),
    ("member_accounts.py", "(?:ess[ea]|est[ea]|isso|this|that|ese)(?: (?:git ?hub|perfil|conta"
                           "|insta(?:gram)?))? (?:nao eh|nao e|is not|isn t|no es)(?: mais)? |(?P<name>|)"
                           "(?: mais| anymore)?"),
    ("member_accounts.py", r"\A(?P<before>(?:[a-z]+ |[,:] )*)(?P<value>|)(?P<is>(?: (?:eh|is|es|[:=,-]))?)"
                           " (?:(?:o|a|the|el) )?"),
    ("member_accounts.py", r"(?:|)(?: por favor| pf| please)?\Z"),
}


def _unread(tree: ast.AST) -> "set[int]":
    """The nodes nobody outside the code reads: docstrings, annotations and what is raised."""
    skipped: "set[int]" = set()
    for node in ast.walk(tree):
        parts: "list[ast.AST | None]" = []
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant):
                parts.append(first)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            parts.append(node.returns)
        if isinstance(node, (ast.arg, ast.AnnAssign)):
            parts.append(node.annotation)
        if isinstance(node, ast.Raise):
            parts.append(node)
        skipped |= {id(child) for part in parts if part is not None for child in ast.walk(part)}
    return skipped


def _wording(source: str) -> "list[str]":
    """Every sentence of a module. The parts of an f-string are one text."""
    tree = ast.parse(source)
    skipped = _unread(tree)
    texts = []
    for node in ast.walk(tree):
        if id(node) in skipped:
            continue
        if isinstance(node, ast.JoinedStr):
            skipped |= {id(part) for part in node.values}
            texts.append("|".join(part.value for part in node.values
                                  if isinstance(part, ast.Constant) and isinstance(part.value, str)))
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            texts.append(node.value)
    return [text for text in texts if re.search(r"\s", text) and len(_WORD.findall(text)) >= WORDS]


MODULES = sorted(LEAGUE.rglob("*.py"))


def test_there_is_something_to_read():
    names = {path.relative_to(LEAGUE).as_posix() for path in MODULES}
    assert {"texts.py", "pack.py", "workers/__init__.py", "narration.py"} <= names


@pytest.mark.parametrize("path", MODULES, ids=[p.relative_to(LEAGUE).as_posix() for p in MODULES])
def test_the_engine_has_no_sentence(path):
    found = {(path.name, text) for text in _wording(path.read_text(encoding="utf-8"))}
    assert found == {known for known in NOT_WORDING if known[0] == path.name}


def test_the_engine_has_no_file_of_texts():
    others = [path.name for path in LEAGUE.rglob("*")
              if path.is_file() and path.suffix != ".py" and "__pycache__" not in path.parts]
    assert others == []


@pytest.mark.parametrize("planted", [
    'REPLY = "The lamp is green"', 'def f(n):\n    return f"The lamp {n} is green"',
    'def f():\n    """Doc."""\n    say("the lamp is green")', 'X = {"en": ["the lamp is green"]}',
    'def f(reply="the lamp is green"): ...', '"""Doc."""\n"the lamp is green"\n',
    "X = 'a lâmpada está verde'",
    'X = ("the "\n     "lamp is "\n     "green")',
], ids=["constant", "f_string", "argument", "nested", "default", "after_the_docstring", "accents", "joined"])
def test_a_sentence_that_is_planted_is_found(planted):
    assert len(_wording(planted)) == 1


@pytest.mark.parametrize("allowed", [
    '"""The lamp is green."""', 'def f():\n    raise ValueError("the lamp is green")',
    'x: "Mapping[str, tuple[int, str]]" = None', 'KEY = "lamp.is_green_now"',
    'X = f"https://lamp.example/{a}?green={b}"',
], ids=["docstring", "exception", "annotation", "key", "address"])
def test_what_nobody_is_told_is_not_wording(allowed):
    assert _wording(allowed) == []
