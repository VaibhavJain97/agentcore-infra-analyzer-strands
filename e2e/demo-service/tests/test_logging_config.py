import logging
import os
import tempfile
import unittest
from unittest import mock


class LoggingConfigTest(unittest.TestCase):
    def test_logs_to_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.dict(os.environ, {"DEMO_SERVICE_LOG_DIR": tmp}):
                import importlib

                from app import logging_config

                importlib.reload(logging_config)
                log = logging_config.configure_logging()
                log.info("hello")
                for h in log.handlers:
                    h.flush()
                with open(os.path.join(tmp, "app.log")) as f:
                    self.assertIn("hello", f.read())
                for h in log.handlers:
                    h.close()
                logging.getLogger("demo-service").handlers.clear()


if __name__ == "__main__":
    unittest.main()
