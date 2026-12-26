# Typhoon Yagi (2024) WRF data

Long Wen (2024), [radar observations and WRF simulations of Typhoon Yagi
(2024)](https://zenodo.org/records/13986793), Zenodo,
[DOI 10.5281/zenodo.13986793](https://doi.org/10.5281/zenodo.13986793).
The source dataset uses [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
Please retain the attribution, link to the license and describe your changes
when sharing derived products.

The bundled manifest selects the 47 d03 WRF outputs and omits the radar
files. It preserves the published names, byte counts, checksums and download
URLs and adds scheme and time labels parsed from the names. Data files
download unchanged. The package includes only the manifest.

| Scheme | File times on 2024-09-05 | Count |
|---|---|---:|
| THOM (Thompson) | 00:00 through 23:00 | 24 |
| WDM6 | 00:00 through 22:00 | 23 |

The whole selection is 48,426,487,076 bytes (48.43 GB). A file is about
1 GB. WDM6 has no 23:00 entry. Use 00:00–22:00 for a same-hour comparison
and check the internal NetCDF time coordinates after import.

## List first

Run these commands after installing the package. Listing is offline.
The inclusive bounds use ISO model times without a time-zone conversion.
Add `--json` to return the rows, source information and total bytes.

```sh
python -m wrf_webvis.app.services.yagi --list
python -m wrf_webvis.app.services.yagi --scheme THOM --start 2024-09-05T00 --end 2024-09-05T01 --json
```

## Download a selection

```sh
python -m wrf_webvis.app.services.yagi --file wrfout_d03_2024-09-05_00_00_00_THOM --download --dest ./Yagi
python -m wrf_webvis.app.services.yagi --scheme WDM6 --start 2024-09-05T00 --end 2024-09-05T01 --download --dest ./Yagi
```

Omitting all filters with `--download` selects all 47 files. Choose
`Yagi/THOM` or `Yagi/WDM6` as separate input directories in WebVis.
Each represents a separate model run.

Run the same command again after interruption. The client checks existing
files and resumes temporary files under `Yagi/.partial/` by HTTP byte range.
A server that ignores Range may retransmit the prefix. Only complete files
whose byte count and Zenodo MD5 both match move into the scheme directory.
A failed checksum leaves a file with an `.invalid-…` suffix in staging for
inspection. Retrying starts a fresh copy. A different existing target is
preserved and reported as an error. These checks validate the transfer.
They do not establish the completeness of WRF variables or the suitability
of this simulation for a particular physical diagnostic.
