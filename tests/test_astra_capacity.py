import importlib.util
from pathlib import Path
import pytest

spec = importlib.util.spec_from_file_location('capacity', Path(__file__).parents[1]/'deploy/vps-observability/astra_capacity.py')
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
G = guard.GIB


def test_capacity_reserves_largest_database_operation(monkeypatch):
    receipt = {'at':100,'bytes':dict(objects=10*G,collections=123,exports=2*G)}
    assert guard.margins(49*G,5*G,receipt,101)['reserve']==G
    assert guard.margins(71*G,31*G,receipt,101)['reserve']==-G
    with pytest.raises(ValueError):
        guard.margins(90*G,5*G,receipt,10900)
    monkeypatch.setattr(guard,'read',lambda:guard.margins(100*G,5*G,receipt,101))
    assert guard.main()==0
    receipt['bytes']['objects']=24*G
    assert guard.main()==1
    del receipt['bytes']['objects']
    assert guard.main()==1

