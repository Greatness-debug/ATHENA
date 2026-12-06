import json
import select
import socket
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Event, Thread, Timer

import pytest

from core import ollama_provider as module
from core.ai_provider import ChatMessage, GenerationCancelled
from core.assistant import AssistantEngine
from core.identity import AssistantIdentity
from core.kill_switch import KillSwitch, KillSwitchEngaged
from core.ollama_provider import (
    ModelNotFound, OllamaError, OllamaProvider, OllamaResponseError,
    OllamaSettings, OllamaTimeout, OllamaUnavailable, load_settings,
)

IDENTITY = AssistantIdentity("ATHENA", "ATHENA", "Hi.", "Calm", "en-GB")
HELLO = [ChatMessage("user", "Hello")]


def part(content="", done=False, **extra):
    message = {"role": "assistant", "content": content}
    message.update(extra.pop("message", {}))
    return {"message": message, "done": done, **extra}


class FakeOllama:
    """A stand-in server. script(fake) decides what it sends back."""

    def __init__(self):
        self.requests = []
        self.script = lambda fake: (fake.send(part("Hi", True)), fake.finish())
        self.disconnected = Event()
        self.release = Event()
        fake = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def do_POST(self):
                length = int(self.headers["Content-Length"])
                fake.requests.append((self.path, json.loads(self.rfile.read(length))))
                fake.handler = self
                self.close_connection = True
                try:
                    fake.script(fake)
                except OSError:
                    fake.disconnected.set()

            def log_message(self, *args):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.server.daemon_threads = True
        Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{self.server.server_address[1]}"

    def start(self, status=200):
        self.handler.send_response(status)
        self.handler.send_header("Transfer-Encoding", "chunked")
        self.handler.send_header("Connection", "close")
        self.handler.end_headers()
        self.handler.wfile.flush()
        self.started = self.handler

    def raw(self, data):
        if getattr(self, "started", None) is not self.handler:
            self.start()
        self.handler.wfile.write(b"%x\r\n%s\r\n" % (len(data), data))
        self.handler.wfile.flush()

    def send(self, item):
        self.raw(json.dumps(item).encode() + b"\n")

    def finish(self):
        self.handler.wfile.write(b"0\r\n\r\n")

    def reply(self, status, body):
        self.handler.send_response(status)
        self.handler.send_header("Content-Length", str(len(body)))
        self.handler.send_header("Connection", "close")
        self.handler.end_headers()
        self.handler.wfile.write(body)

    def wait_for_hangup(self, limit=5):
        end = time.monotonic() + limit
        while time.monotonic() < end and not self.release.is_set():
            readable = select.select([self.handler.connection], [], [], 0.05)[0]
            if readable:
                try:
                    if not self.handler.connection.recv(1):
                        self.disconnected.set()
                        return
                except OSError:
                    self.disconnected.set()
                    return


@pytest.fixture
def fake():
    server = FakeOllama()
    yield server
    server.release.set()
    server.server.shutdown()
    server.server.server_close()


def provider(fake, **settings):
    settings.setdefault("read_timeout", 3)
    return OllamaProvider(OllamaSettings(base_url=fake.url, **settings))


def sends(*items, finish=True):
    def script(fake):
        for item in items:
            fake.send(item)
        if finish:
            fake.finish()
    return script


def silent(fake):
    fake.wait_for_hangup()


def partly(fake):
    fake.send(part("one "))
    fake.wait_for_hangup()


def test_default_settings_are_local_and_match_the_brief():
    chosen = OllamaProvider()
    request = chosen.build_request(HELLO)
    assert (chosen.settings.base_url, chosen.port) == ("http://127.0.0.1:11434", 11434)
    assert request["model"] == "qwen3.5:4b-q4_K_M"
    assert request["stream"] is True and request["think"] is False
    assert request["keep_alive"] == "5m" and request["options"] == {"num_ctx": 4096}
    assert "tools" not in request


def test_request_and_message_conversion(fake):
    messages = [ChatMessage("system", "rules"), ChatMessage("user", "héllo"),
                ChatMessage("assistant", "yes"), ChatMessage("user", "again")]
    provider(fake).generate(messages)
    path, body = fake.requests[0]
    assert path == "/api/chat" and "tools" not in body
    assert body["messages"] == [{"role": m.role, "content": m.content} for m in messages]


