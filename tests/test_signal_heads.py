"""Testy sygnalizatorów i monitora konfliktów."""
from smart_traffic.devices.signal_head import SignalHeads, find_conflict

OK = {"N": "green", "S": "green", "E": "red", "W": "red"}
BAD = {"N": "green", "S": "red", "E": "green", "W": "red"}


def test_tc16_valid_command_applied():
    """TC-16: poprawny rozkaz jest wykonywany."""
    h = SignalHeads()
    changed, alarm = h.apply({"signals": OK})
    assert changed and alarm is None and h.signals == OK


def test_tc17_conflict_triggers_failsafe_latch():
    """TC-17: kolizyjny rozkaz => migające żółte + alarm; tryb awaryjny trwa do resetu."""
    h = SignalHeads()
    changed, alarm = h.apply({"signals": BAD})
    assert alarm and "KONFLIKT" in alarm
    assert set(h.signals.values()) == {"yellow_blink"} and h.fail_safe
    h.apply({"signals": OK})                # ignorowane
    assert h.fail_safe and set(h.signals.values()) == {"yellow_blink"}
    h.apply({"reset": True})
    h.apply({"signals": OK})
    assert not h.fail_safe and h.signals == OK


def test_tc18_malformed_commands_rejected():
    """TC-18: rozkaz bez wszystkich wlotów lub z nieznanym kolorem jest odrzucany."""
    assert find_conflict({"N": "green"}) is not None
    assert find_conflict({"N": "purple", "S": "red", "E": "red", "W": "red"}) is not None
    assert find_conflict({"N": "yellow", "S": "red", "E": "green", "W": "red"}) is not None
    assert find_conflict({a: "yellow_blink" for a in "NSEW"}) is None
