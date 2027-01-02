"""CLI entry: ``python -m voice_ai.cost_guard``."""

import logging

from voice_ai.cost_guard.cli import main

# Here a trip is only simulated, so it stays out of the log. In the server, the log
# must show what the package reports.
logging.getLogger("voice_ai.cost_guard").addHandler(logging.NullHandler())

raise SystemExit(main())
