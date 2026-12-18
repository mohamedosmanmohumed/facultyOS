import urllib.request
import json
import sys

API = 'AIzaSyCjgjc91gCrfIFj0Ez8vkw6UjRFCz6m6U8'

def test(m):
    print('Testing', m, end='... ')
    req = urllib.request.Request(
        f'https://generativelanguage.googleapis.com/v1beta/models/{m}:generateContent?key={API}',
        data=b'{"contents": [{"parts": [{"text": "Hi"}]}]}',
        headers={'Content-Type': 'application/json'},
        method='POST'
    )
    try:
        urllib.request.urlopen(req)
        print('SUCCESS')
    except Exception as e:
        print('FAIL', getattr(e, 'code', 'error'))

test('gemini-1.5-flash-latest')
test('gemini-pro')
test('gemini-1.0-pro')
test('gemini-1.5-pro-latest')
test('gemini-1.5-flash')
test('gemini-1.5-flash-8b')
