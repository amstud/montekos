import io
import struct
import threading
import unittest
from unittest import mock
import zlib
from pathlib import Path
from PIL import Image,ImageOps,JpegImagePlugin
import test_app
from montek.db import get_db
from montek.services import one
from montek.photos import normalize_photo,save_upload
from werkzeug.datastructures import FileStorage


class PhonePhotoTests(unittest.TestCase):
    def setUp(self):
        self.case=test_app.MontekTests()
        self.case.setUp()

    def tearDown(self):
        self.case.tearDown()

    def image(self,kind='JPEG',size=(48,32)):
        output=io.BytesIO()
        with Image.new('RGB',size,'blue') as image:
            image.save(output,format=kind)
        return output.getvalue()

    def normalized(self,data,filename='camera.jpg'):
        return self.case.post('/photos/normalize',{'photo':(io.BytesIO(data),filename)})

    def test_normalization_is_csrf_protected_and_does_not_create_a_photo_file(self):
        case=self.case
        denied=case.client.post('/photos/normalize',data={'photo':(io.BytesIO(self.image()),'camera.jpg')})
        self.assertEqual(denied.status_code,400)
        denied.request.environ['wsgi.input'].close()
        response=self.normalized(self.image())
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.mimetype,'image/jpeg')
        self.assertEqual(response.headers['Cache-Control'],'private, no-store')
        self.assertEqual(set(Path(case.app.config['UPLOAD_FOLDER']).iterdir()),case.initial_photos)
        with Image.open(io.BytesIO(response.get_data())) as image:
            self.assertEqual(image.size,(48,32))
        response.close()

    def test_preview_is_generated_without_browser_canvas_and_upload_retains_detail(self):
        raw=self.image(size=(4032,3024))
        full=self.normalized(raw)
        self.assertEqual(full.status_code,200)
        jpeg=full.get_data();full.close()
        preview=self.case.post('/photos/normalize?preview=1',{'photo':(io.BytesIO(jpeg),'camera.jpg')})
        self.assertEqual(preview.status_code,200)
        with Image.open(io.BytesIO(jpeg)) as image:
            self.assertEqual(image.size,(1280,960))
        with Image.open(io.BytesIO(preview.get_data())) as image:
            self.assertEqual(image.size,(640,480))
            self.assertFalse(image.getexif())
        preview.close()
        self.assertEqual(set(Path(self.case.app.config['UPLOAD_FOLDER']).iterdir()),self.case.initial_photos)

    def test_customer_can_prepare_private_thumbnail_but_csrf_is_still_required(self):
        self.case.start_customer()
        raw=self.image(size=(960,1280))
        response=self.case.post('/photos/normalize?preview=1',{'photo':(io.BytesIO(raw),'camera.jpg')})
        self.assertEqual(response.status_code,200)
        with Image.open(io.BytesIO(response.get_data())) as image:
            self.assertEqual(image.size,(480,640))
        response.close()
        denied=self.case.client.post('/photos/normalize?preview=1',data={'photo':(io.BytesIO(raw),'camera.jpg')})
        self.assertEqual(denied.status_code,400)
        denied.request.environ['wsgi.input'].close()

    def test_native_48_megapixel_camera_photo_is_resized_not_rejected(self):
        raw=self.image(size=(8000,6000))
        loads=[]
        original_load=JpegImagePlugin.JpegImageFile.load
        def traced_load(image,*args,**kwargs):
            loads.append(image.size)
            return original_load(image,*args,**kwargs)
        with mock.patch.object(JpegImagePlugin.JpegImageFile,'load',traced_load):
            response=self.normalized(raw)
        self.assertEqual(response.status_code,200)
        self.assertTrue(loads)
        self.assertTrue(all(width*height<=2000*1500 for width,height in loads),
                        f'Native JPEG must use decoder draft before pixel allocation: {loads}')
        with Image.open(io.BytesIO(response.get_data())) as image:
            self.assertEqual(image.size,(1280,960))
        response.close()

    def test_large_rotated_photo_is_small_before_orientation_copy(self):
        output=io.BytesIO()
        with Image.new('RGB',(4032,3024),'blue') as image:
            exif=Image.Exif()
            exif[274]=6
            exif[270]='private large camera metadata'
            image.save(output,format='JPEG',exif=exif)
        sizes=[]
        original_transpose=ImageOps.exif_transpose
        def traced_transpose(image,*args,**kwargs):
            sizes.append(image.size)
            return original_transpose(image,*args,**kwargs)
        with mock.patch('montek.photos.ImageOps.exif_transpose',traced_transpose):
            response=self.normalized(output.getvalue())
        self.assertEqual(response.status_code,200)
        self.assertEqual(sizes,[(1280,960)])
        with Image.open(io.BytesIO(response.get_data())) as normalized:
            self.assertEqual(normalized.size,(960,1280))
            self.assertFalse(normalized.getexif())
        response.close()

    def test_server_allocation_failure_keeps_form_error_instead_of_crashing(self):
        with mock.patch('montek.photos.ImageOps.exif_transpose',side_effect=MemoryError):
            response=self.normalized(self.image())
        self.assertEqual(response.status_code,422)
        self.assertEqual(response.json['error'],'La photo est trop grande. Choisissez une image plus petite.')
        self.assertEqual(set(Path(self.case.app.config['UPLOAD_FOLDER']).iterdir()),self.case.initial_photos)

    def test_phone_orientation_is_preserved_and_private_metadata_is_removed(self):
        output=io.BytesIO()
        with Image.new('RGB',(48,32),'blue') as image:
            exif=Image.Exif()
            exif[274]=6
            exif[270]='private camera metadata'
            image.save(output,format='JPEG',exif=exif)
        response=self.normalized(output.getvalue())
        self.assertEqual(response.status_code,200)
        with Image.open(io.BytesIO(response.get_data())) as normalized:
            self.assertEqual(normalized.size,(32,48))
            self.assertFalse(normalized.getexif())
        response.close()

    def test_native_heic_can_preview_then_persist_on_client_intake(self):
        case=self.case
        case.start_customer()
        raw=self.image(kind='HEIF')
        preview=self.normalized(raw,'IMG_001.HEIC')
        self.assertEqual(preview.status_code,200)
        jpeg=preview.get_data()
        preview.close()
        self.assertEqual(set(Path(case.app.config['UPLOAD_FOLDER']).iterdir()),case.initial_photos)
        response=case.post('/intake',{**case.customer_data(),'photo':(io.BytesIO(jpeg),'IMG_001.jpg')})
        self.assertEqual(response.status_code,302)
        with case.app.app_context():
            intake=get_db().execute('SELECT * FROM intakes').fetchone()
            repair=one('repairs',intake['repair_id'])
            self.assertTrue(intake['photo'])
            self.assertEqual(repair['photo'],intake['photo'])
            self.assertTrue(repair['acceptance_signature'])
            stored=intake['photo']
        receipt=case.client.get('/intake/receipt')
        self.assertEqual(receipt.status_code,200)
        self.assertIn('/intake/photo',receipt.get_data(as_text=True))
        photo=case.client.get('/intake/photo')
        self.assertEqual(photo.status_code,200)
        self.assertEqual(photo.mimetype,'image/jpeg')
        photo.close()
        self.assertTrue((Path(case.app.config['UPLOAD_FOLDER'])/stored).exists())

    def test_raw_heic_also_persists_when_browser_cannot_replace_filelist(self):
        case=self.case
        case.start_customer()
        response=case.post('/intake',{**case.customer_data(),'photo':(io.BytesIO(self.image(kind='HEIF')),'native.HEIC')})
        self.assertEqual(response.status_code,302)
        with case.app.app_context():
            intake=get_db().execute('SELECT * FROM intakes').fetchone()
            photo=intake['photo']
        with Image.open(Path(case.app.config['UPLOAD_FOLDER'])/photo) as image:
            self.assertEqual(image.format,'JPEG')
            self.assertEqual(image.size,(48,32))

    def test_diagnostic_camera_photos_are_saved_and_displayed(self):
        case=self.case
        response=case.post('/repairs/1/diagnosis',{'diagnosis':'Caméra testée',
            'photos':[(io.BytesIO(self.image(kind='HEIF')),'camera.HEIC'),(io.BytesIO(self.image()),'second.jpg')]})
        self.assertEqual(response.status_code,302)
        with case.app.app_context():
            rows=get_db().execute('SELECT * FROM repair_photos WHERE repair_id=1 ORDER BY id').fetchall()
            self.assertEqual(len(rows),2)
            self.assertEqual(one('repairs',1)['diagnosis'],'Caméra testée')
        html=case.client.get('/repairs/1/diagnosis').get_data(as_text=True)
        for row in rows:
            url=f'/repairs/1/diagnosis/photos/{row["id"]}'
            self.assertIn(url,html)
            photo=case.client.get(url)
            self.assertEqual(photo.status_code,200)
            self.assertEqual(photo.mimetype,'image/jpeg')
            photo.close()

    def test_malformed_photo_and_pixel_bomb_have_visible_errors_and_no_saved_files(self):
        invalid=self.normalized(b'not an image','fake.heic')
        self.assertEqual(invalid.status_code,422)
        self.assertIn('error',invalid.json)
        # Oversized PNG dimensions are rejected before decompression or allocation.
        dimensions=struct.pack('>IIBBBBB',8001,8000,8,2,0,0,0)
        def chunk(name,data):
            return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data))
        bomb=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',dimensions)+chunk(b'IDAT',b'')+chunk(b'IEND',b'')
        oversized=self.normalized(bomb,'huge.png')
        self.assertEqual(oversized.status_code,422)
        self.assertEqual(oversized.json['error'],'Image trop grande.')
        self.assertEqual(set(Path(self.case.app.config['UPLOAD_FOLDER']).iterdir()),self.case.initial_photos)

    def test_large_png_is_rejected_before_its_pixels_are_decoded(self):
        dimensions=struct.pack('>IIBBBBB',4001,4000,8,2,0,0,0)
        def chunk(name,data):
            return struct.pack('>I',len(data))+name+data+struct.pack('>I',zlib.crc32(name+data))
        raw=b'\x89PNG\r\n\x1a\n'+chunk(b'IHDR',dimensions)+chunk(b'IDAT',b'')+chunk(b'IEND',b'')
        from PIL import PngImagePlugin
        with mock.patch.object(PngImagePlugin.PngImageFile,'load',side_effect=AssertionError('Full-resolution PNG must not be decoded')):
            response=self.normalized(raw,'large.png')
        self.assertEqual(response.status_code,422)
        self.assertEqual(response.json['error'],'Cette image dépasse 16 mégapixels. Prenez une photo en résolution standard ou choisissez une image JPEG.')

    def test_heic_uses_compatible_embedded_thumbnail_before_native_load(self):
        output=io.BytesIO()
        with Image.new('RGB',(1024,768),'blue') as image:
            image.save(output,format='HEIF',thumbnails=[768])
        from pillow_heif.as_plugin import _LibHeifImageFile
        loads=[]
        original_load=_LibHeifImageFile.load
        def traced_load(image,*args,**kwargs):
            loads.append(image.size)
            return original_load(image,*args,**kwargs)
        # Use a small synthetic file and a lower test budget to exercise the
        # exact fallback used by a native 48 MP HEIC without a large fixture.
        with mock.patch('montek.photos.MAX_DECODE_PIXELS',500000),mock.patch.object(_LibHeifImageFile,'load',traced_load):
            normalized=normalize_photo(output.getvalue())
        self.assertTrue(loads)
        self.assertTrue(all(width*height<=500000 for width,height in loads),loads)
        with Image.open(io.BytesIO(normalized)) as image:
            self.assertEqual(image.size,(768,576))

    def test_heic_without_thumbnail_is_rejected_before_native_load(self):
        from pillow_heif.as_plugin import _LibHeifImageFile
        raw=self.image(kind='HEIF',size=(1024,768))
        with mock.patch('montek.photos.MAX_DECODE_PIXELS',500000),mock.patch.object(_LibHeifImageFile,'load',side_effect=AssertionError('Native HEIC must not be allocated')):
            response=self.normalized(raw,'large.heic')
        self.assertEqual(response.status_code,422)
        self.assertIn('16 mégapixels',response.json['error'])

    def test_upload_is_opened_as_spooled_stream_without_whole_file_read(self):
        upload=FileStorage(io.BytesIO(self.image()),filename='camera.jpg')
        streams=[]
        original_open=Image.open
        def traced_open(stream,*args,**kwargs):
            streams.append(stream)
            return original_open(stream,*args,**kwargs)
        with self.case.app.app_context(),mock.patch.object(upload,'read',side_effect=AssertionError('No complete upload copy')),mock.patch('montek.photos.Image.open',traced_open):
            name=save_upload(upload)
        self.assertEqual(streams,[upload.stream])
        self.assertTrue((Path(self.case.app.config['UPLOAD_FOLDER'])/name).exists())
        upload.close()

    def test_conversions_across_requests_never_decode_simultaneously(self):
        raw=self.image()
        entered=threading.Event()
        attempted=threading.Event()
        simultaneous=threading.Event()
        release=threading.Event()
        active=0
        maximum=0
        outputs=[]
        errors=[]
        original_transpose=ImageOps.exif_transpose
        def traced_transpose(image,*args,**kwargs):
            nonlocal active,maximum
            active+=1
            maximum=max(maximum,active)
            if active>1:
                simultaneous.set()
            entered.set()
            release.wait(2)
            try:
                return original_transpose(image,*args,**kwargs)
            finally:
                active-=1
        def convert(second=False):
            try:
                if second:
                    attempted.set()
                outputs.append(normalize_photo(raw))
            except Exception as error:
                errors.append(error)
        with mock.patch('montek.photos.ImageOps.exif_transpose',traced_transpose):
            first=threading.Thread(target=convert)
            second=threading.Thread(target=convert,args=(True,))
            first.start()
            self.assertTrue(entered.wait(2))
            second.start()
            try:
                self.assertTrue(attempted.wait(2))
                self.assertFalse(simultaneous.wait(.05),'Second request must wait before decoding')
            finally:
                release.set()
            first.join(3)
            second.join(3)
        self.assertFalse(first.is_alive() or second.is_alive())
        self.assertFalse(errors,errors)
        self.assertEqual(len(outputs),2)
        self.assertEqual(maximum,1)

    def test_temporary_pixel_cores_are_closed_after_transparent_conversion(self):
        output=io.BytesIO()
        with Image.new('RGBA',(40,20),(255,0,0,0)) as source:
            source.save(output,'PNG')
        converted=[]
        original_convert=Image.Image.convert
        def traced_convert(image,*args,**kwargs):
            result=original_convert(image,*args,**kwargs)
            converted.append(result)
            return result
        with mock.patch.object(Image.Image,'convert',traced_convert):
            normalized=normalize_photo(output.getvalue())
        self.assertTrue(converted)
        for image in converted:
            with self.assertRaises(ValueError):
                image.getpixel((0,0))
        with Image.open(io.BytesIO(normalized)) as image:
            self.assertEqual(image.mode,'RGB')
            self.assertEqual(image.getpixel((0,0)),(255,255,255))


if __name__=='__main__':
    unittest.main()
