"""Start the website on this computer only.

  python3 -m api                     demo: made-up data, pretend AI, no key needed
  python3 -m api --live              real OpenAI model + PostgreSQL clinic database
  python3 -m api --live --langchain  LangGraph routing with LangChain extraction and tools

Builds the web page if needed, then serves the page and the API.
"""
import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "web"


def build_web(force=False):
    dist = WEB / "dist" / "index.html"
    sources = [p for p in (WEB / "src").rglob("*") if p.is_file()] + [WEB / "index.html"]
    fresh = dist.exists() and all(p.stat().st_mtime <= dist.stat().st_mtime for p in sources)
    if fresh and not force:
        return
    if not shutil.which("npm"):
        sys.exit("Node.js is needed to build the page. Install it from https://nodejs.org, then run this again.")
    if not (WEB / "node_modules").exists():
        print("Installing the web page's packages (first run only)...")
        subprocess.run(["npm", "install", "--no-audit", "--no-fund"], cwd=WEB, check=True)
    print("Building the web page...")
    subprocess.run(["npm", "run", "build"], cwd=WEB, check=True)


def live_backend(langchain):
    """Check the key and the database, then return the live backend. Exits with a plain message."""
    if not os.getenv("OPENAI_API_KEY"):
        sys.exit("Live mode needs OPENAI_API_KEY in this terminal. Set it, then run this again.")
    # The clinic database on this Mac, unless PGHOST says otherwise.
    home_db = Path.home() / "city-clinic-db"
    if not os.getenv("PGHOST") and home_db.is_dir():
        os.environ["PGHOST"] = str(home_db)
    import psycopg
    from src import database
    try:
        with database.connect_database() as connection, connection.cursor() as cursor:
            cursor.execute("SELECT count(*) AS n FROM patients")
            patients = cursor.fetchone()["n"]
    except psycopg.Error:
        sys.exit("Can't reach the clinic database. Start PostgreSQL (see README), then run this again.")
    if langchain:
        try:
            import langchain_openai  # noqa: F401
            import langgraph.graph  # noqa: F401
        except ImportError:
            sys.exit("Install LangChain and LangGraph with python3 -m pip install -r requirements-langchain.txt")
    from .backends import LiveBackend
    print(f"Database: {os.getenv('PGDATABASE', 'final_check')} ({patients} fictional patients). "
          "Confirmed actions change this database.")
    print("Masked chat messages go to OpenAI and each one costs a little.")
    return LiveBackend(langchain=langchain)


def main():
    parser = argparse.ArgumentParser(description="City Clinic Router website")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--rebuild", action="store_true", help="rebuild the web page first")
    parser.add_argument("--live", action="store_true", help="use the real OpenAI model and the clinic database")
    parser.add_argument("--langchain", action="store_true", help="with --live: use LangGraph routing and LangChain tools")
    args = parser.parse_args()
    if args.langchain and not args.live:
        sys.exit("--langchain works with --live only.")
    try:
        import fastapi  # noqa: F401
        import uvicorn
    except ImportError:
        sys.exit("Install the web server first:  python3 -m pip install -r requirements-web.txt")
    build_web(args.rebuild)
    if args.live:
        from .main import create_app
        from .sessions import Sessions
        app = create_app(Sessions(backend=live_backend(args.langchain)))
        name = "City Clinic (live)"
    else:
        app, name = "api.main:app", "City Clinic demo"
    print(f"\n{name}: open http://127.0.0.1:{args.port} in your browser. Press Ctrl+C to stop.\n")
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
