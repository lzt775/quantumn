"""Read an explicit slice of Qlib binary quotes for independent audits."""
from pathlib import Path

import numpy as np


def read_binary_slice(data_dir: Path, symbol: str, field: str, start: int, stop: int) -> np.ndarray:
    if type(start) is not int or type(stop) is not int or start<0 or stop<=start:
        raise ValueError('invalid half-open calendar slice')
    path=data_dir/'features'/symbol.lower()/f'{field}.day.bin'
    with path.open('rb') as stream:
        header=np.fromfile(stream,dtype='<f4',count=1)
        if len(header)!=1 or not np.isfinite(header[0]) or header[0]<0 or header[0]!=int(header[0]):
            raise ValueError('invalid quote calendar offset')
        offset=int(header[0])
        result=np.full(stop-start,np.nan,dtype=float)
        beginning=max(start,offset)
        if beginning<stop:
            stream.seek(4+4*(beginning-offset))
            values=np.fromfile(stream,dtype='<f4',count=stop-beginning).astype(float)
            result[beginning-start:beginning-start+len(values)]=values
    return result
