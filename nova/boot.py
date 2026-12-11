"""What the app runs first. It always comes from inside the app, never from an update.

It carries out a data copy you asked for, picks which version of the program to start
(checking an installed update's signature), and hands over to it.
"""
import os
import sys
from pathlib import Path

from . import config, migrate, updates

BUNDLED = Path(__file__).resolve().parent.parent


def prepare(home=None, data=None):
    """Returns the program folder to run."""
    home, data = Path(home or config.HOME), Path(data or config.DATA_DIR)
    home.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(str(home), 0o700)
    try:
        done = migrate.apply_pending(home, data)
        if done:
            print(done, flush=True)
    except OSError as err:
        raise SystemExit("Copying your data did not finish (%s). Nothing was deleted; see %s"
                         % (err, home / "migration"))
    return updates.choose(home, BUNDLED, updates.public_key())


def main():
    os.umask(0o077)
    program = prepare()
    environment = dict(os.environ, PYTHONPATH=str(program), PYTHONDONTWRITEBYTECODE="1")
    os.chdir(str(program))
    os.execve(sys.executable, [sys.executable, "-B", "-m", "nova.start"], environment)


if __name__ == "__main__":
    main()
