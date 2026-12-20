"""Command-line entry point."""

import argparse

from .agent import create_orion


def main() -> None:
    parser = argparse.ArgumentParser(description="Ask Orion about your homelab.")
    parser.add_argument("question", help="Question or troubleshooting request")
    args = parser.parse_args()
    result = create_orion().invoke(
        {"messages": [{"role": "user", "content": args.question}]}
    )
    print(result["messages"][-1].text)


if __name__ == "__main__":
    main()
