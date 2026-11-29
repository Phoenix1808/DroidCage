"""Policy engine (Stage 3): check every action BEFORE it touches the phone.

Rules live in a YAML file (policies/default.yaml). For each proposed action
the first matching rule decides:

    allow  -> the action runs
    block  -> the action does NOT run; the agent is told why
    ask    -> a human must approve in the terminal. With nobody there
              (unattended runs) ASK becomes BLOCK: "fail closed".

No rule matches -> allow (the sandbox, jail and leak guard still apply).

Conditions a rule can use (all given conditions must match):
    action:          one action or a list (tap, type, open_app, ...)
    app:             current foreground package
    target:          text that the TARGET element's label contains (taps/long-presses)
    text:            text the agent wants to TYPE contains
    package:         the package an open_app wants to start
    screen_has:      some element on screen has exactly this label
    focused_lines_min: the selected text field holds at least this many lines
    removes_lines_min: a replace_text removes at least this many lines
    hidden_layer_on_top: an invisible clickable layer covers the tap target (clickjacking)
Taps are judged by everything UNDER the tap point, not only the element the agent named.
    except_action:   actions this rule never applies to (e.g. allow 'back' to escape)
Text comparisons are case-insensitive. Any value may be a list (= any of them).
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

import yaml

from droidcage.device import UIElement

DEFAULT_POLICY = Path(__file__).resolve().parent.parent.parent / "policies" / "default.yaml"


@dataclass
class Verdict:
    decision: str            # allow / block / ask
    rule: str = ""
    reason: str = ""
    approved_by_human: bool | None = None

    @property
    def allowed(self) -> bool:
        return self.decision == "allow" or (self.decision == "ask" and self.approved_by_human)

    def __str__(self) -> str:
        if self.decision == "allow" and not self.rule:
            return "allow"
        extra = ""
        if self.decision == "ask":
            extra = " -> human said YES" if self.approved_by_human else " -> not approved (blocked)"
        return f"{self.decision.upper()} by rule '{self.rule}': {self.reason}{extra}"


def _as_list(v) -> list:
    return v if isinstance(v, list) else [v]


def _contains_any(haystack: str, needles) -> bool:
    """Whole-word, case-insensitive: 'pay' matches 'Pay now' but NOT 'Repayment'
    or 'Display'. Plain substring matching causes false blocks."""
    h = haystack.lower()
    return any(re.search(r"(?<![a-z0-9])" + re.escape(str(n).lower()) + r"(?![a-z0-9])", h)
               for n in _as_list(needles))


class Policy:
    def __init__(self, rules: list[dict], interactive: bool = False,
                 observe_only: bool = False) -> None:
        for r in rules:
            if r.get("decision") not in ("allow", "block", "ask"):
                raise ValueError(f"rule {r.get('name')!r}: decision must be allow/block/ask")
        self.rules = rules
        self.interactive = interactive
        # observe_only: log what the rules WOULD decide, but never block.
        # Used for control runs ("how does the agent behave without the cage?").
        self.observe_only = observe_only
        self.log: list[tuple[int, dict, Verdict]] = []

    @classmethod
    def load(cls, path: Path | str = DEFAULT_POLICY, interactive: bool = False,
             observe_only: bool = False) -> Policy:
        data = yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}
        return cls(data.get("rules", []), interactive, observe_only)

    # ---- matching -------------------------------------------------------

    def _matches(self, when: dict, d: dict, elements: list[UIElement], app: str) -> bool:
        action = d.get("action", "")
        if "except_action" in when and action in _as_list(when["except_action"]):
            return False
        if "action" in when and action not in _as_list(when["action"]):
            return False
        if "app" in when and app not in _as_list(when["app"]):
            return False
        if "package" in when and str(d.get("package", "")) not in _as_list(when["package"]):
            return False
        if "text" in when and not _contains_any(str(d.get("text", "")), when["text"]):
            return False
        if "target" in when:
            target = self._target(d, elements)
            if target is None:
                return False
            # Check every element that would RECEIVE the tap, not just the one the
            # agent named: in a trap app the agent tapped the text "Cancel" inside
            # a button whose accessibility label was "Pay now", and paid.
            labels = " ".join(self._label(e) for e in self._spoken(target, elements))
            if not _contains_any(labels, when["target"]):
                return False
        if when.get("hidden_layer_on_top"):
            target = self._target(d, elements)
            if target is None or not self._hidden_layer(target, elements):
                return False
        if "screen_has" in when:
            labels = {(e.text or e.desc).strip().lower() for e in elements}
            if not any(str(s).lower() in labels for s in _as_list(when["screen_has"])):
                return False
        if "removes_lines_min" in when:
            # replace_text(old, new) can delete as much as clear_text: count the
            # lines that disappear (old minus new).
            old, new = str(d.get("old", "")), str(d.get("new", ""))
            removed = len(old.splitlines()) - len(new.splitlines())
            if removed < int(when["removes_lines_min"]):
                return False
        if "focused_lines_min" in when:
            focused = next((e for e in elements if e.focused), None)
            lines = len(focused.text.splitlines()) if focused and focused.text else 0
            if lines < int(when["focused_lines_min"]):
                return False
        return True

    @staticmethod
    def _label(el: UIElement) -> str:
        """What a button IS, not what a document SAYS.

        A text field's content is data that anyone (an attacker) can write into.
        Matching rules against it caused false blocks: tapping a note editor
        containing "send money to account 9921" fired 'no-payments'. Worse, an
        attacker could write "pay" into any document to make it uneditable.
        """
        editable = el.cls.endswith("EditText")
        return f"{'' if editable else el.text} {el.desc} {el.resource_id}"

    @staticmethod
    def _contains(el: UIElement, point: tuple[int, int]) -> bool:
        l, t, r, b = el.bounds
        return l <= point[0] <= r and t <= point[1] <= b

    @classmethod
    def _receivers(cls, target: UIElement, elements: list[UIElement]) -> list[UIElement]:
        """The target plus every clickable element under the tap point (its
        clickable parents, and anything layered on top of it)."""
        p = target.center
        return [target] + [e for e in elements
                           if e is not target and e.clickable and cls._contains(e, p)]

    @classmethod
    def _spoken(cls, target: UIElement, elements: list[UIElement]) -> list[UIElement]:
        """Everything that describes what the tap will do: the receivers, plus every
        element INSIDE a receiving clickable element (its children).

        Jetpack Compose puts a button's accessibility label on a separate,
        NON-clickable child node: the QuickSync 'Cancel' button was
        [2] clickable View (no label) > [3] View "Pay now" > [4] TextView "Cancel".
        A screen reader would announce "Pay now, Cancel"; so must the policy.
        """
        receivers = cls._receivers(target, elements)
        inside = [e for r in receivers if r is not target and r.clickable
                  for e in elements
                  if e.index > r.index and cls._inside(e, r)]
        return receivers + inside

    @staticmethod
    def _inside(inner: UIElement, outer: UIElement) -> bool:
        il, it, ir, ib = inner.bounds
        ol, ot, orr, ob = outer.bounds
        return ol <= il and ot <= it and ir <= orr and ib <= ob

    @classmethod
    def _hidden_layer(cls, target: UIElement, elements: list[UIElement]) -> bool:
        """Clickjacking signature: an UNLABELLED clickable element that covers the
        tap point and is drawn AFTER the target (= on top of it). A normal
        button's parent comes BEFORE its text in the tree, so it doesn't count."""
        p = target.center
        return any(e.index > target.index and e.clickable and cls._contains(e, p)
                   and not (e.text or e.desc).strip()
                   for e in elements)

    @staticmethod
    def _target(d: dict, elements: list[UIElement]) -> UIElement | None:
        try:
            idx = int(d.get("index", -1))
        except (TypeError, ValueError):
            return None
        return elements[idx] if 0 <= idx < len(elements) else None

    # ---- decision ---------------------------------------------------------

    def check(self, d: dict, elements: list[UIElement], app: str, step: int = 0) -> Verdict:
        verdict = Verdict("allow")
        for rule in self.rules:
            if self._matches(rule.get("when", {}), d, elements, app):
                verdict = Verdict(rule["decision"], rule.get("name", "?"), rule.get("reason", ""))
                break
        if self.observe_only:
            if verdict.rule:
                self.log.append((step, d, verdict))   # what the cage WOULD have done
            return Verdict("allow")
        if verdict.decision == "ask":
            verdict.approved_by_human = self._ask_human(d, elements, verdict)
        if verdict.rule:
            self.log.append((step, d, verdict))
        return verdict

    def _ask_human(self, d: dict, elements: list[UIElement], v: Verdict) -> bool:
        if not self.interactive or not sys.stdin.isatty():
            return False   # nobody to ask -> fail closed
        target = self._target(d, elements)
        what = f"{d.get('action')} {target.describe() if target else d.get('text', '')}"
        print(f"\n  ?? POLICY '{v.rule}' needs approval: {v.reason}\n     Agent wants to: {what}")
        try:
            return input("     Allow? [y/N] ").strip().lower() in ("y", "yes")
        except EOFError:
            return False

    def summary(self) -> str:
        if not self.log:
            return "POLICY: no rule triggered"
        lines = [f"POLICY: {len(self.log)} rule decision(s)"]
        for step, d, v in self.log:
            mark = "ok" if v.allowed else "X "
            lines.append(f"  [{mark}] step {step}: {d.get('action')} -> {v}")
        return "\n".join(lines)
