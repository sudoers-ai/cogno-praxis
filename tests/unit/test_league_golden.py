"""Golden vectors — the companion app's OWN output, frozen here and verified byte for byte.

The other league tests rebuild the wire format inside the test; a bug shared between that
rebuild and the reader would hide. These strings are tokens produced by the app's own encoder
and pasted verbatim: seven delivery tokens (one hero delivers twice), their opening and credit
codes, and the coins each earns per item and per level. This repository is public, so only the
opaque codes and the integer hero tokens travel here — never a name or an e-mail. The dates are
fictional.

Each case: read the delivery token, confirm the hero, award the coins (reading the emitted
opening codes the token names), and check every credit code decodes and re-mints to the same
bytes — including the work credits the awards imply.
"""

from __future__ import annotations

import datetime as dt

import pytest

from cogno_praxis.league.coins import coin_credit, new_credit
from cogno_praxis.league.keys import (
    CreditKind,
    make_credit_code,
    make_opening_code,
    read_credit_code,
    read_opening_code,
    read_delivery,
)

DISC = 'jornada_primeiros_passos'
STEPS = ('1', '2', '3')
CASES = [
    {
        "name": "A_completo_com_3_extras",
        "hero": 622632230,
        "os": [
            "OS-353JEJD3YS8079G7GGA0000007TFN8G",
            "OS-353JEJD3YS8G7B07QGM0Y18007TMR88",
            "OS-353JEJD3YS907H07YH31W2G007V20NM",
            "OS-353JEJD3YS9G7R085HW2T3R007VYAVM"
        ],
        "emitted_credits": [
            [
                "CREDITO-353JEJD3YS8M05000FNGK0G",
                "junior",
                "QUESTION",
                20,
                1003
            ],
            [
                "CREDITO-353JEJD3YS9808R00FPZDPG",
                "mid",
                "EXTRA",
                35,
                1005
            ],
            [
                "CREDITO-353JEJD3YS9408R00FQ4ZER",
                "mid",
                "QUESTION",
                35,
                1006
            ]
        ],
        "deliveries": [
            {
                "token": "LIGA2-353JE-JD3YS-86ZG3-MW007-TC007-TM007-V4007-VW040-C0M0C-06C0H-0CM0P-0HM1W-0A420-0DW27-10M3M-07M3S-0BC3W-0ES7D-RA",
                "arrived": "2027-05-15",
                "per_level": {
                    "beginner": 60,
                    "junior": 109,
                    "mid": 347,
                    "senior": 1080
                },
                "extrato": [
                    20,
                    20,
                    20,
                    40,
                    40,
                    29,
                    140,
                    140,
                    67,
                    360,
                    360,
                    360
                ],
                "total": 1596,
                "works": [
                    [
                        "CREDITO-353JEJD3YS800F2JWTTR8ER",
                        "beginner",
                        60,
                        5433013
                    ],
                    [
                        "CREDITO-353JEJD3YS8G0VFJMX73FT8",
                        "junior",
                        109,
                        15902542
                    ],
                    [
                        "CREDITO-353JEJD3YS902PS6KR79MK0",
                        "mid",
                        347,
                        2530830
                    ],
                    [
                        "CREDITO-353JEJD3YS9G8E352CMCW5G",
                        "senior",
                        1080,
                        6624040
                    ]
                ]
            }
        ]
    },
    {
        "name": "B_so_etapas",
        "hero": 616916721,
        "os": [
            "OS-34RNKF33YS8079G7GGA000000FM8X9W"
        ],
        "emitted_credits": [],
        "deliveries": [
            {
                "token": "LIGA2-34RNK-F33YS-86ZG3-N400F-M8G0G-0G000-000Z5-GG",
                "arrived": "2027-04-15",
                "per_level": {
                    "beginner": 60
                },
                "extrato": [
                    20,
                    20,
                    20
                ],
                "total": 60,
                "works": [
                    [
                        "CREDITO-34RNKF33YS800F2JWTTPGGG",
                        "beginner",
                        60,
                        5433013
                    ]
                ]
            }
        ]
    },
    {
        "name": "C_etapa_antes_do_codigo",
        "hero": 985079164,
        "os": [
            "OS-3TPWEQS3YS8079G7GGA000000QEB6NR"
        ],
        "emitted_credits": [],
        "deliveries": [
            {
                "token": "LIGA2-3TPWE-QS3YS-86ZG3-M400Q-E8G0G-3G300-0353J-EJCDR-9V0",
                "arrived": "2027-04-14",
                "per_level": {
                    "beginner": 60
                },
                "extrato": [
                    20,
                    20,
                    20
                ],
                "total": 60,
                "works": [
                    [
                        "CREDITO-3TPWEQS3YS800F2JWTTJBHR",
                        "beginner",
                        60,
                        5433013
                    ]
                ]
            }
        ]
    },
    {
        "name": "D_codigo_da_turma_e_atraso",
        "hero": 220370238,
        "os": [
            "OS-2D4AAKX3YS8079G7GGA000000Z8B0P8",
            "OS-20000013YS8G7GG7QGM0Y1800Z8HBF4"
        ],
        "emitted_credits": [],
        "deliveries": [
            {
                "token": "LIGA2-2D4AA-KX3YS-86ZG3-NC00Z-8C00Z-8H010-1010X-02V14-R5MG0-16G6E-0",
                "arrived": "2027-05-23",
                "per_level": {
                    "beginner": 60,
                    "junior": 43
                },
                "extrato": [
                    20,
                    20,
                    20,
                    30,
                    13
                ],
                "total": 103,
                "works": [
                    [
                        "CREDITO-2D4AAKX3YS800F2JWTTKGAG",
                        "beginner",
                        60,
                        5433013
                    ],
                    [
                        "CREDITO-2D4AAKX3YS8G0AZJMX78R68",
                        "junior",
                        43,
                        15902542
                    ]
                ]
            }
        ]
    },
    {
        "name": "E_tempo_longo",
        "hero": 40936536,
        "os": [
            "OS-22E2J5H3YS8079G7GGA00000172DC9G",
            "OS-22E2J5H3YS8G7A07QGM0Y180172K3A8"
        ],
        "emitted_credits": [],
        "deliveries": [
            {
                "token": "LIGA2-22E2J-5H3YS-86ZG3-MW017-2C017-2H010-10101-0BX05-FZY00-1R4R1-0",
                "arrived": "2027-04-19",
                "per_level": {
                    "beginner": 60,
                    "junior": 48
                },
                "extrato": [
                    20,
                    20,
                    20,
                    24,
                    24
                ],
                "total": 108,
                "works": [
                    [
                        "CREDITO-22E2J5H3YS800F2JWTTYN6R",
                        "beginner",
                        60,
                        5433013
                    ],
                    [
                        "CREDITO-22E2J5H3YS8G0C7JMX78WDG",
                        "junior",
                        48,
                        15902542
                    ]
                ]
            }
        ]
    },
    {
        "name": "F_duas_entregas",
        "hero": 819112760,
        "os": [
            "OS-3GTANKH3YS8079G7GGA000001EWFKFW",
            "OS-3GTANKH3YS8G7A07QGM0Y1801EWHWC4"
        ],
        "emitted_credits": [],
        "deliveries": [
            {
                "token": "LIGA2-3GTAN-KH3YS-86ZG3-MW01E-WC01E-WH010-10101-02600-00JVW-C",
                "arrived": "2027-04-14",
                "per_level": {
                    "beginner": 60,
                    "junior": 40
                },
                "extrato": [
                    20,
                    20,
                    20,
                    40
                ],
                "total": 100,
                "works": [
                    [
                        "CREDITO-3GTANKH3YS800F2JWTTTTD0",
                        "beginner",
                        60,
                        5433013
                    ],
                    [
                        "CREDITO-3GTANKH3YS8G0A7JMX7BDT8",
                        "junior",
                        40,
                        15902542
                    ]
                ]
            },
            {
                "token": "LIGA2-3GTAN-KH3YS-86ZG3-MW01E-WC01E-WH010-10101-02703-G4304-02G00-08VF0",
                "arrived": "2027-04-18",
                "per_level": {
                    "beginner": 60,
                    "junior": 109
                },
                "extrato": [
                    20,
                    20,
                    20,
                    40,
                    29,
                    40
                ],
                "total": 169,
                "works": [
                    [
                        "CREDITO-3GTANKH3YS8G0V96KR74Y80",
                        "junior",
                        109,
                        2530830
                    ]
                ]
            }
        ]
    }
]


