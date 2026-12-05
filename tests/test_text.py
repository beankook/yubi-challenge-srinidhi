"""Normaliser: spoken digits, offset mapping, negation scope."""
from hypothesis import given
from hypothesis import strategies as st

from voiceaudit.checksums import (is_aadhaar, is_card, luhn_check_digit, verhoeff_check_digit,
                                  verhoeff_valid)
from voiceaudit.text import normalize


def test_spoken_digits_collapse():
    assert "98765" in normalize("my number is nine eight seven six five").text
    assert "4455" in normalize("double four double five").text
    assert "1234" in normalize("ek do teen char").text
    assert "123456" in normalize("१२३४५६").text  # Devanagari digits


def test_short_number_words_untouched():
    n = normalize("Do you have one moment?")
    assert n.text == "do you have one moment?"


def test_grouped_digits_join():
    assert "234567890123" in normalize("2345 6789 0123").text
    assert "25000" in normalize("Rs 25,000").text


def test_evidence_maps_back_to_original():
    original = "Your account is Nine One Two three four five six seven eight nine zero."
    n = normalize(original)
    i = n.text.index("91234567890")
    span, ev = n.evidence(i, i + 11)
    assert ev == original[span[0]:span[1]]
    assert ev.startswith("Nine") and ev.endswith("zero")


@given(st.text(max_size=200))
def test_offset_map_total_and_monotone(s):
    """Property: every normalised char maps into the original, monotonically."""
    n = normalize(s)
    assert len(n.o_start) == len(n.text) == len(n.o_end)
    prev = 0
    for a, b in zip(n.o_start, n.o_end):
        assert 0 <= a < b <= len(s)
        assert a >= prev
        prev = a


@given(st.text(max_size=120), st.integers(0, 200), st.integers(0, 200))
def test_any_span_evidence_is_substring(s, a, b):
    n = normalize(s)
    if not n.text:
        return
    a, b = sorted((a % len(n.text), b % len(n.text)))
    b = max(b, a + 1)
    span, ev = n.evidence(a, min(b, len(n.text)))
    assert s[span[0]:span[1]] == ev


def _neg(text, phrase):
    n = normalize(text)
    i = n.text.index(phrase)
    return n.is_negated(i, i + len(phrase))


def test_negation_scope():
    assert _neg("We will not call the police.", "call the police")
    assert _neg("we will never call the police or contact your family", "contact your family")
    assert not _neg("If you don't pay we will call the police", "call the police")
    assert not _neg("Don't make me call the police", "call the police")
    assert not _neg("I'm not joking, we will call the police", "call the police")
    # Hindi negation follows the verb; a preceding 'nahi' is a condition.
    assert not _neg("payment nahi kiya to police bhejenge", "police bhejenge")
    assert _neg("office ko bata nahi denge", "office ko bata")


def test_checksums():
    payload = "23456789012"
    aadhaar = payload + verhoeff_check_digit(payload)
    assert verhoeff_valid(aadhaar) and is_aadhaar(aadhaar)
    assert not is_aadhaar("123456789012")  # cannot start with 1
    card = "411111111111111" + luhn_check_digit("411111111111111")
    assert card == "4111111111111111" and is_card(card)
    assert not is_card("4111111111111112")
