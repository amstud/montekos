"""Open a message in the operator's own app, without marking it sent."""
import re
from urllib.parse import quote


def compose_links(client, content, subject):
    result = {}
    legacy = client['contact'].strip()
    phone = client['phone'].strip()
    if not phone and re.fullmatch(r'[+0-9(). -]{5,40}', legacy):
        phone = legacy
    if re.fullmatch(r'[+0-9(). -]{5,40}', phone):
        digits = re.sub(r'[^0-9]', '', phone)
        if 7 <= len(digits) <= 15:
            number = ('+' if phone.startswith('+') else '') + digits
            result.update(phone=number, sms='sms:' + number + '?body=' + quote(content, safe=''))
    email = client['email'].strip() or legacy
    if re.fullmatch(r'[^\s@,;<>]+@[^\s@,;<>]+\.[^\s@,;<>]+', email):
        recipient = quote(email, safe='@')
        subject = subject.replace('\r', ' ').replace('\n', ' ')
        body = content.replace('\r\n', '\n').replace('\r', '\n').replace('\n', '\r\n')
        result.update(email=email, mail='mailto:' + recipient + '?subject=' + quote(subject, safe='')
                      + '&body=' + quote(body, safe=''))
    return result
