import pytest

from ois_tools.digests import criterion_sha256, normal_form


@pytest.mark.parametrize(
    ("written", "normal"),
    [
        ("Given a\r\nWhen b\r\n", "Given a\nWhen b"),
        ("Given a\rWhen b", "Given a\nWhen b"),
        ("Given a  \nWhen b\t \n", "Given a\nWhen b"),
        ("\n\n  Given a\n\n  When b\n\n\n", "  Given a\n\n  When b"),
        ("Zürich", "Zürich"),
        ("a  b\tc", "a  b\tc"),
        ("", ""),
        (" \n\t\n", ""),
    ],
)
def test_normal_form_of_a_statement(written: str, normal: str) -> None:
    assert normal_form(written) == normal


def test_a_reformatted_statement_has_the_same_criterion_digest() -> None:
    criterion = {"key": "AC-1", "statement": "Given a\nWhen b", "notation": "gherkin",
                 "kind": "functional"}  # fmt: skip
    reformatted = {**criterion, "statement": "Given a  \r\nWhen b\r\n"}
    assert criterion_sha256(reformatted) == criterion_sha256(criterion)


def test_a_reworded_statement_has_another_criterion_digest() -> None:
    criterion = {"key": "AC-1", "statement": "Given a\nWhen b", "notation": "gherkin",
                 "kind": "functional"}  # fmt: skip
    assert criterion_sha256({**criterion, "statement": "Given a\nWhen  b"}) != criterion_sha256(
        criterion
    )
