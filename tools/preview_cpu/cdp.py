"""Guest-local DevTools pipe, never a TCP listener or a host-facing generic RPC."""
from __future__ import annotations

import json
import os
import select
import signal
import subprocess
import sys
import time

LIMIT = 2 * 1024**2


class CDP:
    def __init__(self, process, outgoing, incoming, timeout=8):
        self.process, self.outgoing, self.incoming, self.timeout = process, outgoing, incoming, timeout
        self.pending, self.events, self.logs, self.sequence = bytearray(), [], bytearray(), 0
        for fd in (outgoing, incoming, process.stdout.fileno(), process.stderr.fileno()):
            os.set_blocking(fd, False)

    def call(self, method, params=None, session=None):
        self.sequence += 1
        value = {"id": self.sequence, "method": method, "params": params or {}}
        if session is not None:
            value["sessionId"] = session
        data = json.dumps(value).encode() + b"\0"
        if len(data) > 16384:
            raise RuntimeError("CDP command too large")
        deadline = time.monotonic() + self.timeout
        while data:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([], [self.outgoing], [], remaining)[1]:
                raise TimeoutError("CDP write timeout")
            data = data[os.write(self.outgoing, data):]
        total = 0
        while time.monotonic() < deadline:
            while b"\0" in self.pending:
                raw, _, rest = self.pending.partition(b"\0")
                self.pending = bytearray(rest)
                if len(raw) > LIMIT:
                    raise RuntimeError("CDP message too large")
                message = json.loads(raw)
                if message.get("id") == self.sequence:
                    if "error" in message:
                        raise RuntimeError("CDP error: " + str(message["error"])[:1000])
                    return message.get("result", {})
                if "method" in message:
                    # A bounded recent diagnostic tail, not an unbounded event queue.
                    self.events = (self.events + [message])[-16:]
            if len(self.pending) > LIMIT:
                raise RuntimeError("CDP partial message too large")
            fds = [self.incoming, self.process.stdout.fileno(), self.process.stderr.fileno()]
            readable, _, _ = select.select(fds, [], [], max(0, deadline - time.monotonic()))
            for fd in readable:
                chunk = os.read(fd, 65536)
                if not chunk:
                    raise RuntimeError("browser pipe closed")
                total += len(chunk)
                if total > 8 * LIMIT:
                    raise RuntimeError("browser output flood")
                if fd == self.incoming:
                    self.pending.extend(chunk)
                else:
                    self.logs = (self.logs + chunk)[-16384:]
        raise TimeoutError("CDP response timeout")

    def close(self):
        # The leader is not polled/reaped before killing its owned process group.
        try:
            if self.process.returncode is None:
                try:
                    os.killpg(self.process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                except PermissionError:
                    if self.process.poll() is None:
                        raise
            self.process.wait(timeout=5)
        finally:
            os.close(self.outgoing)
            os.close(self.incoming)
            self.process.stdout.close()
            self.process.stderr.close()


def launch(argv, env, uid, gid):
    """Called only by the Linux guest driver, after its environment guards."""
    import fcntl
    read_command, write_command = os.pipe()
    read_reply, write_reply = os.pipe()
    # Reserve originals above Chromium's fd 3/4 to avoid dup2 collisions.
    child_read = fcntl.fcntl(read_command, fcntl.F_DUPFD_CLOEXEC, 10)
    child_write = fcntl.fcntl(write_reply, fcntl.F_DUPFD_CLOEXEC, 10)
    try:
        proc = subprocess.Popen(
            [sys.executable, __file__, "--child", str(child_read), str(child_write), *argv],
            pass_fds=(child_read, child_write), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, start_new_session=True,
            env=env, user=uid, group=gid, extra_groups=(), cwd=env["HOME"])
    except BaseException:
        os.close(write_command)
        os.close(read_reply)
        raise
    finally:
        for fd in (read_command, write_reply, child_read, child_write):
            os.close(fd)
    return CDP(proc, write_command, read_reply)


if __name__ == "__main__":
    if sys.platform != "linux" or len(sys.argv) < 6 or sys.argv[1] != "--child" or os.getuid() == 0:
        raise SystemExit("guest-only unprivileged browser launcher")
    os.dup2(int(sys.argv[2]), 3, inheritable=True)
    os.dup2(int(sys.argv[3]), 4, inheritable=True)
    os.close(int(sys.argv[2]))
    os.close(int(sys.argv[3]))
    os.execve(sys.argv[4], sys.argv[4:], dict(os.environ))
