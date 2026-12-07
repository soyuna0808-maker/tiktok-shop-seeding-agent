"""Run one creator-seeding round.

  python run.py --demo            # no API key needed (scripted planner)
  python run.py                   # live: Claude decides each step (needs ANTHROPIC_API_KEY)
  python run.py --auto-approve    # skip the send prompt (still demo send: writes to outbox/)
"""
import argparse
import os
from pathlib import Path

from agent import tools as T
from agent.agent import Agent


def ask_human(handle: str, draft: str) -> bool:
    print("\n" + "=" * 60 + f"\nApprove sending to {handle}?\n" + "-" * 60)
    print(draft)
    return input("Send? [y/N] ").strip().lower() == "y"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--demo", action="store_true", help="run without an API key")
    ap.add_argument("--top", type=int, default=3, help="number of creators to contact")
    ap.add_argument("--auto-approve", action="store_true", help="approve every send (demo outbox only)")
    ap.add_argument("--model", default=None)
    args = ap.parse_args()

    st = T.new_run(Path(__file__).parent / "outputs")
    approve = (lambda h, d: True) if args.auto_approve else ask_human
    agent = Agent(st, approve=approve, top_n=args.top)

    use_demo = args.demo or not os.getenv("ANTHROPIC_API_KEY")
    if use_demo and not args.demo:
        print("ANTHROPIC_API_KEY not set: running in demo mode.\n")
    summary = agent.run_demo() if use_demo else agent.run_live(model=args.model)

    (st.out_dir / "run_log.md").write_text("# Agent run log\n\n```\n" + "\n".join(st.log) + "\n```\n", encoding="utf-8")
    print(f"\nOutputs: {st.out_dir}")


if __name__ == "__main__":
    main()
