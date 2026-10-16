"""Synthetic device photos for isolated test requests; no application bypass."""
from io import BytesIO
from PIL import Image


def device_photo():
    stream=BytesIO()
    Image.new("RGB",(48,32),"orange").save(stream,"JPEG")
    stream.seek(0)
    return stream,"test-device.jpg"
