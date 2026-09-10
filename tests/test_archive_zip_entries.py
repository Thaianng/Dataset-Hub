"""Exercise duplicate ZIP member handling with actual ZIP bytes."""
import io
import warnings
import zipfile
import pytest
from storage_api.archive_review_zip import unique_zip_entries


@pytest.mark.parametrize('second', [b'config', b'change', b'longer config'])
def test_duplicate_zip_content(second: bytes) -> None:
    output = io.BytesIO()
    with zipfile.ZipFile(output, 'w') as archive:
        archive.writestr('data.yaml', b'config')
        with warnings.catch_warnings():
            warnings.simplefilter('ignore', UserWarning)
            archive.writestr('data.yaml', second)
    output.seek(0)
    with zipfile.ZipFile(output) as archive:
        if second == b'config':
            entries = unique_zip_entries(archive)
            assert len(entries) == 1
            assert archive.read(entries[0]) == b'config'
        else:
            with pytest.raises(ValueError, match='Conflicting archive entries'):
                unique_zip_entries(archive)