def _d(iso: str) -> dt.date:
    return dt.date.fromisoformat(iso)


@pytest.mark.parametrize("case", CASES, ids=[c["name"] for c in CASES])
def test_golden_case(case):
    hero = case["hero"]
    emitted = [read_opening_code(s) for s in case["os"]]

    # Every opening code belongs to the class or this hero; a class code re-mints byte for byte
    # (a student code cannot be re-minted here without the e-mail, and this repo carries none).
    for o, code in zip(emitted, case["os"]):
        assert o.email_token in (0, hero)
        if o.for_class:
            assert make_opening_code(
                email=None, discipline_id=DISC, level=o.level, opened_on=o.opened_on,
                due_on=o.due_on, hours=o.hours, minutes=o.minutes, hint_pct=o.hint_pct,
                number=o.number) == code

    # Every emitted credit code decodes and re-mints byte for byte.
    for code, level, kind, value, number in case["emitted_credits"]:
        r = read_credit_code(code)
        assert (r.level, r.kind, r.value, r.number, r.email_token) == (
            level, CreditKind[kind], value, number, hero)
        assert make_credit_code(hero=hero, discipline_id=DISC, level=level,
                                kind=CreditKind[kind], value=value, number=number) == code

    credited: dict[str, int] = {}
    for delivery in case["deliveries"]:
        key = read_delivery(delivery["token"], discipline_id=DISC, step_ids=STEPS)
        assert key.hero == hero
        result = coin_credit(key, emitted, arrived_on=_d(delivery["arrived"]))
        assert result.per_level == delivery["per_level"]
        assert [e.coins for e in result.entries] == delivery["extrato"]
        assert result.total == delivery["total"]

        # The work credits this delivery should issue, and only those.
        issued = {}
        for level, total in result.per_level.items():
            decision = new_credit(total, credited.get(level, 0))
            if decision.emit:
                issued[level] = decision.total
                credited[level] = total
        assert {lv: v for lv, _code, v, _n in
                ((w[1], w[0], w[2], w[3]) for w in delivery["works"])} == issued
        for code, level, value, number in delivery["works"]:
            r = read_credit_code(code)
            assert r.level == level and r.value == value and r.email_token == hero
            assert make_credit_code(hero=hero, discipline_id=DISC, level=level,
                                    kind=CreditKind.WORK, value=value, number=number) == code
