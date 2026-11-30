"""Synthetic examples with a deliberate Mandarin phoneme collision."""
EXAMPLES = [
    ("TPL-LIN-A", "cmn", ["l", "in2", "q", "ing1"]),
    ("TPL-LIN-B", "cmn", ["l", "in2", "q", "ing1"]),
    ("TPL-LIN-C", "cmn", ["l", "in2", "q", "ing4"]),
    ("TPL-HU-D", "cmn", ["h", "u2", "t", "ao1"]),
    ("TPL-EN-A", "eng", ["j", "ay", "n"]),
    ("TPL-EN-B", "eng", ["j", "ey", "n"]),
    ("TPL-EN-C", "eng", ["m", "ay", "l"]),
]


def seed(conn):
    for row in EXAMPLES:
        conn.execute(
            "INSERT INTO phoneme_exemplars(ref,language,token_sequence) VALUES (%s,%s,%s) ON CONFLICT DO NOTHING",
            row,
        )
