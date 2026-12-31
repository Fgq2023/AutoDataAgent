"""Boundary and independent-witness checks for the offline retail case."""
import random
from unittest.mock import Mock

import pytest

from research.negative_retail import (
    END, WINDOW, Line, Witnesses, aggregate, load, ordered_index, reference, sql_index, summarize,
)


def row(n, sec, sku="10", customer=7, invoice=None, qty=1, price=1.25):
    return Line(n, str(n) if invoice is None else invoice, sku, qty, sec, price, customer)


def check(rows):
    gold = reference(rows)
    ordered, _ = ordered_index(rows)
    indexed, _ = sql_index(rows)
    assert gold == ordered == indexed
    return gold


def test_boundaries_exclude_same_second_and_invoice_include_final_instant():
    rows = [row(7, 0), row(4, 0), row(5, 1, invoice="4"), row(8, WINDOW+1), row(9, WINDOW)]
    assert check(rows) == {4: Witnesses(9, 9, None)}
    assert check(rows[:-1]) == {4: Witnesses(None, None, None)}
    results, _ = summarize(rows, reference(rows))
    assert results[0]["tied_distinct_invoices"] == 1


def test_january_anchors_only_with_witness_in_march():
    lines = [row(1, -1), row(2, END-1), row(3, END, sku="other"), row(4, END+WINDOW-1)]
    assert check(lines) == {2: Witnesses(3, 4, None)}


def test_any_repurchase_does_not_prove_target_repurchase():
    lines = [row(1, 0), row(2, 2, sku="010"), row(3, 3, sku="Z")]
    answers = check(lines)
    assert answers[1] == Witnesses(2, None, None)
    assert answers[1].status == "no"
    data, _ = summarize(lines, answers)
    assert aggregate(data)["wrong_block"] == 2
    assert aggregate(data)["wrong_block_known_even_with_anonymous"] == 2
    assert not {"customer", "invoice", "row"}.intersection(data[0])


def test_anonymous_buyer_cannot_be_reassigned_or_ignored():
    lines = [row(1, 130), row(2, 131, customer=None), row(3, 132, customer=8)]
    assert check(lines)[1] == Witnesses(None, None, 2)
    assert check(lines)[1].status == "unknown"
    assert check([*lines, row(4, 135)])[1].status == "yes"
    assert check([row(1, 130), row(2, 131, customer=None, invoice="1")])[1].status == "no"


def test_reversed_cancelled_zero_and_free_lines_never_decide():
    rows = [row(1, 1), row(2, 2, invoice="C2"), row(3, 3, qty=-1), row(4, 4, qty=0),
            row(5, 5, price=0), row(6, 6, price=-1), row(7, 7, invoice="c7", customer=None)]
    assert check(rows) == {1: Witnesses(None, None, None)}
    assert check(rows[1:]) == {}


def test_earliest_witness_and_binary_stock_code_identity():
    lines = [row(1, 0, sku="M"), row(7, 3, sku="m"), row(5, 3, sku="M"), row(2, 3, sku="m")]
    assert check(lines)[1] == Witnesses(2, 5, None)


def test_invalid_archive_rejected_before_parse():
    fake = Mock()
    fake.read_bytes.return_value = b"truncated"
    with pytest.raises(ValueError, match="unverified"):
        load(fake)


@pytest.mark.parametrize("seed", [3, 17, 43])
def test_unsorted_rows_with_duplicate_keys(seed):
    rng = random.Random(seed)
    rows = [row(n, rng.choice([0, 100, WINDOW, END-1, END, END+1]),
                sku=rng.choice(["1", "01", "AB", "Ab"]), customer=rng.choice([None, 1, 2]),
                invoice=rng.choice(["I", "J", "K", "C1"]), price=rng.choice([0, 2.3]))
            for n in range(1, 180)]
    rng.shuffle(rows)
    assert check(rows)
