"""Conservative, local comparison with the shop's reference photographs.

This proposes a visually close reference; it cannot identify an unseen model.
Prices never come from image analysis and variants must be confirmed by staff.
"""
import base64
import json
import math
from PIL import Image,ImageChops,ImageFilter,ImageOps,ImageStat

def foreground_view(image):
    """Remove a uniform backdrop without erasing pale or thin accessories.

    A border majority, rather than only four corner pixels, tolerates a shadow
    or a hand in one corner. Busy backgrounds are preserved for CLIP instead.
    """
    image=image.copy()
    image.thumbnail((320,320))
    points=[]
    for step in range(20):
        x=round((image.width-1)*step/19)
        y=round((image.height-1)*step/19)
        points.extend((image.getpixel((x,0)),image.getpixel((x,image.height-1)),
                       image.getpixel((0,y)),image.getpixel((image.width-1,y))))
    bins={}
    for pixel in points:
        key=tuple(channel//32 for channel in pixel)
        bins.setdefault(key,[]).append(pixel)
    cluster=max(bins.values(),key=len)
    background=tuple(sorted(pixel[channel] for pixel in cluster)[len(cluster)//2] for channel in range(3))
    close=lambda pixel:max(abs(pixel[channel]-background[channel]) for channel in range(3))<48
    if sum(close(pixel) for pixel in points)<len(points)*.65:
        return image,None
    difference=ImageChops.difference(image,Image.new("RGB",image.size,background))
    channels=difference.split()
    magnitude=ImageChops.lighter(ImageChops.lighter(channels[0],channels[1]),channels[2])
    mask=magnitude.point(lambda value:255 if value>35 else 0)
    # A small closing joins cable edges; no opening which would delete thin wires.
    mask=mask.filter(ImageFilter.MaxFilter(3)).filter(ImageFilter.MinFilter(3))
    bounds=mask.getbbox()
    if not bounds or (bounds[2]-bounds[0])*(bounds[3]-bounds[1])<image.width*image.height*.015:
        return image,None
    inset=max(2,round(max(image.size)*.02))
    bounds=(max(0,bounds[0]-inset),max(0,bounds[1]-inset),min(image.width,bounds[2]+inset),min(image.height,bounds[3]+inset))
    crop=image.crop(bounds)
    crop_mask=mask.crop(bounds)
    clean=Image.new("RGB",crop.size,"white")
    clean.paste(crop,mask=crop_mask)
    image.close()
    return clean,crop_mask

def _robust_features(image):
    foreground,mask=foreground_view(image)
    try:
        samples=[]
        hsv=foreground.convert("HSV")
        values=hsv.tobytes()
        hue=[0]*12
        for index in range(0,len(values),3):
            if values[index+1]>30 and values[index+2]>30:
                hue[min(11,values[index]*12//256)]+=1
        hue=[value/max(1,sum(hue)) for value in hue]
        hsv.close()
        for turns in range(4):
            rotated=foreground.rotate(90*turns,expand=True)
            normalized=ImageOps.pad(rotated,(24,24),color="white",method=Image.Resampling.LANCZOS)
            gray=ImageOps.autocontrast(normalized.convert("L"),cutoff=1)
            edge=gray.filter(ImageFilter.FIND_EDGES)
            entry={"gray":base64.b64encode(gray.tobytes()).decode("ascii"),
                   "edge":base64.b64encode(edge.tobytes()).decode("ascii")}
            if mask is not None:
                rotated_mask=mask.rotate(90*turns,expand=True)
                silhouette=ImageOps.pad(rotated_mask,(24,24),color=0,method=Image.Resampling.BILINEAR)
                entry["mask"]=base64.b64encode(silhouette.tobytes()).decode("ascii")
                rotated_mask.close();silhouette.close()
            samples.append(entry)
            rotated.close();normalized.close();gray.close();edge.close()
        return {"v":2,"samples":samples,"ratio":max(foreground.size)/min(foreground.size),"hue":hue}
    finally:
        foreground.close()
        if mask is not None:
            mask.close()

def photo_features(path):
    with Image.open(path) as source:
        image=ImageOps.exif_transpose(source).convert("RGB")
        image.thumbnail((320,320))
    robust=_robust_features(image)
    # A plain, reasonably uniform backdrop makes small framing differences less
    # important. With a busy backdrop, preserve the complete reference instead.
    corners=[image.getpixel(point) for point in ((0,0),(image.width-1,0),(0,image.height-1),(image.width-1,image.height-1))]
    background=tuple(round(sum(pixel[i] for pixel in corners)/4) for i in range(3))
    if max(abs(pixel[i]-background[i]) for pixel in corners for i in range(3))<28:
        difference=ImageChops.difference(image,Image.new("RGB",image.size,background)).convert("L")
        bounds=difference.point(lambda value:255 if value>28 else 0).getbbox()
        if bounds and (bounds[2]-bounds[0])*(bounds[3]-bounds[1])>image.width*image.height*.015:
            image=image.crop(bounds)
    quality=max(ImageStat.Stat(image).stddev)
    ratio=image.width/image.height
    normalized=ImageOps.pad(image,(24,24),color=(255,255,255),method=Image.Resampling.LANCZOS)
    gray=list(normalized.convert("L").resize((13,12),Image.Resampling.LANCZOS).tobytes())
    bits=sum((gray[y*13+x]>gray[y*13+x+1])<<index for index,(y,x) in enumerate((y,x) for y in range(12) for x in range(12)))
    histogram=normalized.histogram()
    buckets=[sum(histogram[channel*256+bucket*32:channel*256+(bucket+1)*32])/576
             for channel in range(3) for bucket in range(8)]
    return {"v":1,"rgb":base64.b64encode(normalized.tobytes()).decode("ascii"),
            "hash":format(bits,"036x"),"hist":buckets,"ratio":ratio,"quality":quality,"robust":robust}

def feature_text(path):
    return json.dumps(photo_features(path),separators=(",",":"))

def feature_distance(left,right):
    try:
        if left["v"]!=1 or right["v"]!=1 or min(left["quality"],right["quality"])<10:
            return None
        if left.get("robust",{}).get("v")==2 and right.get("robust",{}).get("v")==2:
            best=None
            for left_sample in left["robust"]["samples"][:4]:
                for right_sample in right["robust"]["samples"][:4]:
                    diffs={}
                    for key in ("gray","edge","mask"):
                        if key not in left_sample or key not in right_sample:
                            continue
                        a=base64.b64decode(left_sample[key],validate=True)
                        b=base64.b64decode(right_sample[key],validate=True)
                        if len(a)!=576 or len(b)!=576:
                            return None
                        diffs[key]=sum(abs(x-y) for x,y in zip(a,b))/(576*255)
                    if not all(key in diffs for key in ("gray","edge")):
                        return None
                    shape=diffs.get("mask",diffs["gray"])
                    aspect=min(abs(math.log(left["robust"]["ratio"]/right["robust"]["ratio"])),1)
                    color=sum(abs(a-b) for a,b in zip(left["robust"].get("hue",[]),right["robust"].get("hue",[])))/2
                    score={"distance":diffs["gray"]*.40+shape*.30+diffs["edge"]*.20+color*.05+aspect*.05,
                           "pixels":diffs["gray"],"shape":shape}
                    if best is None or score["distance"]<best["distance"]:
                        best=score
            return best
        pixels_left=base64.b64decode(left["rgb"],validate=True)
        pixels_right=base64.b64decode(right["rgb"],validate=True)
        if len(pixels_left)!=1728 or len(pixels_right)!=1728:
            return None
        pixels=sum(abs(a-b) for a,b in zip(pixels_left,pixels_right))/(1728*255)
        shape=(int(left["hash"],16)^int(right["hash"],16)).bit_count()/144
        color=sum(abs(a-b) for a,b in zip(left["hist"],right["hist"]))/6
        aspect=min(abs(math.log(left["ratio"]/right["ratio"])),1)
        return {"distance":pixels*.50+shape*.25+color*.15+aspect*.10,"pixels":pixels,"shape":shape}
    except (ValueError,TypeError,KeyError,ZeroDivisionError):
        return None

def ranked_products(features,references):
    """Best reference per product; several variants remain separate candidates."""
    scores={}
    for reference in references:
        try:
            score=feature_distance(features,json.loads(reference["feature"]))
        except (ValueError,TypeError):
            continue
        if score is not None and (reference["product_id"] not in scores or score["distance"]<scores[reference["product_id"]]["distance"]):
            scores[reference["product_id"]]=score
    return sorted(scores.items(),key=lambda item:item[1]["distance"])

def closest_product(features,references):
    """Reject unknown/flat pictures and indistinguishable product variants."""
    ranked=ranked_products(features,references)
    if not ranked:
        return None
    product_id,best=ranked[0]
    if best["distance"]>.105 or best["pixels"]>.13 or best["shape"]>.25:
        return None
    if len(ranked)>1 and ranked[1][1]["distance"]-best["distance"]<.045:
        return None
    return product_id
