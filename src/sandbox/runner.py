"""Sandbox entrypoint: reads {code, data} from stdin, runs the code, prints one JSON result."""

import base64
import contextlib
import io
import json
import os
import shutil
import signal
import sys
import traceback

# Matplotlib needs a writable config dir; the font cache baked into the image is copied into the
# tmpfs so a run does not rebuild it.
shutil.copytree("/opt/mpl", "/tmp/mpl", dirs_exist_ok=True)
os.environ["MPLCONFIGDIR"] = "/tmp/mpl"

LIMIT_S = 20
MAX_PNG = 1_000_000
MAX_TEXT = 2000


def _emit(result: dict) -> None:
    sys.__stdout__.write(json.dumps({"png_b64": None, "text": "", "error": None} | result))
    sys.__stdout__.flush()


def _timeout(*_: object) -> None:
    _emit({"error": "timeout"})
    os._exit(0)  # a program stuck in C code must not outlive the alarm


def main() -> None:
    payload = json.load(sys.stdin)
    signal.signal(signal.SIGALRM, _timeout)
    signal.alarm(LIMIT_S)
    out = io.StringIO()
    error = None
    try:
        import matplotlib.pyplot as plt
        import stocky

        stocky.load(payload["data"])
        with contextlib.redirect_stdout(out):
            exec(compile(payload["code"], "program.py", "exec"), {"__name__": "__main__"})
        if stocky._png is None and plt.get_fignums():
            stocky.save()
        png = stocky._png
    except MemoryError:
        png, error = None, "memory"
    except BaseException:
        png = None
        error = "\n".join(traceback.format_exc().strip().splitlines()[-15:])
    result = {"text": out.getvalue()[:MAX_TEXT], "error": error}
    if png is not None:
        if len(png) > MAX_PNG:
            result["error"] = "Wykres jest za duży (limit 1 MB)."
        else:
            result["png_b64"] = base64.b64encode(png).decode()
    _emit(result)


main()
