#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A delivery may outlive its login: `deliver_graph.Login` renews itself, `upload_many` sends
several files at a time, and `deliver_dk.deliver` sends a home's texts through it.

Fake clock, fake `ask`, fake `urllib.request.urlopen`, a stand-in for `deliver_graph.upload`. The
delivery uses the day of `test_ocr_into_home.DayCase`: a new home (nothing on the drive) whose texts
are two `doc/ocr-*.md`; `doc/notice.md` travels only when the state's `documents` name it, so at
least two texts are expected. Written without running it: no tool here executes code.

Open questions (the brief allowed this file only, so they stand here and not in QUESTIONS.md):
1. `deliver_graph.put` and `get` have no signature in the README. Assumed: `put(url, data, tok)`,
   `get(url, tok)`, a `Request` as first argument of `urllib.request.urlopen`, looked up at call time.
2. Is "the last ask" timed before or after the ask? The fake clock stands still, so not decided.
3. While one thread renews, another overdue reader is taken to wait and answer the new token.
4. The archive is taken to be the upload under the home ending in `.zip` (`<pid>.zip`).
5. Does `deliver_dk.deliver` let a failed upload's exception out? The tests accept either.
6. With `lanes` above 1, which files "not yet begun" may still go after a failure, and do uploads
   start in the order of `files`? Not tested. Threads pause 50 ms (ask) and 10 ms (upload) to meet.
