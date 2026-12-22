from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application, RequestHandler


class Echo(RequestHandler):
    def patch(self):
        self.finish(self.request.body)


class ChunkedTest(AsyncHTTPTestCase):
    def get_app(self):
        return Application([("/", Echo)])

    def test_explicit_chunked_patch(self):
        async def produce(write):
            await write(b"one")
            await write(b"two")

        response = self.fetch("/", method="PATCH", headers={"Transfer-Encoding": "chunked"},
                              body_producer=produce, request_timeout=2)
        self.assertEqual(response.body, b"onetwo")
