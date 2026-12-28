"""Sandbox entrypoint: copy PREDICTED.json to /output/PREDICTED.json.

Runs offline in the make.fun grader sandbox (Python 3.13, no network,
no secrets). The live trading bot is bot.py, run by the entrant.
"""

import os
import shutil


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    src = os.path.join(here, "PREDICTED.json")
    if not os.path.exists(src):
        src = "/bot/PREDICTED.json"
    os.makedirs("/output", exist_ok=True)
    shutil.copyfile(src, "/output/PREDICTED.json")


if __name__ == "__main__":
    main()
