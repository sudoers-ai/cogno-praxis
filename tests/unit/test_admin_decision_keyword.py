"""The keyword a large administrative decision needs (``cogno_praxis.admin.decision_keyword``):
fail-closed, constant-time, never leaving the function, and taken OUT of any text that carries it
in whatever variant it was written.

Every keyword here is invented.
"""

from __future__ import annotations

import ast
import inspect
import random
import textwrap
import time
import unicodedata
from pathlib import Path

import pytest

from cogno_praxis.admin import decision_keyword as kw
from cogno_praxis.admin import impact
from cogno_praxis.admin.changes import LARGE, SMALL, ChangeClassification
from cogno_praxis.admin.decision_keyword import (
    KEYWORD_REASONS, MAX_MASK_PASSES, MIN_DISTINCT_CHARS, MIN_ENTROPY_BITS, MIN_KEYWORD_CHARS,
    STRENGTH_CLASSES, KeywordCheck, carries_decision_keyword, check_decision_keyword,
    keyword_strength, low_entropy, mask_decision_keyword, only_punctuation, requires_keyword)

FAKE = "kw-fake-harrow-7731-ç"
ZWSP = "\u200b"
NOT_A_SECRET = [None, "", "   ", "\n\t", 7, b"kw-fake-harrow-7731", ["x"]]
#: Long and varied, and with no word in it. The first three are only what a sentence ends with.
ONLY_PUNCTUATION = [".", "?!.,;:?!.,;:?!.,;:", "\uff01 \u2026 \uff1f", "-_#@%&*()[]{}/\\'\"",
                    ". \u200b\u0301!", "-", "\u2013", "\u2212", "\u207b \u2796", "\u00b4"]


# ── the comparison ───────────────────────────────────────────────────────────────────────

def test_the_right_keyword_is_ok():
    assert check_decision_keyword(FAKE, secret=FAKE) == KeywordCheck(True, "ok")


@pytest.mark.parametrize("wrong", [FAKE + "x", FAKE[:-1], FAKE.upper(), "kw", "x" * 500,
                                   FAKE.replace("ç", "c"), "\udc80"])
def test_a_wrong_keyword_is_a_mismatch(wrong):
    assert check_decision_keyword(wrong, secret=FAKE) == KeywordCheck(False, "mismatch")


@pytest.mark.parametrize("secret", NOT_A_SECRET, ids=repr)
@pytest.mark.parametrize("provided", [FAKE, "", "   ", "anything", None])
def test_no_secret_configured_refuses_everything(secret, provided):
    """Fail-CLOSED: even a blank ``provided`` against a blank secret is not a match."""
    assert check_decision_keyword(provided, secret=secret) == KeywordCheck(
        False, "keyword_not_configured")


@pytest.mark.parametrize("secret", ONLY_PUNCTUATION, ids=repr)
def test_only_punctuation_is_no_keyword(secret):
    """Refused by the comparison, named by the strength, and neither found nor taken out."""
    assert only_punctuation(secret)
    for provided in (secret, "", "anything"):
        assert check_decision_keyword(provided, secret=secret) == KeywordCheck(
            False, "keyword_not_configured")
    assert keyword_strength(secret) == "weak_punctuation_only"
    assert not only_punctuation("a") and not only_punctuation("?!.,;:7?!.,;:")


@pytest.mark.parametrize("provided", ["", " ", "\n", None, 7, FAKE.encode(), [FAKE]])
def test_a_blank_or_non_string_keyword_is_missing(provided):
    assert check_decision_keyword(provided, secret=FAKE) == KeywordCheck(False, "missing")


def test_surrounding_whitespace_is_ignored_on_both_sides():
    assert check_decision_keyword(f"  {FAKE}\n", secret=f"{FAKE} ").ok
    assert not check_decision_keyword(FAKE[:3] + " " + FAKE[3:], secret=FAKE).ok


