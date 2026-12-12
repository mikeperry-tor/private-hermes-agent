"""Coordinate a browser that keeps a page open across service changes."""
from contextlib import contextmanager
import os
import select
import subprocess
import time


@contextmanager
def browser_steps(command, *, timeout):
    """Wait for one checkpoint at a time, then collect the final browser result."""
    child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, bufsize=0)
    script = os.path.basename(command[1])

    def step(expected=None, *, send=None):
        reply = (send + '\n').encode() if send else None
        if expected is None:
            try:
                output, _ = child.communicate(reply, timeout=timeout)
            except subprocess.TimeoutExpired as error:
                raise TimeoutError(f'{script} did not finish after {send} within {timeout}s') from error
            print(output.decode(), end='', flush=True)
            if child.returncode:
                raise subprocess.CalledProcessError(child.returncode, command)
            return

        if reply:
            child.stdin.write(reply)
        # A readable pipe can contain only part of a line. Give the whole
        # marker one deadline, including the newline.
        remaining = (expected + '\n').encode()
        deadline = time.monotonic() + timeout
        while remaining:
            seconds = deadline - time.monotonic()
            if seconds <= 0 or not select.select([child.stdout], [], [], seconds)[0]:
                raise TimeoutError(f'{script} did not send {expected} within {timeout}s')
            chunk = os.read(child.stdout.fileno(), len(remaining))
            if not chunk:
                raise RuntimeError(f'{script} closed stdout before {expected}')
            if not remaining.startswith(chunk):
                raise RuntimeError(f'{script} sent unexpected output while waiting for {expected}')
            remaining = remaining[len(chunk):]

    try:
        yield step
    finally:
        # Stop the Python client first so the Playwright driver sees EOF and
        # closes its browser. A stuck client cannot block fixture cleanup.
        if child.poll() is None:
            child.terminate()
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
        child.stdin.close()
        child.stdout.close()
