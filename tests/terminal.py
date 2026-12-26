"""Running the CLI as a person does: on a pseudo-terminal."""

from __future__ import annotations

import os
import pty
import select
import signal
import subprocess
import sys
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

from tack import sources

# Runs the CLI with another directory standing in for the packaged plugin. A
# shell ignores Ctrl-C in what it runs in the background, such as these tests.
RUNNER = (
    "import signal, sys; from pathlib import Path; from tack import cli, sources\n"
    "signal.signal(signal.SIGINT, signal.default_int_handler)\n"
    "sources.SHIPPED = Path(sys.argv.pop(1)); sys.exit(cli.main())"
)
CTRL_C, CTRL_D = "\x03", "\x04"


@dataclass
class Run:
    code: int
    out: str  # everything the terminal showed
    asked: bool


def tack(
    *args: str,
    replies: Mapping[str, str],
    waiting: Callable[[str], object] = lambda prompt: None,
    piped: str = "",
    closed: str = "",
    package: Path | None = None,
) -> Run:
    """Run `tack` on a pseudo-terminal, typing each reply when its prompt
    shows, after calling `waiting` with that prompt; `piped` names one stream that isn't a
    terminal, `closed` one that is shut."""
    master, slave = pty.openpty()
    command = [sys.executable, "-c", RUNNER, str(package or sources.SHIPPED), *args]
    std = [subprocess.DEVNULL if piped == n else slave for n in ("stdin", "stdout", "stderr")]
    fd = ("stdin", "stdout", "stderr").index(closed) if closed else None
    process = subprocess.Popen(
        command,
        stdin=std[0],
        stdout=std[1],
        stderr=std[2],
        start_new_session=True,
        preexec_fn=None if fd is None else lambda: os.close(fd),
    )
    os.close(slave)
    out, left = b"", dict(replies)
    deadline = time.monotonic() + 60
    try:
        while True:
            assert time.monotonic() < deadline, out.decode(errors="replace")
            if not select.select([master], [], [], 0.05)[0]:
                if process.poll() is not None:
                    break
                continue
            try:
                chunk = os.read(master, 4096)
            except OSError:  # the child closed its end
                break
            if not chunk:
                break
            out += chunk
            for prompt in [p for p in left if p.encode() in out]:
                waiting(prompt)
                reply = left.pop(prompt)
                if reply == CTRL_C:  # what the terminal does with it
                    os.killpg(process.pid, signal.SIGINT)
                else:
                    os.write(master, reply.encode())
        code = process.wait(timeout=60)
    finally:
        process.kill()
        os.close(master)
    shown = out.decode(errors="replace").replace("\r\n", "\n")
    return Run(code, shown, len(left) < len(replies))
