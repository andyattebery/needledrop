import argparse
import asyncio
import logging
import signal
from pathlib import Path

from needledrop.app import run
from needledrop.config import Config, load_config


async def _serve(config: Config) -> None:
    """Run until SIGTERM, which systemd and Docker stop the service with. run() then stops the outputs."""
    task = asyncio.current_task()
    terminated = False

    def terminate() -> None:
        nonlocal terminated
        terminated = True
        task.cancel()

    asyncio.get_running_loop().add_signal_handler(signal.SIGTERM, terminate)
    try:
        await run(config)
    except asyncio.CancelledError:
        if not terminated:
            raise


def main() -> None:
    parser = argparse.ArgumentParser(description="needledrop — vinyl record fingerprinting")
    parser.add_argument("--config", required=True, help="path to config.yaml")
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
    )

    config = load_config(Path(args.config))
    asyncio.run(_serve(config))


if __name__ == "__main__":
    main()
