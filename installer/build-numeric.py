# SPDX-License-Identifier: GPL-3.0-only
"""Build the optional Cython numeric kernels into a fresh output directory."""
import argparse
from pathlib import Path
import tempfile

from Cython.Build import cythonize
from setuptools import Distribution, Extension

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument("--output-dir", type=Path, required=True)
args = parser.parse_args()
root = Path(__file__).resolve().parents[1]
output = args.output_dir.resolve()
output.mkdir(parents=True, exist_ok=True)
with tempfile.TemporaryDirectory(prefix="nop-numeric-") as scratch:
    extensions = cythonize(
        [Extension("nop_numeric", [str(root / "nop_numeric.pyx")])],
        build_dir=scratch, compiler_directives={"language_level": 3,
        "annotation_typing": False, "infer_types": False, "emit_code_comments": False})
    dist = Distribution({"ext_modules": extensions})
    command = dist.get_command_obj("build_ext")
    command.build_lib = str(output)
    command.build_temp = scratch
    command.ensure_finalized()
    command.run()
