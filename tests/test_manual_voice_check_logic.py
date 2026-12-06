"""The decision logic of the manual voice check (not the check itself, which needs a microphone)."""

import time
from threading import Event

from tests.manual_voice_check import final_verdict, judge_automatic_stop, schedule_automatic_stop


def test_an_unfired_timer_is_inconclusive_never_a_pass_or_fail():
    status, detail = judge_automatic_stop([], time.monotonic())
    assert status == "INCONCLUSIVE"
    assert "another stop event" in detail and "touch no key during step 4" in detail


def test_only_the_checks_own_timer_can_pass_it():
    status, detail = judge_automatic_stop([100.0], 100.25)
    assert status == "PASS" and "0.25s" in detail


def test_the_final_result_never_hides_an_inconclusive_check():
    assert final_verdict([True, True], []) == "PASSED"
    assert final_verdict([True, True], ["automatic stop"]) == "INCONCLUSIVE"
    assert final_verdict([True, False], ["automatic stop"]) == "FAILED"
    assert final_verdict([], []) == "FAILED"


def test_the_timer_stops_her_once_after_the_delay():
    started, abort, stamp, stops = Event(), Event(), [], []
    timer = schedule_automatic_stop(started, stamp, lambda: stops.append(1), abort, delay=0.05)
    started.set()
    timer.join(2)
    assert len(stamp) == 1 and stops == [1]


def test_an_aborted_timer_never_stops_anything_later():
    started, abort, stamp, stops = Event(), Event(), [], []
    timer = schedule_automatic_stop(started, stamp, lambda: stops.append(1), abort, delay=0.3)
    abort.set()  # the turn ended some other way
    started.set()
    timer.join(2)
    assert stamp == [] and stops == []


def test_a_timer_waiting_for_sound_ends_promptly_when_the_turn_ends_first():
    started, abort, stamp, stops = Event(), Event(), [], []
    timer = schedule_automatic_stop(started, stamp, lambda: stops.append(1), abort, delay=0.3)
    abort.set()  # no sound was ever made
    timer.join(2)
    assert not timer.is_alive() and stamp == [] and stops == []
