"""What the website needs of the upload validator. The website runs on a plain Python without numpy;
the validator itself (user_inputs) runs in the GIS runtime as a subprocess."""

REPORT_NAME = 'report.json'

SAFE_GDAL_ENV = {
    'GDAL_DISABLE_READDIR_ON_OPEN': 'EMPTY_DIR',
    'CPL_VSIL_CURL_ALLOWED_EXTENSIONS': '.hydro2go-none',
    'GDAL_HTTP_TIMEOUT': '1',
    'GDAL_HTTP_MAX_RETRY': '0',
    'GDAL_PAM_ENABLED': 'NO',
    'GTIFF_REPORT_COMPD_CS': 'NO',
    'VSI_CACHE': 'FALSE',
}