def test_pieces_arrive_in_order_as_they_are_sent(fake):
    go = Event()

    def script(f):
        f.send(part("Hel"))
        assert go.wait(3)
        f.send(part("lo"))
        f.send(part("", True, done_reason="stop", eval_count=2, eval_duration=1000))
        f.finish()

    fake.script = script
    chosen = provider(fake)
    stream = chosen.stream(HELLO)
    assert next(stream) == "Hel"
    go.set()
    assert list(stream) == ["lo"]
    assert chosen.last_metrics["eval_count"] == 2
    assert chosen.last_metrics["text_chunks"] == 2


def test_thinking_is_never_returned(fake):
    fake.script = sends(part(message={"thinking": "hidden plan"}), part("Answer", True))
    chosen = provider(fake)
    assert chosen.generate(HELLO) == "Answer"
    assert chosen.last_metrics["thinking_chunks"] == 1


def test_tool_calls_are_ignored(fake):
    call = {"tool_calls": [{"function": {"name": "delete_file", "arguments": {}}}]}
    fake.script = sends(part("Text", message=call), part("", True))
    assert provider(fake).generate(HELLO) == "Text"
    fake.script = sends(part(message=call), part("", True))
    with pytest.raises(OllamaResponseError, match="empty"):
        provider(fake).generate(HELLO)


@pytest.mark.parametrize("items", [(part("", True),), (part("  \n"), part("", True))])
def test_empty_reply_is_an_error(fake, items):
    fake.script = sends(*items)
    with pytest.raises(OllamaResponseError, match="empty"):
        provider(fake).generate(HELLO)


@pytest.mark.parametrize("line", [b"not json\n", b"[1, 2]\n", b"\xff\xfe\n",
                                  b'{"message": "text"}\n',
                                  b'{"message": {"content": 5}}\n'])
def test_malformed_data(fake, line):
    fake.script = lambda f: (f.raw(line), f.finish())
    with pytest.raises(OllamaResponseError, match="unreadable"):
        provider(fake).generate(HELLO)


def test_error_during_the_stream(fake):
    fake.script = sends(part("one"), {"error": "model runner crashed"})
    with pytest.raises(OllamaResponseError, match="runner crashed"):
        provider(fake).generate(HELLO)


def test_missing_model_and_server_error(fake):
    fake.script = lambda f: f.reply(404, b'{"error":"model \'x\' not found"}')
    with pytest.raises(ModelNotFound, match="ollama pull"):
        provider(fake).generate(HELLO)
    fake.script = lambda f: f.reply(500, b'{"error":"out of memory"}')
    with pytest.raises(OllamaResponseError, match="500"):
        provider(fake).generate(HELLO)


def test_redirects_are_not_followed(fake):
    fake.script = lambda f: f.reply(307, b"elsewhere")
    with pytest.raises(OllamaResponseError, match="307"):
        provider(fake).generate(HELLO)
    assert len(fake.requests) == 1


@pytest.mark.parametrize("finish", [True, False])
def test_interrupted_stream(fake, finish):
    fake.script = sends(part("half a"), finish=finish)
    with pytest.raises(OllamaResponseError, match="cut off"):
        provider(fake).generate(HELLO)


def test_ollama_not_running():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    chosen = OllamaProvider(OllamaSettings(base_url=f"http://127.0.0.1:{port}"))
    with pytest.raises(OllamaUnavailable, match="Is it running"):
        chosen.generate(HELLO)


def test_connection_timeout(monkeypatch):
    def slow(self):
        raise TimeoutError("timed out")

    monkeypatch.setattr(module.http.client.HTTPConnection, "connect", slow)
    with pytest.raises(OllamaUnavailable):
        OllamaProvider().generate(HELLO)


@pytest.mark.parametrize("script", [silent, partly])
def test_inactivity_timeout(fake, script):
    fake.script = script
    started = time.monotonic()
    with pytest.raises(OllamaTimeout, match="silent"):
        provider(fake, read_timeout=0.4).generate(HELLO)
    assert time.monotonic() - started < 3
    assert fake.disconnected.wait(3)


def test_overall_deadline(fake):
    def trickle(f):
        while not f.release.is_set():
            f.send(part("."))
            time.sleep(0.05)

    fake.script = trickle
    with pytest.raises(OllamaTimeout, match="longer than"):
        provider(fake, deadline=0.5).generate(HELLO)
    assert fake.disconnected.wait(3)


def test_cancelled_before_start_sends_nothing(fake):
    cancel = Event()
    cancel.set()
    with pytest.raises(GenerationCancelled):
        provider(fake).generate(HELLO, cancel)
    assert fake.requests == []