@pytest.mark.parametrize("fn,args", [(check_decision_keyword, (FAKE,)), (keyword_strength, ()),
                                     (carries_decision_keyword, (FAKE,)),
                                     (mask_decision_keyword, (FAKE,))],
                         ids=lambda v: getattr(v, "__name__", ""))
def test_the_secret_has_no_default(fn, args):
    """The library knows no keyword, and no name of a variable that would hold one."""
    with pytest.raises(TypeError, match="secret"):
        fn(*args)
    source = Path(kw.__file__).read_text(encoding="utf-8")
    names = {n.id for n in ast.walk(ast.parse(source)) if isinstance(n, ast.Name)}
    assert not names & {"os", "environ", "getenv"}


def test_the_comparison_is_constant_time_over_two_digests_of_one_length(monkeypatch):
    """Both sides reach ``hmac.compare_digest`` as 32-byte digests, so the time depends on neither
    value's length, and the verdict is what it answers."""
    seen = []

    def spy(a, b):
        seen.append((type(a), type(b), len(a), len(b)))
        return False
    monkeypatch.setattr(kw.hmac, "compare_digest", spy)
    assert check_decision_keyword(FAKE, secret=FAKE) == KeywordCheck(False, "mismatch")
    assert seen == [(bytes, bytes, 32, 32)]
    monkeypatch.setattr(kw.hmac, "compare_digest", lambda a, b: True)
    assert check_decision_keyword("wrong", secret=FAKE).ok


def test_no_equality_operator_touches_the_values():
    """By AST: the function has no ``==``/``!=``/``is``/``in``, and compares exactly once."""
    tree = ast.parse(textwrap.dedent(inspect.getsource(check_decision_keyword)))
    assert [n for n in ast.walk(tree) if isinstance(n, ast.Compare)] == []
    assert [ast.unparse(n.func) for n in ast.walk(tree) if isinstance(n, ast.Call)
            ].count("hmac.compare_digest") == 1


@pytest.mark.parametrize("provided", [FAKE, "kw-wrong-harrow-0042", "", None])
def test_the_result_carries_neither_value(provided, caplog, capsys):
    caplog.set_level(1)
    res = check_decision_keyword(provided, secret=FAKE)
    out = capsys.readouterr()
    blob = repr(res) + str(res) + repr(vars(res)) + caplog.text + out.out + out.err
    assert "harrow" not in blob
    assert res.reason in KEYWORD_REASONS and set(vars(res)) == {"ok", "reason"}
    assert caplog.records == []                          # this module logs nothing


# ── which decisions need it ──────────────────────────────────────────────────────────────

def test_requires_keyword_is_true_for_large_and_fail_closed():
    assert requires_keyword(ChangeClassification(size=LARGE, by="review")) is True
    assert requires_keyword(LARGE) is True
    assert requires_keyword(ChangeClassification(size=SMALL, by="review")) is False
    assert requires_keyword(SMALL) is False
    # the last one SAYS small, and is not what a record keeps: it does not open the door
    for unknown in (None, "", "SMALL", "medium", 0, object(), impact.Classification("small")):
        assert requires_keyword(unknown) is True


# ── how strong it is ─────────────────────────────────────────────────────────────────────

@pytest.mark.parametrize("cls,value", [
    ("weak_short", "zq-short-9"),
    ("weak_digits_only", "1234567890123456789"),
    ("weak_digits_only", "1234"),                         # digits first: a PIN is named as one
    ("weak_single_word", "incomprehensibilities"),
    ("weak_low_entropy", "aaaaaaaa11111111"),             # two characters
    ("weak_low_entropy", "abcd1234abcd1234"),             # eight distinct, but a block repeated
    ("weak_low_entropy", "Passw0rd!Passw0rd!"),           # a repeated block with enough variety
    ("weak_low_entropy", "ab-cd-ba-dc-ca-bd-ac-db-ad"),   # enough bits, too few distinct
    ("weak_low_entropy", "aaaaaaaaaaaaaa-bcd7"),         # enough distinct, too few bits
    # the ends a sentence would give it do not count: neither do they make a weak one strong
    ("weak_short", "zq-short-9!?.,;:!?.,"),
    ("weak_digits_only", "1234567890123456789!"),
    ("weak_single_word", "incomprehensibilities."),
    ("weak_punctuation_only", "?!.,;:?!.,;:?!.,;:"),
    ("ok", "zq-strong-synthetic-2026!"),
    ("keyword_not_configured", None),
    ("keyword_not_configured", "   "),
    ("keyword_not_configured", 7),
    ("ok", "zq-strong-synthetic-2026"),
    ("ok", "saddle clamp battery proper12"),              # four words and a number
    ("ok", "bananas-cabanas-ananases-nanaba"),            # the least varied phrase we could build
])
def test_the_strength_is_a_closed_class(cls, value):
    assert keyword_strength(value) == cls and cls in STRENGTH_CLASSES


