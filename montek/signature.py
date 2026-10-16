"""Bounded vector signature data. Coordinates are normalized to the pad size."""
import json
import math

def validate_signature(value, required=False):
    if not value:
        if required:
            raise ValueError("Ajoutez une signature dans l’espace prévu.")
        return ""
    if not isinstance(value,str) or len(value)>100000:
        raise ValueError("Signature invalide.")
    try:
        strokes=json.loads(value)
    except (ValueError,TypeError):
        raise ValueError("Signature invalide.") from None
    if not isinstance(strokes,list) or not 1<=len(strokes)<=100:
        raise ValueError("Signature invalide.")
    total=0
    distance=0
    clean=[]
    for stroke in strokes:
        if not isinstance(stroke,list) or not 2<=len(stroke)<=2000:
            raise ValueError("Signature invalide.")
        total+=len(stroke)
        if total>6000:
            raise ValueError("Signature trop longue.")
        points=[]
        for point in stroke:
            if not isinstance(point,list) or len(point)!=2 or any(
                type(x) not in (int,float) or not math.isfinite(x) or not 0<=x<=1 for x in point):
                raise ValueError("Signature invalide.")
            points.append([round(x,5) for x in point])
        distance+=sum(math.hypot(b[0]-a[0],b[1]-a[1]) for a,b in zip(points,points[1:]))
        clean.append(points)
    if distance<0.025:
        raise ValueError("Tracez votre signature dans l’espace prévu.")
    return json.dumps(clean,separators=(",",":"),allow_nan=False)

def signature_paths(value):
    if not value:
        return []
    return [" ".join(f"{'M' if i==0 else 'L'}{point[0]*1000:.2f},{point[1]*300:.2f}"
                     for i,point in enumerate(stroke)) for stroke in json.loads(validate_signature(value))]
