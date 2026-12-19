"""Native launcher: ``python -m drsim.backend``."""

import uvicorn

from drsim.backend.config import Settings
from drsim.backend.main import create_app


def main() -> None:
    settings = Settings()
    uvicorn.run(
        create_app(settings),
        host=settings.api_host,
        port=settings.api_port,
        workers=1,  # explicit, so an inherited WEB_CONCURRENCY cannot change it
    )


if __name__ == "__main__":
    main()
