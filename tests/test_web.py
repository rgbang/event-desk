import json

import pytest

from event_desk.agent import Desk
from event_desk.web import find_company

BUSY = {"error": {"info": "Search is currently too busy."}}


def test_matches_the_official_website_not_the_first_result():
    assert find_company("microsoft.com") == ("Microsoft", "web:wikidata.org/wiki/Q2283")


def test_a_similar_website_is_not_a_match():
    assert find_company("soft.com") == (None, None)


def test_no_results_means_not_found(fake_web):
    fake_web.replies[:] = [{"query": {"search": []}}]
    assert find_company("nobody.co.za") == (None, None)


@pytest.mark.parametrize("domain", ["gmail.com", "unknownco.example"])
def test_personal_and_reserved_domains_are_not_searched(fake_web, domain):
    assert find_company(domain) == (None, None)
    assert fake_web.calls == []


def test_a_full_email_address_never_leaves_the_computer(fake_web):
    with pytest.raises(ValueError):
        find_company("nomsa.demo@microsoft.com")
    assert fake_web.calls == []


def test_one_failure_is_tried_again(fake_web):
    fake_web.replies.insert(0, BUSY)
    assert find_company("microsoft.com")[0] == "Microsoft"


@pytest.mark.parametrize("failure", [BUSY, TimeoutError("timed out")])
def test_a_failed_search_is_an_error_not_a_missing_company(tmp_path, fake_web, failure):
    fake_web.replies[:] = [failure]
    desk = Desk(tmp_path / "a.csv")
    result = desk.call("lookup_company", json.dumps({"domain": "microsoft.com"}))
    assert result["is_error"] is True
    assert len(fake_web.calls) == 2
    assert isinstance(desk.lookups["microsoft.com"], Exception)


def test_our_own_list_comes_before_the_web(tmp_path, fake_web):
    result = Desk(tmp_path / "a.csv").call("lookup_company", json.dumps({"domain": "acme.example"}))
    assert result["result"]["source"] == "companies.csv"
    assert fake_web.calls == []
