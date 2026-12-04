"""Generate, verify, evaluate and export reproducible PlotProof artifacts."""
from __future__ import annotations

import argparse
import json
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(prog="plotproof")
    commands = parser.add_subparsers(dest="command", required=True)
    generate = commands.add_parser("generate", help="Create a frozen suite (bulk runs belong on Kaggle CPU)")
    generate.add_argument("--seed", type=int, default=20261130)
    generate.add_argument("--groups", type=int, default=6)
    generate.add_argument("--difficulty", choices=["easy", "medium", "hard"], default="medium")
    generate.add_argument("--split", choices=["development", "test"], default="test")
    generate.add_argument("--output", type=Path)
    verify = commands.add_parser("verify")
    verify.add_argument("suite", type=Path)
    verify.add_argument("--regenerate", action="store_true", help="Also regenerate specifications and PNGs and compare frozen hashes")
    evaluate = commands.add_parser("evaluate")
    evaluate.add_argument("suite", type=Path)
    evaluate.add_argument("--run-dir", type=Path, required=True)
    evaluate.add_argument("--provider", choices=["transformers", "openai-compatible"], required=True)
    evaluate.add_argument("--model", required=True)
    evaluate.add_argument("--limit", type=int)
    evaluate.add_argument("--base-url")
    evaluate.add_argument("--api-key-env", default="PLOTPROOF_API_KEY")
    export = commands.add_parser("export")
    export.add_argument("kind", choices=["suites", "runs"])
    export.add_argument("id")
    serve = commands.add_parser("serve")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    args = parser.parse_args()
    try:
        if args.command == "generate":
            from .storage import create_suite
            result = create_suite(args.seed, args.groups, args.difficulty, args.split, args.output)
        elif args.command == "verify":
            from .storage import reproduce_suite, verify_suite
            result = reproduce_suite(args.suite) if args.regenerate else verify_suite(args.suite)
            print(json.dumps(result, indent=2))
            return 0 if result["accepted"] else 1
        elif args.command == "evaluate":
            from .evaluation import evaluate_suite
            config = {"api_key_env": args.api_key_env}
            if args.base_url:
                config["base_url"] = args.base_url
            result = evaluate_suite(args.suite, args.run_dir, args.provider, args.model, args.limit, **config)
        elif args.command == "export":
            from .storage import export_artifact
            result = {"export": str(export_artifact(args.kind, args.id))}
        else:
            import uvicorn
            uvicorn.run("plotproof.api:app", host=args.host, port=args.port)
            return 0
        print(json.dumps(result, indent=2))
        return 0
    except Exception as error:
        print(json.dumps({"status": "failed", "error": str(error)}))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
