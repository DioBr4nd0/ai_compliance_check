"""
Start the arq worker with visible error output.

Usage:  python run_worker.py
"""

import asyncio
import sys
import logging

# Force all output to be unbuffered
sys.stdout.reconfigure(line_buffering=True)
sys.stderr.reconfigure(line_buffering=True)

# Show arq's own logs
logging.basicConfig(
    level=logging.DEBUG,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    stream=sys.stdout,
)


def main():
    print("=" * 60)
    print("  COMPLIANCE CHECKER WORKER")
    print("=" * 60)
    print(f"  Attempting to import worker settings...")

    try:
        from app.worker.tasks import WorkerSettings
        print(f"  ✓ WorkerSettings imported")
        print(f"  ✓ Redis: {WorkerSettings.redis_settings.host}:{WorkerSettings.redis_settings.port}")
        print(f"  ✓ Functions: {[f.__name__ for f in WorkerSettings.functions]}")
        print(f"  ✓ Max jobs: {WorkerSettings.max_jobs}")
    except Exception as exc:
        print(f"  ✗ IMPORT FAILED: {exc}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    print("=" * 60)
    print("  Starting arq worker...")
    print("=" * 60)

    from arq import run_worker

    try:
        run_worker(WorkerSettings)
    except KeyboardInterrupt:
        print("\nWorker stopped.")
    except Exception as exc:
        print(f"Worker crashed: {exc}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()