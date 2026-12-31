"""Fixture test paired with command.md: `cepa promptcov` reads the ids below.

It is input for the tool, not a test of anything; run-all.sh does not collect it.
"""


def check(name, cond):
    assert cond, name


def main():
    check("[sweep:full-source] reads the whole source", True)
    check("[sweep:solo-wave] an unmeasurable item goes alone", True)
    check("[carry:why] the why is copied", True)
