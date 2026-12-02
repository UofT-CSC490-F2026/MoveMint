"""Per-rep form classification (sit-to-stand, shoulder abduction, side leg raise) from MoveMint gold features."""

import sys

from .paths import ROOT

# The standalone commands also import data_pipeline from the repository root. Keep this
# repository-layout adaptation at the package boundary, out of domain modules.
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
