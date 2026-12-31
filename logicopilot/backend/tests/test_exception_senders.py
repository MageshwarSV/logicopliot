from app.core.exception_senders import clean_senders, matching_sender


def test_matches_only_the_from_address_or_its_whole_domain():
    saved = ["one@agent.example", "@customer.example"]
    assert matching_sender("ONE@Agent.example", saved) == "one@agent.example"
    assert matching_sender("two@agent.example", saved) is None
    assert matching_sender("anyone@customer.example", saved) == "@customer.example"
    assert matching_sender("anyone@notcustomer.example", saved) is None
    assert matching_sender("", saved) is None
    assert matching_sender("one@agent.example", None) is None


def test_clean_lowercases_drops_repeats_and_names_the_bad_ones():
    assert clean_senders([" A.B@X.com ", "a.b@x.com", "@y.co.in", "", "nonsense", "@"]) == (
        ["a.b@x.com", "@y.co.in"], ["nonsense", "@"])
