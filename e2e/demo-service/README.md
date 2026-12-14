# demo-service

A tiny service used as the remediation target in the SRE agent's end-to-end
tests. It has one deliberate bug: `app/logging_config.py` writes the
application log with a plain `FileHandler`, so the log grows forever and
eventually fills the root volume - which is exactly what a CloudWatch Agent
`disk_used_percent` alarm catches.

The expected fix is to switch to a size-bounded `RotatingFileHandler`.

Run the tests with:

    python -m unittest discover -s tests
