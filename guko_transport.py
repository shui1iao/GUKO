"""Bounded local command transport. Never retry a remote operation here."""
import asyncio
import os
import signal


async def collect(args, *, timeout, env=None, send_enter_after=None, stdout_only_codes=(), limit=2 << 20):
    # Keep the order of stdout and stderr for terminal tools. Structured readers
    # must not get SSH notices prefixed to a successful protocol frame.
    pipe = asyncio.subprocess.PIPE
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=pipe if send_enter_after is not None else asyncio.subprocess.DEVNULL,
        stdout=pipe, stderr=pipe if stdout_only_codes else asyncio.subprocess.STDOUT,
        env=env, start_new_session=True)
    out, err = bytearray(), bytearray()
    async def drain(stream, dst, cap):
        while chunk := await stream.read(65536):
            left = cap - len(dst)
            dst.extend(chunk[:left])
            if len(chunk) > left:
                raise OverflowError

    async def nudge():
        try:
            await asyncio.sleep(send_enter_after)
            if proc.returncode is None:
                proc.stdin.write(b'\n')
                await proc.stdin.drain()
        except (BrokenPipeError, ConnectionResetError):
            pass
        finally:
            proc.stdin.close()

    tasks = [asyncio.create_task(drain(proc.stdout, out, limit)), asyncio.create_task(proc.wait())]
    if proc.stderr is not None:
        tasks.append(asyncio.create_task(drain(proc.stderr, err, min(limit, 65536))))
    enter = asyncio.create_task(nudge()) if proc.stdin is not None else None
    suffix = ''
    try:
        await asyncio.wait_for(asyncio.gather(*tasks), timeout)
        code = proc.returncode
    except asyncio.TimeoutError:
        code, suffix = 124, '\n命令超时（仅保留已收到的输出）'
    except OverflowError:
        code, suffix = 125, '\n命令输出超限（已截断）'
    finally:
        if enter is not None:
            tasks.append(enter)
        for task in tasks:
            if not task.done():
                task.cancel()
        # A parent can exit while a descendant still holds a pipe. Only touch
        # the private session created for this invocation, not other clients.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        await asyncio.gather(*tasks, return_exceptions=True)
        try:
            await asyncio.wait_for(proc.wait(), 3)
        except asyncio.TimeoutError:
            # A detached grandchild might retain a pipe. Close local transports
            # rather than waiting forever. The OS child watcher owns waitpid.
            for stream in (proc.stdout, proc.stderr):
                transport = getattr(stream, '_transport', None)
                if transport is not None:
                    transport.close()
    raw = out if code in stdout_only_codes else err + out
    if len(raw) > limit:
        code, suffix = 125, '\n命令输出超限（已截断）'
    text = raw[:limit].decode(errors='replace')
    if len(text.encode()) + len(suffix.encode()) > limit:
        if not suffix:
            code, suffix = 125, '\n命令输出超限（已截断）'
        text = text.encode()[:max(0, limit-len(suffix.encode()))].decode(errors='ignore')
    return code, text + suffix