def test_the_thresholds_are_written_and_the_value_is_stripped():
    assert (MIN_KEYWORD_CHARS, MIN_DISTINCT_CHARS, MIN_ENTROPY_BITS) == (16, 6, 48.0)
    assert keyword_strength("ab-cd-ef-gh-ij-k") == "ok"                  # 16
    assert keyword_strength("ab-cd-ef-gh-ij-") == "weak_short"           # 15
    assert keyword_strength("   ab-cd-ef-gh-ij-   ") == "weak_short"
    assert low_entropy("abcde") and not low_entropy("ab-cd-ef-gh-ij-k")
    assert low_entropy("a")                                               # no block to repeat


# ── the mask ─────────────────────────────────────────────────────────────────────────────

KW = "zqkw-harrow-host3"
PHRASE = "marble river copper lantern"
DASHED = "marble-river-copper-lantern"


def _fullwidth(s: str) -> str:
    return "".join(chr(ord(c) + 0xFEE0) if "!" <= c <= "~" else c for c in s)


def test_the_configured_keyword_is_stripped_and_every_occurrence_goes():
    assert mask_decision_keyword(f"approve {KW}", secret=f"  {KW} \t") == "approve "
    assert carries_decision_keyword(f"x{KW} and {KW}", secret=KW)   # the first is no whole token
    assert mask_decision_keyword(f"{KW} a {KW.upper()} b", secret=KW) == " a  b"


@pytest.mark.parametrize("variant", [
    _fullwidth(KW), _fullwidth(KW.upper()), KW.title(),
    "zq\u200bkw-harrow-host3", "zqkw-har\u200drow-host3", "zqkw-harrow\u200c-host3",
    "zqkw-\u200fharrow-host3", "zqkw\u200e-harrow-host3", "\u202ezqkw-harrow-host3\u202c",
    "zqkw-har\u2066row\u2069-host3", "zqkw-harrow\ufeff-host3", "zqkw-har\u00adrow-host3",
    "zqkw-h\u00e1rrow-host3", "zqkw-ha\u0301rrow-host3",       # an accent it does not have
    "zqkw\u2014harrow\u2010host3",
    KW + "2", "7" + KW, KW + "\uff12", KW + "_",
], ids=["fullwidth", "fullwidth_upper", "title", "zwsp", "zwj", "zwnj", "rtl_mark", "lrm",
        "bidi_override", "bidi_isolate", "bom", "soft_hyphen", "accent", "combining_accent",
        "unicode_dashes", "digit_after", "digit_before", "fullwidth_digit_after", "underscore"])
def test_every_variant_is_caught_and_masked(variant):
    text = f"approve 1 {variant} please"
    assert carries_decision_keyword(text, secret=KW)
    masked = mask_decision_keyword(text, secret=KW)
    assert not carries_decision_keyword(masked, secret=KW)
    assert masked.startswith("approve 1 ") and masked.endswith(" please"), masked
    assert "zq" not in masked and "ow" not in masked and "ｚ" not in masked, masked


