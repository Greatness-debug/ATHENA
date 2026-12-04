import unittest
from dataclasses import FrozenInstanceError
from threading import Event

from core.ai_provider import AIProvider, ChatMessage, GenerationCancelled


class ChunkProvider(AIProvider):
    """Fake provider that yields a fixed list of chunks."""

    def __init__(self, chunks):
        self.chunks = chunks
        self.produced = 0
        self.closed = False

    def _stream_chunks(self, messages, cancel_event):
        try:
            for chunk in self.chunks:
                self.produced += 1
                yield chunk
        finally:
            self.closed = True


class TestAIProvider(unittest.TestCase):

    def test_provider_requires_stream_method(self):
        class IncompleteProvider(AIProvider):
            pass

        with self.assertRaises(TypeError):
            IncompleteProvider()

    def test_provider_can_generate_response(self):
        class DemoProvider(AIProvider):
            def _stream_chunks(self, messages, cancel_event):
                yield f"Received {len(messages)} messages."

        provider = DemoProvider()
        messages = [ChatMessage(role="user", content="Hello")]

        response = provider.generate(messages)

        self.assertEqual(response, "Received 1 messages.")

    def test_chat_message_is_immutable(self):
        message = ChatMessage(role="user", content="Hello")

        with self.assertRaises(FrozenInstanceError):
            message.content = "Changed"

    def test_stream_yields_chunks_in_order(self):
        provider = ChunkProvider(["Good ", "evening", "."])

        self.assertEqual(
            list(provider.stream([])),
            ["Good ", "evening", "."],
        )

    def test_generate_combines_chunks(self):
        provider = ChunkProvider(["Good ", "evening", "."])

        self.assertEqual(provider.generate([]), "Good evening.")

    def test_empty_stream(self):
        provider = ChunkProvider([])

        self.assertEqual(list(provider.stream([])), [])
        self.assertEqual(provider.generate([]), "")

    def test_cancellation_stops_streaming(self):
        provider = ChunkProvider(["one", "two", "three"])
        cancel = Event()
        stream = provider.stream([], cancel)

        self.assertEqual(next(stream), "one")
        cancel.set()

        with self.assertRaises(GenerationCancelled):
            next(stream)

        self.assertEqual(provider.produced, 1)
        self.assertTrue(provider.closed)

    def test_already_cancelled_never_starts_the_model(self):
        provider = ChunkProvider(["one"])
        cancel = Event()
        cancel.set()

        with self.assertRaises(GenerationCancelled):
            provider.generate([], cancel)

        self.assertEqual(provider.produced, 0)

    def test_provider_that_stops_early_counts_as_cancelled(self):
        class PoliteProvider(AIProvider):
            def _stream_chunks(self, messages, cancel_event):
                cancel_event.set()
                return
                yield

        with self.assertRaises(GenerationCancelled):
            PoliteProvider().generate([], Event())

    def test_non_text_chunk_is_rejected(self):
        with self.assertRaises(TypeError):
            ChunkProvider([123]).generate([])


if __name__ == "__main__":
    unittest.main()
