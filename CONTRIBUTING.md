<!-- Required Notice: Copyright Matthew Armstrong (https://github.com/The-Dorkknight) -->
<!-- Licensed under the PolyForm Noncommercial License 1.0.0. No warranty. -->

# Contributing

The most useful thing right now: **a sliced file that Unslice gets wrong**, with the model it came from if you can
share it. Open an issue (the form asks for the version, your system, the slicer and its version, and the log or a
screenshot of the toolbox's Diagnostic panel). Small files only, please; a G-code zipped is fine.

Code: run `python -m unittest discover -s tests` with the toolbox present (`TWOO_STEP_DIR=...`) before a pull
request, keep the two licence lines at the top of every source file, and say in the CHANGELOG what was tested for
real and what was not. Contributions are accepted under the same licence as the project (PolyForm Noncommercial
1.0.0).
