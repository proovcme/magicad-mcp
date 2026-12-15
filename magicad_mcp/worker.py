"""Short-lived STA worker. Pipe only JSON and never evaluate client-provided code."""

import json
import sys
from contextlib import contextmanager


@contextmanager
def cad_session(name=r"Local\MagiCAD-MCP-AutoCAD"):
    """Keep independent stdio clients from driving AutoCAD concurrently."""
    import win32event

    mutex = win32event.CreateMutex(None, False, name)
    try:
        state = win32event.WaitForSingleObject(mutex, 0)
        if state == win32event.WAIT_TIMEOUT:
            raise RuntimeError("Another MagiCAD MCP request is active. Wait for it to finish.")
        if state not in (win32event.WAIT_OBJECT_0, win32event.WAIT_ABANDONED):
            raise RuntimeError("Unable to acquire the AutoCAD session lock")
        try:
            if state == win32event.WAIT_ABANDONED:
                raise RuntimeError("Previous worker stopped unexpectedly. Inspect AutoCAD first.")
            yield
        finally:
            win32event.ReleaseMutex(mutex)
    finally:
        mutex.Close()


def run(op, args):
    if op == "prepare":
        from .sandbox import prepare

        return prepare(**args)
    with cad_session():
        return _autocad(op, args)


def _autocad(op, args):
    from .cad import Model, status
    from .edit import edit_box

    if op == "status":
        return status()
    model = Model(args.pop("pid"), args.pop("dwg"))
    if op == "project":
        from .project import check_project

        result = check_project(model, **args)
    elif op == "edit":
        result = edit_box(model, **args)
        if result["applied"]:
            # edit_box verified identity, value and guard after the only write.
            return dict(pid=model.pid, dwg=str(model.path), **result)
    else:
        func = {
            "inventory": model.inventory,
            "schema": model.schema,
            "read": model.read,
            "query": model.query,
        }[op]
        result = func(**args)
    model.guard()
    return dict(pid=model.pid, dwg=str(model.path), **result)


def main():
    try:
        op, args = json.loads(sys.stdin.buffer.read())
        result = run(op, args)
        print(json.dumps({"ok": result}, allow_nan=False))
    except Exception as exc:  # noqa: BLE001 - translate COM and filesystem failures at the process boundary
        print(json.dumps({"error": f"{type(exc).__name__}: {exc}"}))


if __name__ == "__main__":
    main()
