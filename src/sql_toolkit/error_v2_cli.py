"""CLI shim for Error Intelligence V2 (`migrivex diagnose-v2`)."""

if __name__ == "__main__" and not __package__:
    _sys = __import__("sys")
    _pathlib = __import__("pathlib")
    _runpy = __import__("runpy")
    _root = str(_pathlib.Path(__file__).resolve().parents[1])
    if _root not in _sys.path:
        _sys.path.insert(0, _root)
    _runpy.run_module(
        "sql_toolkit.error_v2.cli",
        run_name="__main__",
        alter_sys=True,
    )
    raise SystemExit(0)

from .error_v2.cli import main

if __name__ == "__main__":
    import sys

    sys.exit(main())
