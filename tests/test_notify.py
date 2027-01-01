from tagrip.notify import topic_url


def test_ntfy_topic_is_quoted():
    assert topic_url("tagrip topic/one") == "https://ntfy.sh/tagrip%20topic%2Fone"
    assert topic_url("plain-topic") == "https://ntfy.sh/plain-topic"
