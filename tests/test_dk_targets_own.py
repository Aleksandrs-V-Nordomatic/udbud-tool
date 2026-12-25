#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""The search also answers with strangers: only a notice of its own is answered.

README, "Three ids": a found notice is kept only when its page names the procedure asked for, or
the notice itself carries the id asked for (`<noticeId>` or `notice-<noticeId>`, any case of
letters). `dk_targets.one` skips every other notice and answers `None` when none is left, and only
a notice of its own counts as "the portal knows it" when a tender is looked for on TED.

`dk_page.search`, `dk_page.detail` and `dk_ted.procedure` are stand-ins; `net.open_url` fails
loudly, so nothing reaches the network.
"""

import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import dk_day
import dk_page
import dk_targets
import dk_ted
import net

PROCEDURE = "4d2a9c10-3b7e-4f21-9c8d-6e5f4a3b2c10"
OTHER = "9e8f7a6b-5c4d-4e3f-8a2b-1c0d9e8f7a60"
NOTICE = "b71c3e20-8a4f-4d6b-9e1a-2f3c4d5e6f70"
PLAN = "c52e1a90-6d3b-4c7a-8f2e-0a1b2c3d4e50"


def row(nid, date="02-09-2026", code="competition", version="01", change=False):
    return {"dataDa": {"titel": "Opgave %s" % nid, "publiceringsdato": date,
                       "formulartypeKode": code, "ordregiver": "Kommune",
                       "ordregiverIdDatavasket": "12345678", "erAendring": change},
            "dataEn": {},
            "noticeId": nid, "noticeVersion": version, "noticePublicationNumber": ""}


def detail_of(procedure=None):
    html = "<p>Opgave</p>"
    if procedure is not None:
        html += ('<section><span class="label">Identifikator for proceduren</span>'
                 '<span class="text">: </span><span class="value">%s</span></section>' % procedure)
    return {"htmlDA": html, "opsummeringDA": {}}


def no_network(*args, **kwargs):
    raise AssertionError("a test reached the network")


class Portal(unittest.TestCase):
    """A stand-in portal: rows by the free text searched (any case), details by notice id."""

    def setUp(self):
        self.by_text = {}
        self.details = {}
        patcher = mock.patch.object(net, "open_url", side_effect=no_network)
        patcher.start()
        self.addCleanup(patcher.stop)

    def search(self, date_from=None, date_to=None, page=1, text=None, size=None):
        rows = self.by_text.get((text or "").lower(), [])
        return {"resultatElementDtoList": rows, "totaltAntalResultater": len(rows)}

    def detail(self, notice_id, version, npn, timeout=60):
        return self.details.get(notice_id)

    def patched(self):
        return mock.patch.object(dk_page, "search", side_effect=self.search), \
            mock.patch.object(dk_page, "detail", side_effect=self.detail)

    def one(self, reference):
        s, d = self.patched()
        with s, d:
            return dk_targets.one(reference)

    def stranger(self, nid, date="20-09-2026", code="competition"):
        """A notice of another procedure that the search answers all the same."""
        self.details[nid] = detail_of(OTHER)
        return row(nid, date=date, code=code)


class StrangerFirst(Portal):
    """1 and 2: a procedure id whose search answers a newer stranger."""

    def test_a_newer_stranger_first_and_the_right_notice_second(self):
        self.by_text[PROCEDURE] = [self.stranger("n-stranger"),
                                   row("n-own", date="02-09-2026")]
        self.details["n-own"] = detail_of(PROCEDURE)
        found = self.one("DK:" + PROCEDURE)
        self.assertIsNotNone(found)
        self.assertEqual(found["notice_id"], "n-own")
        self.assertEqual(found["pid"], PROCEDURE)
        self.assertEqual(found["kind"], "tender")

    def test_the_bare_procedure_id_too(self):
        self.by_text[PROCEDURE] = [self.stranger("n-stranger"),
                                   row("n-own", date="02-09-2026")]
        self.details["n-own"] = detail_of(PROCEDURE)
        self.assertEqual(self.one(PROCEDURE)["notice_id"], "n-own")

    def test_only_strangers_is_none(self):
        self.by_text[PROCEDURE] = [self.stranger("n-stranger-1"),
                                   self.stranger("n-stranger-2", date="01-09-2026")]
        self.assertIsNone(self.one("DK:" + PROCEDURE))

    def test_a_stranger_whose_page_names_no_procedure_is_not_answered(self):
        self.by_text[PROCEDURE] = [row("n-stranger", date="20-09-2026")]
        self.details["n-stranger"] = detail_of()
        self.assertIsNone(self.one("DK:" + PROCEDURE))


class EveryKindOfStranger(Portal):
    """3: an award, a plan and a competition of another procedure are never answered."""

    KINDS = ("result", "planning", "competition")

    def strangers(self):
        return [self.stranger("n-%s" % code, code=code) for code in self.KINDS]

    def test_each_alone_is_none(self):
        for code in self.KINDS:
            with self.subTest(code=code):
                self.by_text[PROCEDURE] = [self.stranger("n-%s" % code, code=code)]
                self.assertIsNone(self.one("DK:" + PROCEDURE))

    def test_all_three_together_are_none(self):
        self.by_text[PROCEDURE] = self.strangers()
        self.assertIsNone(self.one("DK:" + PROCEDURE))

    def test_beside_the_procedures_own_plan_the_plan_is_answered(self):
        # A competition of the procedure would come before a plan: the stranger's must not.
        self.by_text[PROCEDURE] = self.strangers() + [
            row("n-own-plan", date="01-09-2026", code="planning")]
        self.details["n-own-plan"] = detail_of(PROCEDURE)
        found = self.one("DK:" + PROCEDURE)
        self.assertIsNotNone(found)
        self.assertEqual(found["notice_id"], "n-own-plan")
        self.assertEqual(found["kind"], "plan")
        self.assertEqual(found["pid"], PROCEDURE)

    def test_beside_the_procedures_own_competition_the_competition_is_answered(self):
        self.by_text[PROCEDURE] = self.strangers() + [row("n-own", date="01-09-2026")]
        self.details["n-own"] = detail_of(PROCEDURE)
        found = self.one("DK:" + PROCEDURE)
        self.assertIsNotNone(found)
        self.assertEqual(found["notice_id"], "n-own")
        self.assertEqual(found["kind"], "tender")


class AnyCase(Portal):
    """4: the procedure id is compared in any case of letters."""

    def setUp(self):
        super().setUp()
        self.by_text[PROCEDURE] = [self.stranger("n-stranger"), row("n-own")]

    def test_an_upper_case_reference_and_a_lower_case_page(self):
        self.details["n-own"] = detail_of(PROCEDURE)
        found = self.one("DK:" + PROCEDURE.upper())
        self.assertIsNotNone(found)
        self.assertEqual(found["notice_id"], "n-own")

    def test_a_lower_case_reference_and_an_upper_case_page(self):
        self.details["n-own"] = detail_of(PROCEDURE.upper())
        found = self.one("DK:" + PROCEDURE)
        self.assertIsNotNone(found)
        self.assertEqual(found["notice_id"], "n-own")

    def test_a_mixed_case_reference(self):
        self.details["n-own"] = detail_of(PROCEDURE)
        found = self.one(PROCEDURE[:8].upper() + PROCEDURE[8:])
        self.assertIsNotNone(found)
        self.assertEqual(found["notice_id"], "n-own")


class ItsOwnId(Portal):
    """5: a notice asked for by its own id is its own, though its page prints no procedure."""

    def setUp(self):
        super().setUp()
        self.by_text[PLAN] = [self.stranger("n-stranger"),
                              row(PLAN, date="02-09-2026", code="planning")]
        self.details[PLAN] = detail_of()

    def test_the_bare_notice_id(self):
        for reference in ("DK:" + PLAN, PLAN):
            with self.subTest(reference=reference):
                found = self.one(reference)
                self.assertIsNotNone(found)
                self.assertEqual(found["notice_id"], PLAN)
                self.assertEqual(found["kind"], "plan")

    def test_as_its_home_name(self):
        for reference in ("DK:notice-%s" % PLAN, "notice-%s" % PLAN):
            with self.subTest(reference=reference):
                found = self.one(reference)
                self.assertIsNotNone(found)
                self.assertEqual(found["notice_id"], PLAN)
                self.assertEqual(found["kind"], "plan")
                self.assertEqual(found["pid"], "notice-%s" % PLAN)

    def test_in_any_case_of_letters(self):
        for reference in ("DK:" + PLAN.upper(), "DK:notice-%s" % PLAN.upper()):
            with self.subTest(reference=reference):
                found = self.one(reference)
                self.assertIsNotNone(found)
                self.assertEqual(found["notice_id"].lower(), PLAN)


class FollowedToItsProcedure(Portal):
    """6: a notice id is followed to its procedure, and a stranger there is never answered."""

    def setUp(self):
        super().setUp()
        self.by_text[NOTICE] = [row(NOTICE, date="01-09-2026")]
        self.details[NOTICE] = detail_of(PROCEDURE)
        self.by_text[PROCEDURE] = [self.stranger("n-stranger", date="25-09-2026"),
                                   row(NOTICE, date="01-09-2026"),
                                   row("n-amend", date="10-09-2026", code="change")]
        self.details["n-amend"] = detail_of(PROCEDURE)

    def test_the_procedures_newest_notice_is_answered(self):
        for reference in ("DK:" + NOTICE, NOTICE):
            with self.subTest(reference=reference):
                found = self.one(reference)
                self.assertIsNotNone(found)
                self.assertEqual(found["notice_id"], "n-amend")
                self.assertEqual(found["pid"], PROCEDURE)
                self.assertEqual(found["kind"], "amendment")

    def test_with_only_the_notice_itself_beside_the_stranger_it_is_answered(self):
        self.by_text[PROCEDURE] = [self.stranger("n-stranger", date="25-09-2026"),
                                   row(NOTICE, date="01-09-2026")]
        found = self.one("DK:" + NOTICE)
        self.assertIsNotNone(found)
        self.assertEqual(found["notice_id"], NOTICE)
        self.assertEqual(found["pid"], PROCEDURE)


class LiveNotice(Portal):
    """7: only a notice of its own counts as "the portal knows it" before TED is asked."""

    def setUp(self):
        super().setUp()
        self.from_ted = {"pid": PROCEDURE, "ref": "00612345-2026", "notice_id": "n-ted",
                         "notice_version": "01", "npn": "00612345-2026"}
        self.ted_document = {"record": {}, "text": "TED"}
        patcher = mock.patch.object(dk_ted, "procedure", autospec=True,
                                    return_value=(self.from_ted, self.ted_document))
        self.ted = patcher.start()
        self.addCleanup(patcher.stop)

    def live(self, reference):
        s, d = self.patched()
        with s, d:
            return dk_day.live_notice(reference)

    def test_only_strangers_on_the_portal_is_read_from_ted(self):
        reference = "DK:" + PROCEDURE
        self.by_text[PROCEDURE] = [self.stranger("n-stranger"),
                                   self.stranger("n-stranger-award", code="result"),
                                   self.stranger("n-stranger-plan", code="planning")]
        found, document = self.live(reference)
        self.assertEqual(found, self.from_ted)
        self.assertEqual(document, self.ted_document)
        self.ted.assert_called_once_with(reference)

    def test_an_award_of_the_procedure_itself_is_not_looked_for_on_ted(self):
        self.by_text[PROCEDURE] = [self.stranger("n-stranger"),
                                   row("n-award", date="01-09-2026", code="result")]
        self.details["n-award"] = detail_of(PROCEDURE)
        self.assertEqual(self.live("DK:" + PROCEDURE), (None, None))
        self.ted.assert_not_called()


if __name__ == "__main__":
    unittest.main()
