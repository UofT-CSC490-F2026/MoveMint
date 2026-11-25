"""Sit-to-stand form classification from MoveMint gold features."""

import sys

from .paths import ROOT

# The standalone commands also import the sibling a2 namespace. Keep this
# repository-layout adaptation at the package boundary, out of domain modules.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
