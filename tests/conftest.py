"""
Shared test setup (pytest loads this automatically).

- Puts src/ on the import path so tests can `import validator`.
- Sets FAKE AWS settings so tests never touch a real AWS account.
  moto (the AWS mocking library) intercepts every boto3 call.
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

# Fake values only - these are not real credentials.
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ["AWS_DEFAULT_REGION"] = "us-west-2"
