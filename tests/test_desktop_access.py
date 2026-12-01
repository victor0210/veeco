from email.message import Message
from subprocess import CompletedProcess
import unittest
from unittest.mock import patch

from workbench.desktop import owner_browser, same_desktop_origin


class DesktopAccessTests(unittest.TestCase):
    local=("127.0.0.1",8765)
    peer=("127.0.0.1",50010)

    def headers(self):
        h=Message()
        h["Host"]="127.0.0.1:8765"
        h["Origin"]="http://127.0.0.1:8765"
        h["Sec-Fetch-Site"]="same-origin"
        return h

    def test_only_same_origin_loopback(self):
        self.assertTrue(same_desktop_origin(self.headers(),self.local,self.peer))
        self.assertFalse(same_desktop_origin(self.headers(),self.local,("192.168.1.7",50010)))
        for name,value in [("Origin","https://example.invalid"),("Host","work.example.invalid"),
                           ("Sec-Fetch-Site","cross-site"),("X-Forwarded-For","127.0.0.1")]:
            with self.subTest(name=name):
                h=self.headers()
                del h[name]
                h[name]=value
                self.assertFalse(same_desktop_origin(h,self.local,self.peer))

    def test_identifies_client_process_for_exact_connection(self):
        for owner,command,client_port,want in [
            ("501","Veeco",50010,True),
            ("501","Apliot",50010,True),
            ("501","com.apple.WebKit.Networking",50010,True),
            ("501","Google Chrome Helper",50010,True),
            ("501","Antigravity Helper",50010,True),
            ("502","Google Chrome Helper",50010,False),
            ("501","Python",50010,False),
            ("501","Safari",50011,False),
        ]:
            output=f"p110\nc{command}\nu{owner}\nn127.0.0.1:{client_port}->127.0.0.1:8765\n"
            with self.subTest(command=command,owner=owner,port=client_port), \
                 patch("workbench.desktop.sys.platform","darwin"),patch("workbench.desktop.os.getuid",return_value=501), \
                 patch("workbench.desktop.subprocess.run",return_value=CompletedProcess([],0,output,"")):
                self.assertEqual(owner_browser(self.local,self.peer),want)

    def test_cookie_parser_survives_sibling_json_cookies(self):
        import tempfile
        from pathlib import Path
        from workbench.server import cookie_values, handler
        from workbench.store import Store, digest, now

        h = Message()
        h["Cookie"] = 'AMP_MKTG_79fa01af82=abc; g_state={"i_l":0,"i_ll":1795770000000}; __clerk_db_jwt=xyz; apliot="tok123"'
        self.assertEqual(cookie_values(h, "apliot"), ["tok123"])

        h_multi = Message()
        h_multi.add_header("Cookie", 'g_state={"i_l":0}; apliot=stale_tok')
        h_multi.add_header("Cookie", 'other=1; apliot=tok123')
        self.assertEqual(cookie_values(h_multi, "apliot"), ["stale_tok", "tok123"])

        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp))
            with store.tx() as db:
                db.execute(
                    "INSERT INTO sessions(token, until, id, name) VALUES(?,?,?,?)",
                    (digest("tok123"), now() + 3600, "s1", "本机桌面"),
                )
            HandlerCls = handler(store, local_desktop=True)
            inst = HandlerCls.__new__(HandlerCls)
            inst.headers = Message()
            inst.headers["Cookie"] = 'g_state={"i_l":0,"i_ll":1795770000000}; apliot=stale; apliot=tok123'
            with store.tx() as db:
                self.assertEqual(inst.session(db), digest("tok123"))

            inst.headers = Message()
            inst.headers["Cookie"] = 'g_state={"i_l":0,"i_ll":1795770000000}; apliot=stale'
            with store.tx() as db:
                with self.assertRaises(Exception) as ctx:
                    inst.session(db)
                self.assertEqual(getattr(ctx.exception, "status", None), 401)
