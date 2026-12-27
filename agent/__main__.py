"""Run one claim or work the waiting queue from the command line."""

import argparse

from dotenv import load_dotenv

from agent.main import run, run_queue

load_dotenv()


def main() -> None:
    """Parse the command line and run claims."""
    parser = argparse.ArgumentParser(description="Run the UnderCover claim agent")
    parser.add_argument("claim_id", nargs="?")
    parser.add_argument("--limit", type=int, default=5)
    args = parser.parse_args()
    if args.claim_id:
        print(run(args.claim_id))
    else:
        print(run_queue(args.limit))


if __name__ == "__main__":
    main()
