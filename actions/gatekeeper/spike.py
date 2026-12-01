import os
import sys

here = os.path.dirname(os.path.abspath(__file__))
print("SPIKE-OK: running from the action's own directory")
print("python", sys.version.split()[0])
print("action files:", sorted(os.listdir(here)))
print("caller repository:", os.environ.get("GITHUB_REPOSITORY"))
