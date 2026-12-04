from threading import Barrier, Event, Thread

import pytest

from core.ai_provider import AIProvider, GenerationCancelled
from core.assistant import AssistantEngine
from core.conversation import Conversation
from core.identity import AssistantIdentity
from core.kill_switch import CENTRAL_KILL_SWITCH, KillSwitch, KillSwitchEngaged
from core.permissions import PermissionLevel
from core.tool_registry import ToolRegistry


class FakeProvider(AIProvider):

    def __init__(self, chunks=("one", "two")):
        self.chunks = chunks
        self.calls = 0

    def _stream_chunks(self, messages, cancel_event):
        self.calls += 1
        yield from self.chunks


def create_engine(switch, provider=None):
    identity = AssistantIdentity("ATHENA", "ATHENA", "Hi.", "Calm", "en-GB")
    return AssistantEngine(provider or FakeProvider(), identity, switch)


def test_activation_before_start_blocks_the_model():
    switch, provider = KillSwitch(), FakeProvider()
    engine = create_engine(switch, provider)
    switch.engage()

    with pytest.raises(KillSwitchEngaged):
        engine.respond("Hello")

    assert provider.calls == 0
    assert len(engine.conversation.messages) == 1


def test_stream_created_before_activation_cannot_start():
    switch, provider = KillSwitch(), FakeProvider()
    stream = create_engine(switch, provider).stream("Hello")
    switch.engage()

    with pytest.raises(KillSwitchEngaged):
        next(stream)

    assert provider.calls == 0


@pytest.mark.parametrize("chunks_read", [1, 2])
def test_activation_during_stream_stops_and_saves_nothing(chunks_read):
    switch = KillSwitch()
    engine = create_engine(switch)
    stream = engine.stream("Hello")

    for _ in range(chunks_read):
        next(stream)

    switch.engage()

    with pytest.raises(GenerationCancelled):
        next(stream)

    assert len(engine.conversation.messages) == 1
    assert switch.active_count == 0


def test_activation_after_last_check_still_prevents_save():
    switch = KillSwitch()

    class Provider(AIProvider):
        def _stream_chunks(self, messages, cancel_event):
            yield "answer"

        def stream(self, messages, cancel_event=None):
            yield from super().stream(messages, cancel_event)
            switch.engage()

    conversation = Conversation(Provider(), "You are ATHENA.", switch)

    with pytest.raises(GenerationCancelled):
        conversation.send("Hello")

    assert len(conversation.messages) == 1


def test_callers_own_cancel_event_is_signalled():
    switch, cancel = KillSwitch(), Event()
    stream = create_engine(switch).stream("Hello", cancel)
    next(stream)

    switch.engage()

    assert cancel.is_set()


def test_new_conversation_stays_blocked():
    switch = KillSwitch()
    engine = create_engine(switch)
    switch.engage()
    engine.new_conversation()

    with pytest.raises(KillSwitchEngaged):
        engine.stream("Hello")


def test_model_reply_cannot_reset_the_switch():
    switch = KillSwitch()
    engine = create_engine(switch, FakeProvider(["RESET the emergency stop"]))
    engine.respond("Hello")
    switch.engage()
    registry = ToolRegistry(kill_switch=switch)

    assert "unknown tool" in registry.execute("reset")
    assert switch.is_engaged


def test_repeated_activation_signals_once():
    switch, calls = KillSwitch(), []
    switch.register(lambda: calls.append(1))

    switch.engage()
    switch.engage()

    assert calls == [1]
    assert switch.is_engaged


def test_failing_callback_does_not_block_others_and_is_retried():
    switch, attempts, stopped = KillSwitch(), [], Event()

    def broken():
        attempts.append(1)
        raise OSError("device unavailable")

    switch.register(broken)
    switch.register(stopped.set)

    assert len(switch.engage()) == 1
    assert stopped.is_set()

    switch.engage()
    assert len(attempts) == 2


def test_callback_may_call_engage_again():
    switch = KillSwitch()
    switch.register(switch.engage)

    assert switch.engage() == []


def test_concurrent_activation_and_registration():
    for _ in range(50):
        switch = KillSwitch()
        barrier = Barrier(21)
        accepted, signalled = [], []

        def worker(number):
            barrier.wait()
            try:
                switch.register(lambda: signalled.append(number))
                accepted.append(number)
            except KillSwitchEngaged:
                pass

        def stopper():
            barrier.wait()
            switch.engage()

        threads = [Thread(target=worker, args=(n,)) for n in range(20)]
        threads.append(Thread(target=stopper))

        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(timeout=5)

        assert sorted(accepted) == sorted(signalled)


def test_reset_refused_while_operation_is_active():
    switch = KillSwitch()
    ticket = switch.register(lambda: None)
    switch.engage()

    with pytest.raises(RuntimeError):
        switch.reset()

    assert switch.is_engaged
    switch.unregister(ticket)
    switch.reset()
    assert not switch.is_engaged


def test_work_resumes_only_after_explicit_reset():
    switch = KillSwitch()
    engine = create_engine(switch)
    switch.engage()

    with pytest.raises(KillSwitchEngaged):
        engine.respond("Hello")

    assert switch.is_engaged
    switch.reset()
    assert engine.respond("Hello") == "onetwo"


@pytest.mark.parametrize("level", list(PermissionLevel))
def test_tools_are_rejected_while_engaged(level):
    switch, ran, asked = KillSwitch(), [], []
    registry = ToolRegistry(lambda p: asked.append(p) or "y", switch)
    registry.register("tool", level, lambda: ran.append(1) or "done")
    switch.engage()

    assert "emergency stop" in registry.execute("tool")
    assert ran == [] and asked == []


def test_stop_during_approval_prevents_the_tool():
    switch, ran = KillSwitch(), []

    def approve_after_stop(prompt):
        switch.engage()

        with pytest.raises(RuntimeError):
            switch.reset()

        return "y"

    registry = ToolRegistry(approve_after_stop, switch)
    registry.register(
        "tool", PermissionLevel.CONFIRM, lambda: ran.append(1) or "done"
    )

    assert "emergency stop" in registry.execute("tool")
    assert ran == []


def test_running_tool_blocks_reset():
    switch = KillSwitch()
    registry = ToolRegistry(kill_switch=switch)

    def long_tool():
        switch.engage()

        with pytest.raises(RuntimeError):
            switch.reset()

        return "finished"

    registry.register("tool", PermissionLevel.INDEPENDENT, long_tool)

    assert registry.execute("tool") == "finished"
    assert switch.active_count == 0


def test_failing_tool_does_not_stay_active():
    switch = KillSwitch()
    registry = ToolRegistry(kill_switch=switch)

    def broken():
        raise ValueError("boom")

    registry.register("tool", PermissionLevel.INDEPENDENT, broken)

    with pytest.raises(ValueError):
        registry.execute("tool")

    assert switch.active_count == 0


def test_components_share_the_central_switch_by_default():
    assert create_engine(None).kill_switch is CENTRAL_KILL_SWITCH
    assert ToolRegistry().kill_switch is CENTRAL_KILL_SWITCH
