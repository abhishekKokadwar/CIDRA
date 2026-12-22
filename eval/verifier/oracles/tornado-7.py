from concurrent.futures import ThreadPoolExecutor

from tornado.testing import AsyncTestCase, gen_test


class ExecutorTest(AsyncTestCase):
    @gen_test
    async def test_explicit_pool_awaitable(self):
        with ThreadPoolExecutor(1) as pool:
            answer = await self.io_loop.run_in_executor(pool, pow, 3, 4)
            self.assertEqual(answer, 81)
