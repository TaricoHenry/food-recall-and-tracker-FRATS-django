"""Drives the real pages in tests, the way a browser would."""

import html
import re
import uuid

import pytest
from django.urls import reverse


def covers(*ids):
    return pytest.mark.covers(*ids)


def words(response):
    """The visible text of a page, on one line."""
    body = re.sub(r"<(script|style|aside).*?</\1>", " ", response.content.decode(), flags=re.S)
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", body)).split())


def rows(response, table_id=None):
    """Table rows as lists of cell text."""
    body = response.content.decode()
    if table_id:
        body = body.split(f'id="{table_id}"', 1)[1].split("</table>", 1)[0]
    out = []
    for row in re.findall(r"<tr.*?</tr>", body, flags=re.S):
        cells = re.findall(r"<td.*?</td>", row, flags=re.S)
        out.append([" ".join(html.unescape(re.sub(r"<[^>]+>", " ", c)).split()) for c in cells])
    return [r for r in out if r]


class Site:
    def __init__(self, client):
        self.client = client

    def get(self, user, page, /, *args, **query):
        self.client.force_login(user)
        return self.client.get(page if page.startswith("/") else reverse(page, args=args), query)

    def post(self, user, page, /, *args, token=None, follow=True, **data):
        self.client.force_login(user)
        url = page if page.startswith("/") else reverse(page, args=args)
        return self.client.post(url, {"token": token or str(uuid.uuid4()), **data}, follow=follow)
