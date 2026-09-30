import io

import pytest
from PIL import Image

from storage_api.errors import ImageProbeError
from storage_api.probe import probe_image


def test_small_ocr_crops_keep_original_dimensions() -> None:
    content = io.BytesIO()
    Image.new('RGB', (259, 18), 'white').save(content, format='JPEG')
    result = probe_image(content.getvalue())
    assert (result.width, result.height, result.mime) == (259, 18, 'image/jpeg')
    with pytest.raises(ImageProbeError):
        probe_image(b'not an image')
