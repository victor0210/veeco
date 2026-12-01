import io
import tempfile
import unittest
from email.message import Message

from remote_access import identity, mobile_handler
from workbench.store import Store


class PrivateAccessTests(unittest.TestCase):
    def test_requires_logged_in_user_owned_node(self):
        with self.assertRaises(RuntimeError):
            identity({"BackendState":"NeedsLogin"})
        node={"BackendState":"Running","Self":{"UserID":7,"DNSName":"apliot.example.ts.net."}}
        with self.assertRaises(RuntimeError):
            identity(node)
        node["User"]={"7":{"LoginName":"owner@example.com"}}
        self.assertEqual(identity(node),("owner@example.com","https://apliot.example.ts.net"))

    def test_phone_surface_requires_owner_and_existing_app_session(self):
        with tempfile.TemporaryDirectory() as folder:
            cls=mobile_handler(Store(folder),"owner@example.com")
            def request(path,login=None,post=False,cross=False):
                h=object.__new__(cls)
                h.path=path
                h.headers=Message()
                if login:
                    h.headers["Tailscale-User-Login"]=login
                if cross:
                    h.headers["Sec-Fetch-Site"]="cross-site"
                h.rfile=io.BytesIO()
                status=[]
                h.reply=lambda code,*args,**kwargs:status.append(code)
                h.safe(post)
                return status[0]
            self.assertEqual(request("/"),403)
            self.assertEqual(request("/","other@example.com"),403)
            self.assertEqual(request("/health","owner@example.com"),200)
            self.assertEqual(request("/api/state","owner@example.com"),401)
            self.assertEqual(request("/callback/grok","owner@example.com",True),404)
            self.assertEqual(request("/api/pair","owner@example.com",True,True),403)