@pytest.mark.parametrize("script", [silent, partly])
def test_cancel_while_blocked_waiting(fake, script):
    fake.script = script
    cancel = Event()
    timer = Timer(0.3, cancel.set)
    timer.start()
    started = time.monotonic()
    with pytest.raises(GenerationCancelled):
        provider(fake, read_timeout=30).generate(HELLO, cancel)
    assert time.monotonic() - started < 3
    assert fake.disconnected.wait(3)


def test_cancel_hangs_up_even_if_nobody_is_reading(fake):
    fake.script = partly
    cancel = Event()
    stream = provider(fake).stream(HELLO, cancel)
    next(stream)
    cancel.set()
    assert fake.disconnected.wait(3)
    with pytest.raises(GenerationCancelled):
        next(stream)


def test_abandoned_stream_closes_the_connection(fake):
    fake.script = partly
    stream = provider(fake).stream(HELLO)
    next(stream)
    stream.close()
    assert fake.disconnected.wait(3)


@pytest.mark.parametrize("script", [silent, partly])
def test_emergency_stop_through_the_assistant(fake, script):
    fake.script = script
    switch = KillSwitch()
    engine = AssistantEngine(provider(fake, read_timeout=30), IDENTITY, switch)
    timer = Timer(0.3, switch.engage)
    timer.start()
    with pytest.raises(GenerationCancelled):
        engine.respond("Hello")
    assert fake.disconnected.wait(3)
    assert len(engine.conversation.messages) == 1 and switch.active_count == 0
    with pytest.raises(KillSwitchEngaged):
        engine.respond("again")
    switch.reset()
    fake.script = sends(part("Back", True))
    assert engine.respond("again") == "Back"
    assert len(engine.conversation.messages) == 3


def test_turns_are_kept_and_failed_turns_are_not(fake):
    engine = AssistantEngine(provider(fake), IDENTITY, KillSwitch())
    engine.respond("first")
    fake.script = sends(part("half"), finish=True)
    with pytest.raises(OllamaResponseError):
        engine.respond("lost")
    fake.script = sends(part("ok", True))
    engine.respond("second")
    sent = fake.requests[-1][1]["messages"]
    assert [m["role"] for m in sent] == ["system", "user", "assistant", "user"]
    assert "ATHENA" in sent[0]["content"]
    assert all(m["content"] != "lost" for m in sent)


@pytest.mark.parametrize("url", [
    "https://127.0.0.1:11434", "http://example.com", "https://ollama.com",
    "http://0.0.0.0:11434", "http://192.168.1.5:11434", "http://127.0.0.1.evil.test",
    "http://127.0.0.1" + "@evil.test", "http://127.0.0.1:11434/proxy", "127.0.0.1:11434",
    "http://[::1]:11434", "http://127.0.0.1:notaport", "", None,
])
def test_remote_addresses_are_rejected(url):
    with pytest.raises(ValueError):
        OllamaSettings(base_url=url)


@pytest.mark.parametrize("model", ["gpt-oss:120b-cloud", "qwen3.5:cloud", "X:CLOUD"])
def test_cloud_models_are_rejected(model):
    with pytest.raises(ValueError, match="Cloud"):
        OllamaSettings(model=model)


def test_remote_answer_is_refused(fake):
    fake.script = sends(part("hi", True, remote_host="https://ollama.com"))
    with pytest.raises(OllamaError, match="remote"):
        provider(fake).generate(HELLO)


def test_localhost_and_proxy_settings(fake, monkeypatch):
    for name in ("HTTP_PROXY", "http_proxy", "ALL_PROXY"):
        monkeypatch.setenv(name, "http://example.invalid:9")
    url = fake.url.replace("127.0.0.1", "localhost")
    assert OllamaProvider(OllamaSettings(base_url=url)).generate(HELLO) == "Hi"


def test_shipped_configuration_loads():
    assert load_settings() == OllamaSettings(connect_timeout=5, read_timeout=60, deadline=300)


@pytest.mark.parametrize("text", [
    "{bad", "[]", '{"api_key": "x"}', '{"base_url": "http://example.com"}',
    '{"num_ctx": 0}', '{"deadline": -1}', '{"read_timeout": true}',
])
def test_bad_configuration_is_refused(tmp_path, text):
    (tmp_path / "model.json").write_text(text)
    with pytest.raises(ValueError):
        load_settings(tmp_path / "model.json")


def test_missing_configuration_uses_local_defaults(tmp_path):
    assert load_settings(tmp_path / "none.json") == OllamaSettings()
