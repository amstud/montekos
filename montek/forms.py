from datetime import date
from flask import request
def text(key,required=False,maximum=5000):
    value = request.form.get(key,"").strip()
    if (required and not value) or len(value)>maximum:
        raise ValueError(f"Vérifiez le champ « {key} ».")
    return value
def integer(key,minimum=0,maximum=1000000):
    try:
        value = int(request.form.get(key,""))
        if not minimum<=value<=maximum:
            raise ValueError()
        return value
    except ValueError:
        raise ValueError("Indiquez une quantité entière valide.") from None
def date_value(key="due"):
    value = text(key,True)
    try:
        date.fromisoformat(value)
    except ValueError:
        raise ValueError("Choisissez une date valide.") from None
    return value
