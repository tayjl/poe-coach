import pytest

from poecoach.tree.classes import resolve_class


@pytest.mark.parametrize(
    ("ascendancy", "cls"),
    [
        ("Spirit Walker", "Huntress"),
        ("Master at Arms", "Duelist"),
        ("Knight", "Duelist"),
        ("Assassin", "Shadow"),
        ("Infiltrator", "Shadow"),
        ("Martial Artist", "Monk"),
    ],
)
def test_ascendancies_of_the_pinned_tree(ascendancy, cls):
    assert resolve_class(ascendancy) == (cls, ascendancy)


@pytest.mark.parametrize("label", ["Huntress", "Duelist", "Shadow", "Nonsense", ""])
def test_other_labels_pass_through(label):
    assert resolve_class(label) == (label, None)
