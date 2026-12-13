import gzip
import hashlib
from io import BytesIO
from unittest.mock import Mock
import pytest
from botocore.exceptions import ClientError
from scripts.astra_r2_recover import recover


def test_only_verified_missing_keys_are_created():
    key = hashlib.sha256(b'owned').hexdigest()
    data = gzip.compress(b'owned')
    source, live = Mock(), Mock()
    missing = ClientError({'Error':{'Code':'NoSuchKey'}},'GetObject')
    def item(blob):
        return {'Body':BytesIO(blob)}
    live.get_object.side_effect = [missing,item(data),item(data),missing,missing]
    source.get_object.side_effect = [item(data),item(gzip.compress(b'wrong')),missing]
    def run():
        return recover(key,(source,'original'),(live,'live'))
    assert run() == run() == data
    with pytest.raises(ValueError):
        run()
    assert run() is None
    live.put_object.assert_called_once_with(Bucket='live',Key='private/catalog/evidence/'+key+'.json.gz',
                                            Body=data,ContentType='application/gzip',IfNoneMatch='*')
    source.put_object.assert_not_called()
