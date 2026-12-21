import sys

from .runner import main

if __name__ == "__main__":
    if len(sys.argv) >= 2 and sys.argv[1] == "series":
        from .series_orchestrator import main as series_main
        raise SystemExit(series_main(sys.argv[2:]))
    raise SystemExit(main())
