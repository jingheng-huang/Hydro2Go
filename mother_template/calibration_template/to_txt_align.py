"""Write parameter.txt and group.txt for TSPROC from the CSV tables.

TSPROC reads these as whitespace-separated columns, so no field may contain
whitespace. Fail early with the offending row instead of writing a file that
TSPROC mis-parses.
"""

import os
import pandas as pd

path1 = os.path.abspath('./')


def _check_no_whitespace(df, source):
    for column in df.columns:
        bad = df[column].astype(str).str.contains(r"\s", regex=True)
        if bad.any():
            rows = df.index[bad].tolist()
            raise ValueError(
                f"{source}: column '{column}' contains whitespace in row(s) {rows}; "
                "TSPROC uses space-separated fields, so names and values must not contain spaces."
            )


for name in ('parameter', 'group'):
    file = os.path.join(path1, name + '.csv')
    save_file = os.path.join(path1, name + '.txt')
    df = pd.read_csv(file)
    _check_no_whitespace(df, file)
    df.to_csv(save_file, index=None, header=None, sep=' ')
