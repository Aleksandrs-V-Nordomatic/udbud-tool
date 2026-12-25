#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""A watched tender whose amendment stands on TED alone is read from TED.

The window and the portal are those of `test_dk_day_kept_home` (copied, not imported):
`dk_page.search` serves the window, `dk_targets.procedure` every notice of a procedure,
`dk_targets.one` the watch lookup and `dk_page.detail` a detail per notice. `homes.held` answers
the home a run finds. `dk_ted.procedure` is a stand-in answering `(target, document)`,
`(None, None)` or raising; its target and document are made by `dk_ted.notice` and
`dk_ted.document` from an invented TED record, with `net.get_text` answering a rendering taken
before the network is cut. `dk_fetch.fetch` runs for real into a temporary folder.
`net.open_url` fails loudly and the five GRAPH_* variables are cleared, so no drive is read.
"""

import json
import os
import shutil
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import dk_day
import dk_fetch
import dk_page
import dk_recon
import dk_targets
import dk_ted
import homes
import net

DATE = "2026-09-02"
POLICY = json.dumps({"recall_title_terms": ["alfa"]})

P1 = "aaaaaaaa-1111-4111-8111-111111111111"
P2 = "bbbbbbbb-2222-4222-8222-222222222222"

GRAPH = ("GRAPH_TENANT_ID", "GRAPH_CLIENT_ID", "GRAPH_CLIENT_SECRET", "GRAPH_DRIVE_ID",
         "GRAPH_DEST_ROOT")

HTML = "<html><body><p>Ændring af Omega bro</p></body></html>"

# The home of the watched tender holds a notice of 9 Sep; the portal's newest is of 20 Aug.
HOME_DATE = "2026-09-09"
PORTAL_DATE = "2026-08-20"
TED_NOTICE = "ted-omega-0002"


def row(nid, title, code="competition", npn="", version="01", date="02-09-2026", change=False):
    return {"dataDa": {"titel": title, "ordregiver": "Eksempel Kommune",
                       "ordregiverIdDatavasket": "12345678", "publiceringsdato": date,
                       "cpvKode": "45000000", "cpvTitel": "Bygge- og anlægsarbejder",
                       "formulartype": code, "formulartypeKode": code,
                       "tidsfrister": ["2030-01-01T10:00:00Z"],
                       "beskrivelse": "Beskrivelse af %s." % title, "erAendring": change},
            "dataEn": {"titel": title},
            "noticeId": nid, "noticeVersion": version, "noticePublicationNumber": npn}


def detail(procedure, documents=()):
    html = ('<html><body><section>2&nbsp;<span class="label">Procedure</span>'
            '<section><span class="label">Identifikator for proceduren</span>'
            '<span class="text">: </span><span class="value">%s</span></section>'
            '</section></body></html>' % procedure)
    return {"htmlDA": html, "htmlEN": "", "opsummeringDA": {"udbudsDokumenter": list(documents)}}


def ted_record(published, procedure=P2, notice=TED_NOTICE, number="633333-2026"):
    """An invented TED record: a live amendment of `procedure`, published on `published`."""
    return {"publication-number": number, "publication-date": published + "+02:00",
            "notice-identifier": notice, "notice-version": 2,
            "change-notice-version-identifier": "ted-omega-0001-01",
            "procedure-identifier": procedure.upper(), "form-type": "competition",
            "notice-type": "cn-standard", "title-proc": {"dan": ["Omega bro"]},
            "description-proc": {"dan": ["Beskrivelse af Omega bro."]},
            "buyer-name": {"dan": ["Eksempel Kommune"]}, "buyer-identifier": ["12345678"],
            "main-classification-proc": ["45000000"], "classification-cpv": ["45000000"],
            "deadline-receipt-tender-date-lot": ["2030-01-01+01:00"],
            "deadline-receipt-tender-time-lot": ["10:00:00+01:00"],
            "identifier-lot": ["LOT-0001"]}


# The window of Wednesday 2026-09-02, and a watched tender outside it.
OLD = row("n-old", "Alfa skole renovering", npn="00600001-2026")
OUTSIDE = row("n-watch", "Omega bro", date="20-08-2026")


def no_network(*args, **kwargs):
    raise AssertionError("a test reached the network")


class Answer(object):
    """Stands in for an opener, as in test_net: one body, served once."""

    def __init__(self, body):
        self.body, self.headers = body, {}

    def open(self, request, timeout=None):
        return self

    def read(self):
        return self.body

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def a_home(pid, published, notices=None):
    """What `homes.held` answers for a home whose newest notice was published on `published`."""
    notices = [published] if notices is None else notices
    return {"index": {"pid": pid, "documents": []},
            "manifest": {"documents": [], "withheld_records": []},
            "normalized": {"documents": [], "unreadable_files": []},
            "procurement": {"pid": pid, "published": published,
                            "notices": [{"published": p} for p in notices]},
            "state": {"pid": pid, "tool": "an older run"},
            "where": "disk"}


def bare(reference):
    key = (reference or "").strip().lower()
    return key[3:] if key.startswith("dk:") else key


class DayCase(unittest.TestCase):

    def setUp(self):
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in GRAPH:
            os.environ.pop(name, None)
        self.out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.out, True)
        self.details = {"n-old": detail(P1), "n-watch": detail(P2)}
        self.portal = {P1: [OLD], P2: [OUTSIDE]}
        self.homes = {}
        # What TED answers for a procedure: a record, None for nothing, or an exception.
        self.on_ted = {}
        # The shape `net.get_text` answers in is its own, taken before the network is cut.
        rendering = net.get_text("https://example.invalid/", opener=Answer(HTML.encode("utf-8")))
        ted = mock.patch.object(dk_ted, "procedure", side_effect=self.ted_answer)
        for patcher in (mock.patch.object(net, "open_url", side_effect=no_network),
                        mock.patch.object(net, "get_text", return_value=rendering),
                        mock.patch.object(dk_page, "detail", side_effect=self.detail),
                        mock.patch.object(dk_targets, "procedure", side_effect=self.procedure),
                        mock.patch.object(dk_recon, "ted_numbers", side_effect=self.ted)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ted_procedure = ted.start()
        self.addCleanup(ted.stop)

    def ted(self, day):
        return {"600001-2026"} if day == DATE else set()

    def detail(self, notice_id, version, npn, timeout=60):
        return self.details.get(notice_id)

    def procedure(self, reference):
        key = bare(reference)
        found = [dk_page.notice(r) for r in self.portal.get(key, [])]
        return sorted(found, key=lambda t: (t["published"], t["notice_version"]), reverse=True)

    def ted_answer(self, reference):
        answer = self.on_ted.get(bare(reference))
        if isinstance(answer, BaseException):
            raise answer
        if answer is None:
            return None, None
        target = dk_ted.notice(answer)
        return target, dk_ted.document(target)

    def held(self, out_root, pid):
        return self.homes.get(pid)

    def watch_lookup(self, ref):
        if bare(ref) == P2:
            return dk_page.enrich(dk_page.notice(OUTSIDE), self.details["n-watch"])
        return None

    def run_day(self, watch=("DK:" + P2,)):
        page = {"resultatElementDtoList": [OLD], "totaltAntalResultater": 1}
        with mock.patch.object(dk_page, "search", return_value=page), \
                mock.patch.object(dk_targets, "one", side_effect=self.watch_lookup), \
                mock.patch.object(homes, "held", side_effect=self.held), \
                mock.patch.object(dk_fetch, "fetch", wraps=dk_fetch.fetch) as fetch:
            day, changes = dk_day.run(DATE, self.out, policy=POLICY,
                                      watch=list(watch) if watch else None, run_id="test")
        self.fetch_calls = fetch.call_args_list
        self.fetched = [(c.args[0]["pid"], c.args[0]["notice_id"]) for c in fetch.call_args_list]
        return day, changes

    def ted_asked_for(self, pid):
        """The calls of `dk_ted.procedure` about `pid`, with or without `DK:`, in any case."""
        asked = [(c.args + tuple(c.kwargs.values()))[:1] for c in self.ted_procedure.call_args_list]
        return [a for a in asked if a and bare(a[0]) == pid]

    def superseded(self, changes, pid=P2):
        return [s for s in changes["superseded"] if s.get("pid") == pid]

    def lost(self, day, pid=P2):
        return [entry for entry in day["lost"] if pid in json.dumps(entry)]


class TedHoldsTheAmendment(DayCase):
    """TED answers a notice of the home's day, or later: it takes the place of the portal's."""

    def assert_read_from_ted(self, day, changes):
        self.assertTrue(self.ted_asked_for(P2), self.ted_procedure.call_args_list)
        self.assertIn((P2, TED_NOTICE), self.fetched)
        self.assertNotIn((P2, "n-watch"), self.fetched)
        self.assertIn(P2, [t["pid"] for t in day["tenders"]])
        rows = [t for t in changes["tenders"] if t["pid"] == P2]
        self.assertEqual(len(rows), 1, changes["tenders"])
        self.assertIs(rows[0]["watched"], True)
        self.assertEqual(self.lost(day), [], day["lost"])
        older = [s for s in self.superseded(changes) if s.get("notice_id") == "n-watch"]
        self.assertTrue(older, changes["superseded"])
        for entry in self.superseded(changes):
            self.assertNotIn("kept_home", entry)

    def test_the_same_day_as_the_home(self):
        self.homes[P2] = a_home(P2, HOME_DATE)
        self.on_ted[P2] = ted_record(HOME_DATE)
        self.assert_read_from_ted(*self.run_day())

    def test_a_later_day_than_the_home(self):
        self.homes[P2] = a_home(P2, HOME_DATE)
        self.on_ted[P2] = ted_record("2026-09-16")
        self.assert_read_from_ted(*self.run_day())

    def test_the_newest_of_the_homes_notices_counts(self):
        self.homes[P2] = a_home(P2, "2026-08-25", notices=["2026-08-25", HOME_DATE])
        self.on_ted[P2] = ted_record(HOME_DATE)
        self.assert_read_from_ted(*self.run_day())

    def test_the_notice_fetched_is_teds(self):
        self.homes[P2] = a_home(P2, HOME_DATE)
        self.on_ted[P2] = ted_record("2026-09-16")
        self.run_day()
        calls = [c for c in self.fetch_calls if c.args[0]["pid"] == P2]
        self.assertEqual(len(calls), 1)
        target = calls[0].args[0]
        self.assertEqual((target["notice_id"], target["npn"], target["published"],
                          target["source"]),
                         (TED_NOTICE, "00633333-2026", "2026-09-16", "ted.europa.eu"))

    def test_the_window_is_still_read(self):
        self.homes[P2] = a_home(P2, HOME_DATE)
        self.on_ted[P2] = ted_record(HOME_DATE)
        self.run_day()
        self.assertIn((P1, "n-old"), self.fetched)


class TedDoesNotHoldIt(DayCase):
    """TED has an older notice, none, or does not answer: the tender is kept and lost."""

    def assert_kept(self, day, changes):
        self.assertTrue(self.ted_asked_for(P2), self.ted_procedure.call_args_list)
        self.assertNotIn(P2, [pid for pid, _ in self.fetched])
        self.assertNotIn(P2, [t["pid"] for t in day["tenders"]])
        kept = [s for s in self.superseded(changes) if "kept_home" in s]
        self.assertTrue(kept, changes["superseded"])
        self.assertIn("n-watch", [k["notice_id"] for k in kept])
        for k in kept:
            self.assertEqual(k["kept_home"], HOME_DATE)
        lost = self.lost(day)
        self.assertEqual(len(lost), 1, day["lost"])
        self.assertIs(lost[0]["watched"], True)

    def test_an_older_notice_than_the_homes(self):
        self.homes[P2] = a_home(P2, HOME_DATE)
        self.on_ted[P2] = ted_record("2026-09-01")
        self.assert_kept(*self.run_day())

    def test_an_older_notice_than_the_portals(self):
        self.homes[P2] = a_home(P2, HOME_DATE)
        self.on_ted[P2] = ted_record("2026-08-01")
        self.assert_kept(*self.run_day())

    def test_nothing_on_ted(self):
        self.homes[P2] = a_home(P2, HOME_DATE)
        self.on_ted[P2] = None
        self.assert_kept(*self.run_day())

    def test_ted_does_not_answer(self):
        self.homes[P2] = a_home(P2, HOME_DATE)
        self.on_ted[P2] = net.Unreachable("gave up")
        self.assert_kept(*self.run_day())

    def test_nothing_of_teds_is_fetched(self):
        self.homes[P2] = a_home(P2, HOME_DATE)
        self.on_ted[P2] = ted_record("2026-09-01")
        self.run_day()
        self.assertNotIn(TED_NOTICE, [nid for _, nid in self.fetched])
        self.assertEqual(self.fetched, [(P1, "n-old")])


class TedNotAsked(DayCase):

    def test_a_home_older_than_the_portals_notice(self):
        self.homes[P2] = a_home(P2, "2026-08-01")
        self.on_ted[P2] = ted_record("2026-09-16")
        day, changes = self.run_day()
        self.assertEqual(self.ted_asked_for(P2), [])
        self.assertIn((P2, "n-watch"), self.fetched)
        self.assertNotIn((P2, TED_NOTICE), self.fetched)
        self.assertEqual([s for s in self.superseded(changes) if "kept_home" in s], [])

    def test_a_home_of_the_portals_day(self):
        self.homes[P2] = a_home(P2, PORTAL_DATE)
        self.on_ted[P2] = ted_record("2026-09-16")
        day, changes = self.run_day()
        self.assertEqual(self.ted_asked_for(P2), [])
        self.assertIn((P2, "n-watch"), self.fetched)
        self.assertNotIn((P2, TED_NOTICE), self.fetched)

    def test_no_home(self):
        self.on_ted[P2] = ted_record("2026-09-16")
        day, changes = self.run_day()
        self.assertEqual(self.ted_asked_for(P2), [])
        self.assertIn((P2, "n-watch"), self.fetched)

    def test_a_tender_of_the_window_nobody_watches(self):
        self.homes[P1] = a_home(P1, HOME_DATE)
        self.on_ted[P1] = ted_record("2026-09-16", procedure=P1, notice="ted-alfa-0002",
                                     number="644444-2026")
        day, changes = self.run_day(watch=None)
        self.ted_procedure.assert_not_called()
        self.assertEqual(self.fetched, [])
        self.assertEqual(day["lost"], [])
        kept = [s for s in self.superseded(changes, P1) if "kept_home" in s]
        self.assertEqual([k["notice_id"] for k in kept], ["n-old"])

    def test_a_tender_of_the_window_beside_a_watched_one(self):
        self.homes[P1] = a_home(P1, HOME_DATE)
        self.homes[P2] = a_home(P2, "2026-08-01")
        self.on_ted[P1] = ted_record("2026-09-16", procedure=P1, notice="ted-alfa-0002",
                                     number="644444-2026")
        day, changes = self.run_day()
        self.assertEqual(self.ted_asked_for(P1), [])
        self.assertNotIn(P1, [pid for pid, _ in self.fetched])
        self.assertEqual(self.lost(day, P1), [])


if __name__ == "__main__":
    unittest.main()