@pytest.mark.parametrize("written,secret", [
    ("zq-\ufb01go-host3", "zq-figo-host3"), ("zq-figo-host3", "zq-\ufb01go-host3"),   # ligature
    ("zq-avo\u0301-host3", "zq-av\u00f3-host3"), ("zq-av\u00f3-host3", "zq-avo\u0301-host3"),
    ("zq-stra\u00dfe-3", "zq-STRASSE-3"), ("zq-host3-cafe\u0301", "zq-host3-caf\u00e9"),
])
def test_the_fold_is_the_same_on_both_sides(written, secret):
    assert mask_decision_keyword(f"approve {written} now", secret=secret) == "approve  now"


@pytest.mark.parametrize("variant", [
    "marble.  river copper lantern", "marble\nriver copper lantern", "marble\triver copper lantern",
    "marble   river  copper lantern", "marble, river; copper lantern",
    "marble\u00a0river copper lantern",
    f"marble{ZWSP}river copper lantern", f"marble{ZWSP}river{ZWSP}copper{ZWSP}lantern",
    f"marble{ZWSP}{ZWSP}river copper lantern", f"marble.{ZWSP}river copper lantern",
    f"mar{ZWSP}ble river copper lantern",                 # …and a ZWSP INSIDE a word folds away
], ids=["stop_two_spaces", "line_break", "tab", "runs", "punct_with_space", "nbsp", "zwsp",
        "every_zwsp", "zwsp_run", "zwsp_after_stop", "zwsp_inside"])
def test_a_phrase_with_other_separators_is_caught(variant):
    assert mask_decision_keyword(f"approve {variant} now", secret=PHRASE) == "approve  now"


def test_a_unicode_dash_is_the_hyphen_on_both_sides():
    dashes = "marble\u2013river-copper\u2015lantern"
    assert mask_decision_keyword(f"approve {dashes}", secret=DASHED) == "approve "
    assert mask_decision_keyword(f"approve {DASHED}", secret=dashes) == "approve "


@pytest.mark.parametrize("text,secret", [
    (f"approve {KW}x", KW), (f"approve x{KW}", KW),        # a LETTER beside it: another word
    (f"approve {KW[:-1]}", KW), ("approve zqkw harrow host3", KW),
    ("approve zqkw-harrows-host3", KW), ("the harrow of host3 was reviewed", KW),
    ("approve marbleriver copper lantern", PHRASE),        # a separator missing
    ("approve marble.river copper lantern", PHRASE),       # punctuation with NO space is no space
    (f"approve {PHRASE}", DASHED), (f"approve {DASHED}", PHRASE),   # a hyphen is not a space
    ("approve marble river copper", PHRASE), (f"good morning{ZWSP}all", PHRASE), ("", KW),
])
def test_control_what_is_not_the_keyword_is_untouched(text, secret):
    assert not carries_decision_keyword(text, secret=secret)
    assert mask_decision_keyword(text, secret=secret) == text


@pytest.mark.parametrize("secret", [*NOT_A_SECRET, ZWSP], ids=repr)
def test_no_keyword_configured_masks_nothing(secret):
    text = f"approve {KW} {ZWSP}7"
    assert not carries_decision_keyword(text, secret=secret)
    assert mask_decision_keyword(text, secret=secret) == text


def test_two_occurrences_in_the_two_readings_of_a_zwsp_are_both_removed():
    text = f"marble{ZWSP}river copper lantern and mar{ZWSP}ble river copper lantern"
    assert mask_decision_keyword(text, secret=PHRASE) == " and "


def test_occurrences_that_touch_are_all_removed():
    assert mask_decision_keyword("a 77-77-77 b", secret="77") == "a -- b"
    assert mask_decision_keyword("a 7-7-7 b", secret="7-7") == "a -7 b"      # they overlap


# ── the punctuation at its ends ──────────────────────────────────────────────────────────

@pytest.mark.parametrize("secret", [KW + "!", KW + "?!", "." + KW, "!" + KW + ".", KW + "\uff01",
                                    KW + "\u2026", f" {KW} . "], ids=repr)
