"""Command line: python -m cdp run --data FOLDER"""
import argparse
import sys
import warnings
from datetime import date
from pathlib import Path


def main() -> int:
    warnings.filterwarnings("ignore", message="Using `httpx`")        # noise from a library, not our code
    parser = argparse.ArgumentParser(prog="cdp", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in (("run", "clean the folder and answer the research question"),
                       ("bad-inputs", "inject bad rows into a copy and show how each is handled"),
                       ("attack", "try to break the API's privacy and compare three guards"),
                       ("ask", "ask for a count in plain English"),
                       ("serve", "start the query API on the last run's output")):
        p = commands.add_parser(name, help=text)
        p.add_argument("--out", type=Path, default=Path("out"))
        if name in ("run", "bad-inputs"):
            p.add_argument("--data", type=Path, required=True, help="folder with the four CSV files")
            p.add_argument("--as-of", type=date.fromisoformat, default=date.today(), help="reject events after this date")
            p.add_argument("--key-file", type=Path, default=Path(".secrets/cdp.key"))
        elif name == "ask":
            p.add_argument("question", nargs="?", help="leave out to ask several in a row")
        elif name == "serve":
            p.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()

    from .ingest import InputError
    from .pipeline import CheckFailed, run, summary
    try:
        if args.command == "run":
            print(summary(run(args.data, args.out, args.key_file, args.as_of)))
        elif args.command == "bad-inputs":
            from .badinputs import demo
            return demo(args.data, args.key_file, args.as_of)
        elif args.command == "attack":
            from .attack import report
            return report(args.out)
        elif args.command == "ask":
            from .ask import main as ask
            return ask(args.out, args.question)
        else:
            import uvicorn
            from .api import create_app
            uvicorn.run(create_app(args.out), host="127.0.0.1", port=args.port)
    except (InputError, CheckFailed) as e:
        print(f"Stopped: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
