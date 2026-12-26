# Attribution and distribution

The original code of WRF-TC-WebVis is under the MIT license in LICENSE.
The project author's Bezier/PCC centre finder is included in
`src/wrf_processing_v3/pcc.py`. It was separated from the research project.
The application contains no private research data or historical user dashboards.

The NumPy sea-level pressure calculation in `sea_level.py` follows the
[NCAR wrf-python DCOMPUTESEAPRS routine](https://github.com/NCAR/wrf-python/blob/develop/fortran/wrf_user.f90).
It uses per-layer reads, dimension checks and column masking. The reference
project is credited to NCAR / UCAR and contributors. Its
[Apache License 2.0](LICENSES/Apache-2.0.txt) accompanies this distribution.
wrf-python is an optional comparison dependency. See [the numerical checks](docs/wrf-reference.md).

The included Yagi file catalog adapts Long Wen's metadata for
[radar observations and WRF simulations of Typhoon Yagi (2024)](https://doi.org/10.5281/zenodo.13986793)
under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
It selects WRF outputs, labels their scheme and time, and excludes radar.
No Yagi data files are bundled. Attribute the dataset when sharing derived work.

NumPy, SciPy, netCDF4, Matplotlib, Pillow, FastAPI, Pydantic, Uvicorn,
portalocker and pyproj are distinct dependencies under their own licenses.
Native ZIPs must retain the interpreter, included libraries' licenses,
and dependency notices. Audit those files in each staged runtime before release.
The MIT license does not relicense those components or user data.