@pytest.mark.parametrize("text", [
    "approve {} please", "approve {}, please", "{} approve", "approve\n{}\nplease", "approve {}",
    "approve: {}; please", "approve ({}) please", "approve {}?! please", "approve . {} . please",
])
def test_a_keyword_is_found_whatever_punctuation_ends_it(secret, text):
    """With its own punctuation, with none, and with a sentence's: the same word."""
    for written in (secret.strip(), KW):
        said = text.format(written)
        assert carries_decision_keyword(said, secret=secret), said
        masked = mask_decision_keyword(said, secret=secret)
        assert not carries_decision_keyword(masked, secret=secret)
        assert "zq" not in masked and "host" not in masked, masked


@pytest.mark.parametrize("text,masked", [
    (f"approve {KW}! please", "approve  please"),         # its own goes with it…
    (f"approve {KW}!! please", "approve ! please"),       # …the sentence's stays
    (f"approve {KW}, please", "approve , please"),
    (f"approve {KW}\u200b! please", "approve  please"),   # with something unseen before it
    (f"approve {KW}!", "approve "), (f"{KW}!", ""), (f"approve {KW}", "approve "),
])
def test_the_keywords_own_punctuation_goes_with_it(text, masked):
    assert mask_decision_keyword(text, secret=KW + "!") == masked
    assert mask_decision_keyword(text[::-1], secret=(KW + "!")[::-1]) == masked[::-1]


def test_a_phrase_that_ends_in_punctuation():
    for secret in (PHRASE + ".", "marble, river copper; lantern!"):
        for said in (PHRASE, "marble. river, copper  lantern.", PHRASE.upper() + "!"):
            assert mask_decision_keyword(f"approve {said} now", secret=secret).split()[-1] == "now"
            assert not carries_decision_keyword(
                mask_decision_keyword(f"approve {said} now", secret=secret), secret=PHRASE)


@pytest.mark.parametrize("secret", ONLY_PUNCTUATION, ids=repr)
def test_punctuation_is_never_taken_out_of_a_text(secret):
    """What the comparison calls «not configured» the mask does too: an hour range keeps its
    hyphen."""
    for text in (f"approve {KW}. Really?! {secret}", secret, "open 10-11h, 14\u201315h - or 9\u22128"):
        assert not carries_decision_keyword(text, secret=secret)
        assert mask_decision_keyword(text, secret=secret) == text


# ── what no screen shows ─────────────────────────────────────────────────────────────────

#: One of each kind, by name: marks with and without a combining class, enclosing marks,
#: variation selectors of the three blocks, controls, fillers, tags, unassigned ignorables.
UNSEEN = ["\u0301", "\u034f", "\u0489", "\u20dd", "\u20e3", "\ufe00", "\ufe0f", "\U000e0100",
          "\u180b", "\x00", "\x07", "\x1b", "\x7f", "\x80", "\x9f", "\u200b", "\u200d", "\ufeff",
          "\u3164", "\uffa0", "\u115f", "\u1160", "\u2800", "\x1c", "\x1f", "\x0b", "\x85",
          "\u2028", "\U000e0041", "\u2065", "\ufff0", "\U000e0fff", "\U0001d159", "\ufffc",
          "\U0001d165", "\u302e", "\u0903"]


@pytest.mark.parametrize("ch", UNSEEN, ids=lambda c: f"U+{ord(c):04X}")
def test_a_character_no_screen_shows_hides_nothing(ch):
    """Inside a word, at each of its ends, after every letter of it, and in the configured keyword
    itself."""
    for written in (KW[:4] + ch + KW[4:], KW[:9] + ch * 3 + KW[9:], ch + KW, KW + ch,
                    ch.join(KW), ch.join(KW.upper())):
        text = f"approve {written} please"
        assert carries_decision_keyword(text, secret=KW)
        masked = mask_decision_keyword(text, secret=KW)
        assert not carries_decision_keyword(masked, secret=KW)
        assert masked.replace(ch, "") == "approve  please"
    assert mask_decision_keyword(f"approve {KW} please", secret=ch.join(KW)) == "approve  please"
    # beside the space of a phrase, and with the punctuation there
    for gap in (" " + ch, ch + " ", " " + ch + " ", "," + ch + " ", ch + ". " + ch):
        text = "approve " + PHRASE.replace(" ", gap) + " now"
        assert mask_decision_keyword(text, secret=PHRASE).replace(ch, "") == "approve  now"


