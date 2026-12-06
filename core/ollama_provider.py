"""ATHENA's connection to a model running in Ollama on this computer.

Local only: requests always go to 127.0.0.1, proxy settings are ignored,
redirects are not followed and cloud models are refused. No tools are sent,
and anything the model says about tools is ignored. Prompts and replies are
never logged.

Network waiting happens on a background thread, so cancellation and time
limits work even before the model has sent anything.
"""

import http.client
import json
import socket
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from queue import Empty, Queue
from threading import Event, Lock, Thread
from time import monotonic
from urllib.parse import urlsplit

from core.ai_provider import AIProvider, ChatMessage


LOOPBACK = "127.0.0.1"
ALLOWED_HOSTS = {"127.0.0.1", "localhost"}
CHAT_PATH = "/api/chat"
CONFIG_PATH = Path(__file__).resolve().parents[1] / "config" / "model.json"
MAX_LINE = 1_000_000
POLL_SECONDS = 0.05
METRIC_NAMES = (
    "total_duration", "load_duration", "prompt_eval_count",
    "prompt_eval_duration", "eval_count", "eval_duration", "done_reason",
)


class OllamaError(Exception):
    """The local model could not produce a complete reply."""


class OllamaUnavailable(OllamaError):
    pass


class ModelNotFound(OllamaError):
    pass


class OllamaTimeout(OllamaError):
    pass


class OllamaResponseError(OllamaError):
    pass


def local_port(url: str) -> int:
    """Return the port of a loopback Ollama address. Reject anything else."""
    problem = f"Only a local Ollama address is allowed, not {url!r}."

    if not isinstance(url, str):
        raise ValueError(problem)

    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError as error:
        raise ValueError(problem) from error

    if (
        parts.scheme != "http"
        or parts.hostname not in ALLOWED_HOSTS
        or parts.username is not None
        or parts.password is not None
        or parts.path not in ("", "/")
        or parts.query
        or parts.fragment
    ):
        raise ValueError(problem)

    return port or 11434


@dataclass(frozen=True)
class OllamaSettings:
    base_url: str = "http://127.0.0.1:11434"
    model: str = "qwen3.5:4b-q4_K_M"
    num_ctx: int = 4096
    keep_alive: str = "5m"
    connect_timeout: float = 5.0
    read_timeout: float = 60.0   # longest silence, including model loading
    deadline: float = 300.0      # longest total time for one reply

    def __post_init__(self) -> None:
        local_port(self.base_url)

        if not isinstance(self.model, str) or not self.model.strip():
            raise ValueError("Model name must not be empty.")

        if "cloud" in self.model.lower():
            raise ValueError("Cloud models are not allowed.")

        if type(self.num_ctx) is not int or self.num_ctx <= 0:
            raise ValueError("num_ctx must be a positive whole number.")

        if not isinstance(self.keep_alive, str) or not self.keep_alive.strip():
            raise ValueError("keep_alive must be text such as '5m'.")

        for name in ("connect_timeout", "read_timeout", "deadline"):
            value = getattr(self, name)

            if type(value) not in (int, float) or not 0 < value < float("inf"):
                raise ValueError(f"{name} must be a positive number of seconds.")


def load_settings(path: str | Path = CONFIG_PATH) -> OllamaSettings:
    """Read config/model.json. A bad file is an error, never a silent fallback."""
    try:
        text = Path(path).read_text(encoding="utf-8-sig")
    except FileNotFoundError:
        return OllamaSettings()

    try:
        data = json.loads(text)
    except ValueError as error:
        raise ValueError(f"Model configuration is not valid JSON: {error}") from error

    known = {field.name for field in fields(OllamaSettings)}

    if not isinstance(data, dict) or not set(data) <= known:
        raise ValueError(f"Model configuration may only contain: {sorted(known)}")

    return OllamaSettings(**data)


class _Exchange:
    """One HTTP request, run on its own thread so waiting can be interrupted."""

    def __init__(self, port: int, body: bytes, settings: OllamaSettings):
        self.events: Queue = Queue()
        self._port = port
        self._body = body
        self._settings = settings
        self._lock = Lock()
        self._socket: socket.socket | None = None
        self._aborted = False

    def run(self) -> None:
        connection = http.client.HTTPConnection(
            LOOPBACK, self._port, timeout=self._settings.connect_timeout
        )
        response = None
        stage = "connect"

        try:
            connection.connect()

            with self._lock:
                if self._aborted:
                    return

                self._socket = connection.sock

            # A backstop. The exact silence limit is enforced by the reader.
            connection.sock.settimeout(self._settings.read_timeout + 5)
            stage = "read"
            connection.request(
                "POST", CHAT_PATH, self._body, {"Content-Type": "application/json"}
            )
            response = connection.getresponse()

            if response.status != 200:
                self.events.put(("http", response.status, response.read(4096)))
                return

            while line := response.readline(MAX_LINE):
                self.events.put(("line", line))

            self.events.put(("end",))
        except Exception as error:  # handed to the waiting thread
            self.events.put(("failed", stage, error))
        finally:
            with self._lock:
                self._socket = None

            if response is not None:
                response.close()

            connection.close()

    def abort(self) -> None:
        """Hang up. Ollama stops generating when its caller disconnects."""
        with self._lock:
            self._aborted = True

            if self._socket is not None:
                try:
                    self._socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass  # already closed


