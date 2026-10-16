from calendar import Calendar
from datetime import date
import re

from flask import Blueprint, abort, render_template, request

from .db import get_db

bp = Blueprint('calendar', __name__)
MONTHS = ('Janvier', 'Février', 'Mars', 'Avril', 'Mai', 'Juin',
          'Juillet', 'Août', 'Septembre', 'Octobre', 'Novembre', 'Décembre')
WEEKDAYS = ('Lundi', 'Mardi', 'Mercredi', 'Jeudi', 'Vendredi', 'Samedi', 'Dimanche')


def adjacent_month(year, month, direction):
    number = year * 12 + month - 1 + direction
    next_year, month_index = divmod(number, 12)
    return f'{next_year:04d}-{month_index + 1:02d}' if 1900 <= next_year <= 2200 else None


@bp.get('/calendar')
def index():
    today = date.today()
    selected = request.args.get('month', today.strftime('%Y-%m'))
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}', selected):
        abort(400)
    year, month = map(int, selected.split('-'))
    if not 1900 <= year <= 2200 or not 1 <= month <= 12:
        abort(400)
    counts = dict(get_db().execute(
        "SELECT due, count(*) FROM repairs WHERE status NOT IN ('Remis','Annulé') AND due LIKE ? GROUP BY due",
        (selected + '-%',)).fetchall())
    weeks = []
    for week in Calendar(firstweekday=0).monthdatescalendar(year, month):
        weeks.append([{'date': day.isoformat(), 'day': day.day,
                       'current_month': day.month == month,
                       'today': day == today, 'count': counts.get(day.isoformat(), 0)}
                      for day in week])
    template = 'calendar_panel.html' if request.args.get('fragment') == '1' else 'calendar.html'
    return render_template(template, title='Calendrier des échéances', weeks=weeks,
                           calendar_month=selected, month_name=MONTHS[month - 1], year=year,
                           weekdays=WEEKDAYS, previous_month=adjacent_month(year, month, -1),
                           next_month=adjacent_month(year, month, 1), month_total=sum(counts.values()))
