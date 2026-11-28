"""Runs all staging audit groups and saves their printed reports."""

import sys
import traceback

from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from pathlib import Path
from processing.audit.run_general_audits import (
    main as run_general_audits,
)
from processing.audit.run_auction_audits import (
    main as run_auction_audits,
)
from processing.audit.run_lot_audits import (
    main as run_lot_audits,
)
from processing.audit.run_bid_audits import (
    main as run_bid_audits,
)

# ----------------------------------------------------------------------
# AUDIT_OUTPUT
# ----------------------------------------------------------------------

class AuditOutput:
    """Write output to both the terminal and the audit report."""

    def __init__(self, terminal, report_file):
        self.terminal = terminal
        self.report_file = report_file

    def write(self, message):
        self.terminal.write(message)
        self.report_file.write(message)

        # Keep the saved report current while lengthy audits run.
        self.flush()

        return len(message)

    def flush(self):
        self.terminal.flush()
        self.report_file.flush()

# ----------------------------------------------------------------------
# MAIN
# ----------------------------------------------------------------------

def main():
    """Run every audit group and save the combined terminal output."""

    # Resolve runtime relative to the project root, rather than the
    # directory from which the command happens to be executed.
    project_root = Path(__file__).resolve().parents[2]

    report_directory = (
        project_root
        / "runtime"
        / "audits"
        / "staging"
    )

    report_directory.mkdir(
        parents=True,
        exist_ok=True,
    )

    # Microseconds distinguish reports started within the same second.
    timestamp = datetime.now().strftime(
        "%Y-%m-%d_%H%M%S_%f"
    )

    report_path = (
        report_directory
        / f"staging_audit_{timestamp}.txt"
    )

    with report_path.open(
        "x",
        encoding="utf-8",
    ) as report_file:

        standard_output = AuditOutput(
            sys.stdout,
            report_file,
        )

        error_output = AuditOutput(
            sys.stderr,
            report_file,
        )

        # Capture print output and Python stderr from all called runners.
        # Both remain visible in the terminal.
        with (
            redirect_stdout(standard_output),
            redirect_stderr(error_output),
        ):
            print(f"Audit report: {report_path}")

            try:
                run_general_audits()
                run_auction_audits()
                run_lot_audits()
                run_bid_audits()

            except Exception:
                # Save the traceback before output redirection ends.
                print(
                    "\nAudit execution failed. "
                    "The report contains partial results.",
                    file=sys.stderr,
                )

                traceback.print_exc()

                # Return a failing exit status without printing
                # the same traceback a second time.
                raise SystemExit(1)

            print("\nCompleted all staging audit groups.")


if __name__ == "__main__":
    main()