def _watch(exchange: _Exchange, cancel: Event | None, end: float, done: Event) -> None:
    """Hang up on cancellation or deadline, even if nobody is reading."""
    while not done.wait(POLL_SECONDS):
        if (cancel is not None and cancel.is_set()) or monotonic() >= end:
            exchange.abort()
            return


class OllamaProvider(AIProvider):

    def __init__(self, settings: OllamaSettings | None = None):
        self.settings = settings if settings is not None else OllamaSettings()
        self.port = local_port(self.settings.base_url)
        # Numbers about the last completed reply. Never contains text.
        self.last_metrics: dict = {}

    def build_request(self, messages: Sequence[ChatMessage]) -> dict:
        return {
            "model": self.settings.model,
            "messages": [
                {"role": message.role, "content": message.content}
                for message in messages
            ],
            "stream": True,
            "think": False,
            "keep_alive": self.settings.keep_alive,
            "options": {"num_ctx": self.settings.num_ctx},
        }

    def _stream_chunks(
        self,
        messages: Sequence[ChatMessage],
        cancel_event: Event | None,
    ) -> Iterator[str]:
        body = json.dumps(self.build_request(messages)).encode("utf-8")
        exchange = _Exchange(self.port, body, self.settings)
        done = Event()
        started = monotonic()
        end = started + self.settings.deadline
        self.last_metrics = {}
        first_text = None
        text_chunks = thinking_chunks = 0
        saw_text = False

        def cancelled() -> bool:
            return cancel_event is not None and cancel_event.is_set()

        def check_deadline() -> None:
            if monotonic() >= end:
                raise OllamaTimeout(
                    f"The reply took longer than {self.settings.deadline:g} seconds."
                )

        reader = Thread(target=exchange.run, daemon=True, name="ollama-reader")
        reader.start()
        Thread(
            target=_watch, args=(exchange, cancel_event, end, done), daemon=True
        ).start()

        try:
            quiet_since = monotonic()

            while True:
                if cancelled():
                    return  # AIProvider.stream raises GenerationCancelled

                check_deadline()

                try:
                    event = exchange.events.get(timeout=POLL_SECONDS)
                except Empty:
                    if monotonic() - quiet_since >= self.settings.read_timeout:
                        raise self._silence() from None

                    continue

                if cancelled():
                    return

                check_deadline()

                if event[0] != "line":
                    raise self._failure(event)

                if not event[1].strip():
                    continue

                data = self._decode(event[1])
                message = data.get("message") or {}

                if not isinstance(message, dict):
                    raise OllamaResponseError("Ollama sent an unreadable reply.")

                content = message.get("content") or ""

                if not isinstance(content, str):
                    raise OllamaResponseError("Ollama sent an unreadable reply.")

                # Thinking and tool requests are deliberately never passed on.
                if message.get("thinking"):
                    thinking_chunks += 1

                if content:
                    if first_text is None:
                        first_text = monotonic() - started

                    text_chunks += 1
                    saw_text = saw_text or bool(content.strip())
                    yield content

                if data.get("done") is True:
                    if not saw_text:
                        raise OllamaResponseError("The model returned an empty reply.")

                    self.last_metrics = {
                        name: data[name] for name in METRIC_NAMES if name in data
                    }
                    self.last_metrics.update(
                        first_text_seconds=first_text,
                        text_chunks=text_chunks,
                        thinking_chunks=thinking_chunks,
                    )
                    return

                quiet_since = monotonic()
        finally:
            done.set()
            exchange.abort()
            reader.join(0.5)

    def _decode(self, line: bytes) -> dict:
        try:
            data = json.loads(line.decode("utf-8"))
        except ValueError as error:
            raise OllamaResponseError("Ollama sent unreadable data.") from error

        if not isinstance(data, dict):
            raise OllamaResponseError("Ollama sent unreadable data.")

        if data.get("remote_host") or data.get("remote_model"):
            raise OllamaError(
                "Refused: Ollama says this model runs on a remote computer."
            )

        if data.get("error"):
            raise OllamaResponseError(f"Ollama reported: {self._short(data['error'])}")

        return data

    def _silence(self) -> OllamaTimeout:
        return OllamaTimeout(
            f"Ollama was silent for {self.settings.read_timeout:g} seconds."
        )

    def _failure(self, event: tuple) -> OllamaError:
        if event[0] == "http":
            status, body = event[1], event[2].decode("utf-8", errors="replace")

            if status == 404 and "model" in body.lower():
                return ModelNotFound(
                    f"Model '{self.settings.model}' is not installed. "
                    f"Run: ollama pull {self.settings.model}"
                )

            return OllamaResponseError(
                f"Ollama returned HTTP {status}: {self._short(body)}"
            )

        if event[0] == "failed":
            stage, error = event[1], event[2]

            if stage == "connect":
                return OllamaUnavailable(
                    f"Cannot reach Ollama on {LOOPBACK}:{self.port}. Is it running?"
                )

            if isinstance(error, TimeoutError):
                return self._silence()

        return OllamaResponseError("The reply was cut off before it finished.")

    @staticmethod
    def _short(text: object) -> str:
        return "".join(c for c in str(text) if c.isprintable())[:200]