@pytest.mark.parametrize("ch", ["\u200b", "\u3164", "\uffa0", "\u115f", "\u2800", "\x1c", "\x0b",
                                "\x85", "\u2029", "\n", "\r", "\U0001d159", "\ufffc"],
                         ids=lambda c: f"U+{ord(c):04X}")
def test_a_gap_is_read_both_ways_occurrence_by_occurrence(ch):
    """Drawn as nothing on one screen and as a gap on another: between two words, inside one, and
    both in the SAME occurrence."""
    for written in (PHRASE.replace(" ", ch), f"mar{ch}ble river copper lantern",
                    f"mar{ch}ble{ch}river copper lan{ch}tern", f"marble.{ch}river{ch},copper lantern"):
        assert mask_decision_keyword(f"approve {written} now", secret=PHRASE) == "approve  now"
    # control: a gap does not join what a phrase does not have
    assert not carries_decision_keyword(f"marble{ch}copper lantern", secret=PHRASE)
    assert not carries_decision_keyword(f"marble{ch}s river copper lantern", secret=PHRASE)


@pytest.mark.parametrize("br", ["\n", "\r", "\r\n", "\n\n"], ids=repr)
def test_a_line_break_inside_a_keyword_hides_nothing(br):
    """A screen, or whoever copies a line too long for it, breaks a keyword written without
    spaces."""
    for written in (KW[:4] + br + KW[4:], KW[:5] + br + KW[5:], KW[:9] + br + KW[9:], br.join(KW)):
        assert carries_decision_keyword(f"approve {written} now", secret=KW)
        assert mask_decision_keyword(f"approve {written} now", secret=KW) == "approve  now"
        assert mask_decision_keyword(f"approve {KW} now", secret=written) == "approve  now"
    # a break AROUND it is the text's, and so is the punctuation on the other line
    assert mask_decision_keyword(f"approve{br}{KW}{br}now", secret=KW) == f"approve{br}{br}now"
    for secret in ("." + KW, KW + "!"):
        assert mask_decision_keyword(f"Done.{br}{KW}{br}! now", secret=secret) == f"Done.{br}{br}! now"
    # control: a list is not a keyword its lines do not write
    for text in (f"zqkw{br}harrow{br}host3", f"zqkw{br}- harrow{br}- host3"):
        assert mask_decision_keyword(text, secret=KW) == text


def _category(*names: str) -> "list[str]":
    return [ch for ch in map(chr, range(0x110000)) if unicodedata.category(ch) in names]


def test_every_dash_is_the_hyphen():
    """The whole category, and the hyphens, dashes and minus signs Unicode files elsewhere."""
    dashes = _category("Pd")
    assert len(dashes) >= 25 and {"-", "\u2013", "\ufe58", "\uff0d"} <= set(dashes)
    for ch in [*dashes, *"\u02d7\u2043\u2053\u207b\u208b\u2212\u2796\u2e43"]:
        written, name = KW.replace("-", ch), f"U+{ord(ch):04X}"
        assert mask_decision_keyword(f"approve {written} now", secret=KW) == "approve  now", name
        assert mask_decision_keyword(f"approve {KW} now", secret=written) == "approve  now", name
        assert only_punctuation(ch), name
    for ch in "~+=_/\u30fc\u4e00":                          # control: drawn close to one, and none
        assert not carries_decision_keyword(f"approve {KW.replace('-', ch)} now", secret=KW), ch


def test_every_mark_hides_nothing():
    marks = _category("Mn", "Mc", "Me")
    assert len(marks) > 2000 and {"\u0301", "\u0903", "\u20dd", "\U0001d165"} <= set(marks)
    for ch in marks:
        text = f"approve {KW[:4]}{ch}{KW[4:]} now"
        assert mask_decision_keyword(text, secret=KW) == "approve  now", f"U+{ord(ch):04X}"
        assert mask_decision_keyword("approve " + PHRASE.replace(" ", f" {ch} ") + " now",
                                     secret=PHRASE) == "approve  now", f"U+{ord(ch):04X}"


