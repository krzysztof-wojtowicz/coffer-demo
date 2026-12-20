"""Builds the sandbox image under the tag the API expects (`make sandbox-image`)."""

import subprocess
import sys

from coffer.advisor.sandbox import SANDBOX_DIR, image_ref


def main() -> int:
    tag = image_ref()
    print(f"building {tag}")
    return subprocess.run(["docker", "build", "-t", tag, str(SANDBOX_DIR)]).returncode


if __name__ == "__main__":
    sys.exit(main())