"""

import collections
import os
import sys
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(HERE))
if HERE not in sys.path:
    sys.path.insert(1, HERE)

import deliver_dk
import deliver_graph
from test_dk_day_newest import DATE, P1
from test_ocr_into_home import A, C, TEXT_A, TEXT_C, DayCase

BASE = "Tenders/DK"
HOME = BASE + "/tenders/" + P1
URL = "https://graph.example/v1.0/drives/drive-1/root:/Tenders/x.json:/content"


class Clock(object):
    def __init__(self, now=1000.0):
        self.now = now

    def __call__(self):
        return self.now


class Ask(object):
    """Answers token-1, token-2, ... and counts the asks."""

    def __init__(self, pause=0.0):
        self.count, self.pause, self.lock = 0, pause, threading.Lock()

    def __call__(self):
        with self.lock:
            self.count += 1
            n = self.count
        if self.pause:
            time.sleep(self.pause)
        return "token-%d" % n


# ---------------------------------------------------------------- Login

class LoginRenews(unittest.TestCase):

    def make(self, pause=0.0):
        self.clock, self.ask = Clock(), Ask(pause)
        return deliver_graph.Login(ask=self.ask, clock=self.clock)

    def test_renew_after_is_2400(self):
        self.assertEqual(deliver_graph.Login.RENEW_AFTER, 2400)

    def test_it_asks_once_when_made(self):
        self.make()
        self.assertEqual(self.ask.count, 1)

    def test_before_2400_seconds_the_same_token_without_asking(self):
        login = self.make()
        for later in (0, 1, 1200, 2399, 2399.9):
            self.clock.now = 1000.0 + later
            self.assertEqual(str(login), "token-1", later)
        self.assertEqual(self.ask.count, 1)

    def test_from_2400_seconds_on_it_asks_once_and_answers_the_new_one(self):
        for later in (2400, 100000):
            login = self.make()
            self.clock.now = 1000.0 + later
            self.assertEqual(str(login), "token-2", later)
            self.assertEqual(str(login), "token-2", later)
            self.assertEqual(self.ask.count, 2, later)

    def test_it_counts_from_the_last_ask(self):
        login = self.make()
        self.clock.now = 1000.0 + 3000
        self.assertEqual(str(login), "token-2")
        self.clock.now = 1000.0 + 3000 + 2399
        self.assertEqual(str(login), "token-2")
        self.assertEqual(self.ask.count, 2)
        self.clock.now = 1000.0 + 3000 + 2400
        self.assertEqual(str(login), "token-3")
        self.assertEqual(self.ask.count, 3)

    def test_many_threads_on_an_overdue_login_ask_once(self):
        login = self.make(pause=0.05)
        self.clock.now = 1000.0 + 2400
        threads, answers = 16, []
        start = threading.Barrier(threads)

        def read():
            start.wait()
            answers.append(str(login))

        workers = [threading.Thread(target=read) for _ in range(threads)]
        for w in workers:
            w.start()
        for w in workers:
            w.join(10)
        self.assertEqual(self.ask.count, 2)
        self.assertEqual(answers, ["token-2"] * threads)

    def test_bearer(self):
        self.assertEqual("Bearer %s" % self.make(), "Bearer token-1")

    def test_the_default_ask_is_graph_token(self):
        with mock.patch.object(deliver_graph, "graph_token", return_value="token-default") as ask:
            login = deliver_graph.Login(clock=Clock())
            self.assertEqual(str(login), "token-default")
        self.assertEqual(ask.call_count, 1)


# ---------------------------------------------------------------- the header of a request

def answer():
    """A 200 answer with an empty JSON body, usable with and without `with`."""
    got = mock.MagicMock()
    got.status = got.code = 200
    got.getcode.return_value = 200
    got.read.return_value = b"{}"
    got.__enter__.return_value = got
    got.__exit__.return_value = False
    return got


class Header(unittest.TestCase):
    """Assumed: `put(url, data, tok)` and `get(url, tok)` (question 1)."""

    def sent(self, call):
        with mock.patch("urllib.request.urlopen", return_value=answer()) as opened:
            call()
        self.assertTrue(opened.called)
        return {c.args[0].get_header("Authorization") for c in opened.call_args_list}

    def test_put_and_get_with_a_plain_string(self):
        self.assertEqual(self.sent(lambda: deliver_graph.put(URL, b"body", "plain-token")),
                         {"Bearer plain-token"})
        self.assertEqual(self.sent(lambda: deliver_graph.get(URL, "plain-token")),
                         {"Bearer plain-token"})

    def test_put_and_get_with_a_login(self):
        clock = Clock()
        login = deliver_graph.Login(ask=Ask(), clock=clock)
        self.assertEqual(self.sent(lambda: deliver_graph.put(URL, b"body", login)),
                         {"Bearer token-1"})
        self.assertEqual(self.sent(lambda: deliver_graph.get(URL, login)), {"Bearer token-1"})
        clock.now += 2400
        self.assertEqual(self.sent(lambda: deliver_graph.put(URL, b"body", login)),
                         {"Bearer token-2"})
        self.assertEqual(self.sent(lambda: deliver_graph.get(URL, login)), {"Bearer token-2"})


# ---------------------------------------------------------------- upload_many

class UploadMany(unittest.TestCase):

    def run_many(self, files, lanes, fail=None, error=SystemExit, pause=0.0):
        self.calls, self.active, self.most = [], 0, 0
        lock = threading.Lock()

        def upload(drive, dest, data, tok):
            with lock:
                self.calls.append((drive, dest, data, tok))
                self.active += 1
                self.most = max(self.most, self.active)
            try:
                if pause:
                    time.sleep(pause)
                if dest == fail:
                    raise error("upload of %s failed" % dest)
            finally:
                with lock:
                    self.active -= 1

        with mock.patch.object(deliver_graph, "upload", side_effect=upload):
            return deliver_graph.upload_many("drive-1", files, "tok", lanes=lanes)

    def files(self, n):
        return [("Tenders/doc/t%02d.md" % i, ("text %d" % i).encode()) for i in range(n)]

    def test_every_pair_once_with_its_bytes(self):
        files = self.files(20)
        self.run_many(files, lanes=4)
        self.assertEqual(collections.Counter(c[1] for c in self.calls),
                         collections.Counter(d for d, _ in files))
        self.assertEqual(sorted((c[1], c[2]) for c in self.calls), sorted(files))
        for drive, _, _, tok in self.calls:
            self.assertEqual((drive, tok), ("drive-1", "tok"))

    def test_never_more_than_lanes_at_once(self):
        for lanes in (1, 3):
            self.run_many(self.files(12), lanes=lanes, pause=0.01)
            self.assertEqual(len(self.calls), 12)
            self.assertLessEqual(self.most, lanes, lanes)

    def test_an_empty_list_does_nothing(self):
        self.run_many([], lanes=8)
        self.assertEqual(self.calls, [])

    def test_a_failure_comes_out_system_exit_included(self):
        files = self.files(10)
        for error in (SystemExit, RuntimeError):
            with self.assertRaises(error):
                self.run_many(files, lanes=4, fail=files[3][0], error=error)

    def test_with_one_lane_the_files_after_a_failure_are_not_sent(self):
        files = self.files(6)
        with self.assertRaises(SystemExit):
            self.run_many(files, lanes=1, fail=files[2][0])
        self.assertEqual([c[1] for c in self.calls], [d for d, _ in files[:3]])


# ---------------------------------------------------------------- the delivery

class DeliveredInLanes(DayCase):

    def setUp(self):
        super().setUp()
        self.write_ocr(A, TEXT_A)
        self.write_ocr(C, TEXT_C)

    def deliver(self, fail=None):
        self.order, self.many, lock = [], [], threading.Lock()
        real_many = deliver_graph.upload_many

        def upload(d, dest, data, tok):
            if dest == fail:
                raise SystemExit("HTTP 401 for %s" % dest)
            with lock:
                self.order.append(dest)

        def many(drive, files, *args, **kwargs):
            files = list(files)
            self.many.extend(dest for dest, _ in files)
            return real_many(drive, files, *args, **kwargs)

        with mock.patch.object(deliver_graph, "json_at", side_effect=lambda d, p, t: None), \
                mock.patch.object(deliver_graph, "bytes_at", side_effect=lambda d, p, t: None), \
                mock.patch.object(deliver_graph, "upload", side_effect=upload), \
                mock.patch.object(deliver_graph, "upload_many", side_effect=many):
            return deliver_dk.deliver(self.out, DATE, "run-1", "drive", BASE, "tok")

    def texts(self, dests):
        return [d for d in dests if d.startswith(HOME + "/doc/")]

    def test_the_archive_then_the_texts_then_the_index_then_the_state(self):
        self.deliver()
        texts = self.texts(self.order)
        self.assertGreaterEqual(len(texts), 2, sorted(self.order))
        self.assertEqual(sorted(self.many), sorted(texts))
        archives = [d for d in self.order if d.startswith(HOME + "/") and d.endswith(".zip")]
        self.assertTrue(archives, sorted(self.order))
        index = self.order.index(HOME + "/index.json")
        state = self.order.index(HOME + "/state.json")
        for text in texts:
            at = self.order.index(text)
            for archive in archives:
                self.assertLess(self.order.index(archive), at, (archive, text))
            self.assertLess(at, index, text)
        self.assertLess(index, state)

    def test_a_failed_text_sends_neither_index_nor_state(self):
        self.deliver()
        failing = sorted(self.texts(self.order))[1]
        try:
            self.deliver(fail=failing)
        except (SystemExit, Exception):
            pass
        self.assertNotIn(failing, self.order)
        self.assertNotIn(HOME + "/index.json", self.order, self.order)
        self.assertNotIn(HOME + "/state.json", self.order, self.order)


if __name__ == "__main__":
    unittest.main()