# ── read again until nothing is left ─────────────────────────────────────────────────────

def _around(phrase: str, times: int) -> str:
    """``phrase`` written inside itself ``times`` times: taking one out makes the next."""
    head, tail = phrase.split(" ", 1)
    return (head + " ") * times + phrase + (" " + tail) * times


def test_the_mask_reads_the_text_again_until_nothing_is_left():
    assert mask_decision_keyword(f"marble {PHRASE} river copper lantern", secret=PHRASE) == ""
    for times in range(MAX_MASK_PASSES):
        text = f"approve {_around(PHRASE, times)} now"
        assert mask_decision_keyword(text, secret=PHRASE) == "approve  now"


def test_a_text_built_to_outlast_the_mask_is_given_up_whole():
    assert MAX_MASK_PASSES == 8
    for times in (MAX_MASK_PASSES, MAX_MASK_PASSES + 1, 200):
        text = f"approve {_around(PHRASE, times)} now"
        assert mask_decision_keyword(text, secret=PHRASE) == ""


def test_what_the_mask_returns_never_carries_the_keyword():
    """The promise, on texts put together from pieces of the keyword and what could hide it."""
    rng = random.Random(7)
    for secret in (KW, KW + "!", PHRASE, "..kw a,", "7-7", "a.b c"):
        pieces = [secret, secret[:3], secret[3:], secret.split()[0], secret.split()[-1], " ", ".",
                  "!", "\u200b", "\u0301", "\ufe0f", "\x00", "\u3164", "-", "x", "\uff0c "]
        found = 0
        for _ in range(3000):
            text = "".join(rng.choice(pieces) for _ in range(rng.randint(1, 12)))
            found += carries_decision_keyword(text, secret=secret)
            assert not carries_decision_keyword(
                mask_decision_keyword(text, secret=secret), secret=secret), (secret, text)
        assert found > 300, secret                        # the control: there was something to find


def test_a_long_text_costs_its_length():
    """No run of separators is read more than once, however long."""
    for run in (".", " ", "\u200b", ".\u200b", "\u0301", "marble ", "\u200b."):
        text = run * 60_000
        started = time.process_time()
        assert mask_decision_keyword(text, secret=PHRASE) == text
        assert time.process_time() - started < 10, repr(run)


def test_what_is_not_text_is_neither_read_nor_raised_on():
    class Unreadable(str):
        def __len__(self):
            raise RuntimeError(KW)
    for value in (None, 7, [KW], KW.encode()):
        assert carries_decision_keyword(value, secret=KW) is False
        assert mask_decision_keyword(value, secret=KW) is value
    broken = Unreadable("x")
    assert carries_decision_keyword(broken, secret=KW) is False
    assert mask_decision_keyword(broken, secret=KW) is broken


def test_the_mask_logs_nothing_and_prints_nothing(caplog, capsys):
    caplog.set_level(1)
    for text in (f"approve {KW}", "nothing", None):
        carries_decision_keyword(text, secret=KW)
        mask_decision_keyword(text, secret=KW)
    keyword_strength(KW)
    out = capsys.readouterr()
    assert caplog.records == [] and out.out == out.err == ""


def test_the_fold_is_the_packages_one_fold():
    """Written in this vertical because it imports no sibling; the copies must not drift."""
    from cogno_praxis.scheduler.names import _fold as scheduler_fold
    rng = random.Random(0)
    alphabet = "aeiouçãõáéíóúñßøłİıﬁ ’-ÆŒ李€–ᴬϒ℃𝐉𝐨Σς٣" + "\u0301" + "abcXYZ019"
    corpus = ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 12)))
              for _ in range(20_000)]
    assert [kw._fold(t) for t in corpus] == [scheduler_fold(t) for t in corpus]
