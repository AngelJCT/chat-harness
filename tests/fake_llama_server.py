"""A fake `llama-server` executable for T13b's tests: a real process serving T13a's fixture endpoints over HTTP.

Standard library only, so it runs under any Python 3. Hand-written from the llama.cpp server documentation,
not recorded traffic; everything it serves is synthetic. It takes llama-server's `-m`, `--host`, `--port`, and
`--ctx-size`, ignores the other launch flags, and adds its own for the tests:
- `--fixture-start-delay S`: answer /props with HTTP 503 "Loading model" for S seconds;
- `--fixture-crash N`: print two log lines and exit with status N before listening;
- `--fixture-ignore-term`: ignore SIGTERM, so only SIGKILL stops it.
The tokenizer is the one in tests/support.py: a BOS token, then each whitespace-separated word.
"""

import json
import signal
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def option(name, default=None):
    args = sys.argv[1:]
    return args[args.index(name) + 1] if name in args and args.index(name) + 1 < len(args) else default


MODEL = option("-m")
HOST, PORT = option("--host", "127.0.0.1"), int(option("--port", "8080"))
N_CTX = int(option("--ctx-size", "4096"))
READY_AT = time.monotonic() + float(option("--fixture-start-delay", "0"))
TEMPLATE = "{{ fixture }}"


def render(messages):
    return "".join(f"<|im_start|>{m['role']}\n{m['content']}<|im_end|>\n" for m in messages) + "<|im_start|>assistant\n"


def tokens(prompt, add_special=True):
    return (["<bos>"] if add_special else []) + prompt.split()


class Handler(BaseHTTPRequestHandler):
    cached = []

    def log_message(self, format, *args):
        print("request:", format % args, flush=True)

    def send(self, status, body):
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def body(self):
        return json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")

    def loading(self):
        if time.monotonic() < READY_AT:
            self.send(503, {"error": {"code": 503, "message": "Loading model", "type": "unavailable_error"}})
            return True
        return False

    def do_GET(self):
        if self.loading():
            return
        if self.path == "/props":
            self.send(200, {"model_path": MODEL, "model_alias": MODEL, "build_info": "b0000-fake",
                            "total_slots": 1, "chat_template": TEMPLATE,
                            "default_generation_settings": {"n_ctx": N_CTX}})
        elif self.path == "/health":
            self.send(200, {"status": "ok"})
        else:
            self.send(404, {"error": {"message": "File Not Found"}})

    def do_POST(self):
        if self.loading():
            return
        path = self.path.split("?", 1)[0]
        if path == "/apply-template":
            self.send(200, {"prompt": render(self.body()["messages"])})
        elif path == "/tokenize":
            options = self.body()
            self.send(200, {"tokens": list(range(len(tokens(options["content"], options.get("add_special") is True))))})
        elif path.startswith("/slots/"):
            erased, Handler.cached = len(Handler.cached), []
            self.send(200, {"id_slot": int(path.rsplit("/", 1)[1]), "n_erased": erased})
        elif path.endswith("/chat/completions"):
            self.chat(self.body())
        else:
            self.send(404, {"error": {"message": "File Not Found"}})

    def chat(self, body):
        prompt = tokens(render(body["messages"]))
        shared = 0
        while shared < min(len(prompt), len(Handler.cached)) and prompt[shared] == Handler.cached[shared]:
            shared += 1
        Handler.cached = prompt
        name = MODEL.rsplit("/", 1)[-1]
        chunks = [{"choices": [{"index": 0, "delta": {"content": piece}, "finish_reason": None}]}
                  for piece in ("fake ", "reply ", "from ", name)]
        chunks.append({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                       "timings": {"prompt_n": len(prompt) - shared, "cache_n": shared, "predicted_n": 4}})
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        for c in chunks:
            self.wfile.write(f"data: {json.dumps({'id': 'chatcmpl-fake', 'model': MODEL, **c})}\n\n".encode())
        self.wfile.write(b"data: [DONE]\n\n")


def main():
    print(f"fake llama-server: loading model {MODEL}", flush=True)
    crash = option("--fixture-crash")
    if crash is not None:
        print("fake llama-server: failed to load model", flush=True)
        sys.exit(int(crash))
    if "--fixture-ignore-term" in sys.argv:
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    server = ThreadingHTTPServer((HOST, PORT), Handler)
    print(f"fake llama-server: listening on http://{HOST}:{PORT}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
