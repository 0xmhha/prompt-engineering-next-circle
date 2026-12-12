"""Per-case verdicts and the adoption line (handbook 9-4, skill-ab design "Verdict")."""

from collections.abc import Mapping, Sequence
from typing import Final

A_WINS: Final = "A wins"
B_WINS: Final = "B wins"
TIE: Final = "Tie"
TIE_UNSTABLE: Final = "Tie, unstable"
HOLD: Final = "Hold"


def case_verdict(k_a: int, k_b: int, n: int) -> str:
    """k_a and k_b are the runs out of n that passed every grader."""
    if k_a > k_b:
        return A_WINS
    if k_b > k_a:
        return B_WINS
    if k_a == n:
        return TIE
    if k_a == 0:
        return HOLD
    return TIE_UNSTABLE


def adoption(verdicts: Mapping[str, str], targets: Sequence[str], layer1_clean: bool) -> tuple[bool, str]:
    """Whether B may be adopted, and why. The person decides; this only states the rule's result."""
    regressions = [case for case, v in verdicts.items() if v == A_WINS]
    if regressions:
        return False, f"A wins on {', '.join(regressions)}"
    weak = [case for case in targets if verdicts.get(case) not in (B_WINS, TIE)]
    if weak:
        return False, f"target case not improved or not at full pass: {', '.join(weak)}"
    if not layer1_clean:
        return False, "layer 1 did not pass its A/A check, or script output differs; read the differences first"
    return True, "no case wins for A, and every target case wins for B or ties at full pass"
