import os
import sys
from datetime import UTC, datetime

from papyr.evaluation.cli import main

sys.exit(main(sys.argv[1:], now=lambda: datetime.now(UTC), environ=os.environ))
