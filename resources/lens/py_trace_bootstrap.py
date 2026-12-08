"""Execution Lens Python tracer (P3-23). Runs INSIDE the student/lecturer program's own
interpreter as a child process, never inside the app. Stdlib only, no app imports.

usage: python -X utf8 py_trace_bootstrap.py OUT.jsonl MAX_STEPS MAX_BYTES TARGET.py [args...]

Writes one JSON line per executed line of TARGET (other files and the stdlib are skipped):
  {"k":"step","f":file,"l":line,"fn":func,"d":depth,"s":[stack],"v":[[name, repr, value]...]}
and finally {"k":"cap","why":...} if a limit stopped the program, or {"k":"exc","msg":...}.
Python 3.12+ uses sys.monitoring (low overhead); older versions use sys.settrace.
"""
import json
import os
import runpy
import sys
import traceback


class _Cap(BaseException):
    pass


def _repr(v, limit=120):
    try:
        t = repr(v)
    except Exception:
        t = "<unprintable>"
    return t if len(t) <= limit else t[: limit - 1] + "…"


def _visual(v):
    if isinstance(v, bool):
        return None
    if isinstance(v, int) and abs(v) < 2 ** 53:
        return v
    if isinstance(v, (list, tuple)) and 0 < len(v) <= 64 and all(
            isinstance(x, (int, float)) and not isinstance(x, bool) for x in v):
        return [x if isinstance(x, int) else float(x) for x in v]
    return None


def main(argv):
    out_path, max_steps, max_bytes, target = argv[0], int(argv[1]), int(argv[2]), argv[3]
    target_abs = os.path.normcase(os.path.abspath(target))
    # Line-buffered: Stop hard-kills this process, and every step written so far must survive.
    fh = open(out_path, "w", encoding="utf-8", buffering=1)
    st = {"n": 0, "bytes": 0, "capped": False}
    mon = getattr(sys, "monitoring", None)
    tool = None

    def write(obj):
        line = json.dumps(obj, ensure_ascii=False, default=str) + "\n"
        fh.write(line)
        st["bytes"] += len(line)

    def detach():
        if tool is not None:
            mon.set_events(tool, 0)
        else:
            sys.settrace(None)
            f = sys._getframe(1)
            while f is not None:  # settrace(None) leaves per-frame tracers installed
                f.f_trace = None
                f = f.f_back

    def cap(why):
        # Written once, then tracing is switched off: a bare ``except:`` in the traced program
        # can swallow _Cap, but it can no longer push the trace past its limits.
        st["capped"] = True
        write({"k": "cap", "why": why})
        fh.flush()
        detach()
        raise _Cap(why)

    def is_target(code):
        return os.path.normcase(os.path.abspath(code.co_filename)) == target_abs

    def record(frame, line):
        if st["capped"]:
            return
        stack = []
        f = frame
        while f is not None:
            if is_target(f.f_code):
                stack.append(f.f_code.co_name)
            f = f.f_back
        stack.reverse()
        loc = [[k, _repr(v), _visual(v)] for k, v in list(frame.f_locals.items())
               if not (k.startswith("__") and k.endswith("__")) and not callable(v)
               and type(v).__name__ != "module"][:40]
        obj = {"k": "step", "f": os.path.basename(frame.f_code.co_filename), "l": line,
               "fn": frame.f_code.co_name, "d": len(stack) - 1, "s": stack, "v": loc}
        if st["n"] >= max_steps:
            cap(f"stopped after {max_steps} steps")
        if st["bytes"] + len(json.dumps(obj, ensure_ascii=False, default=str)) + 1 > max_bytes:
            cap(f"stopped after {max_bytes // (1024 * 1024)} MB of trace")
        write(obj)
        st["n"] += 1

    if mon is not None:
        for tid in range(6):
            try:
                mon.use_tool_id(tid, "pw-execution-lens")
                tool = tid
                break
            except ValueError:
                continue
    if tool is not None:
        def on_line(code, line):
            if not is_target(code):
                return mon.DISABLE
            record(sys._getframe(1), line)
            return None

        mon.register_callback(tool, mon.events.LINE, on_line)
        mon.set_events(tool, mon.events.LINE)
    else:
        def tracer(frame, event, arg):
            if not is_target(frame.f_code):
                return None
            if event == "line":
                record(frame, frame.f_lineno)
            return tracer

        sys.settrace(tracer)

    sys.argv = [target] + list(argv[4:])
    sys.path.insert(0, os.path.dirname(os.path.abspath(target)))
    code = 0
    try:
        runpy.run_path(target, run_name="__main__")
    except _Cap:
        pass  # the cap record was written when the limit was hit
    except SystemExit as e:
        code = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)
    except BaseException as e:  # the program's own error: show it like a normal run, keep the trace
        write({"k": "exc", "msg": f"{type(e).__name__}: {e}"})
        traceback.print_exc()
        code = 1
    finally:
        if tool is not None:
            mon.set_events(tool, 0)
            mon.free_tool_id(tool)
        else:
            sys.settrace(None)
        fh.flush()
        fh.close()
        sys.stdout.flush()
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
