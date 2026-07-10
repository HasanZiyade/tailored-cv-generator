def test_truth():
    assert True


def test_fake_client_records_and_responds(fake_client):
    fake_client.set_response("hello")
    resp = fake_client.chat.completions.create(
        model="m", temperature=0, messages=[{"role": "user", "content": "hi"}]
    )
    assert resp.choices[0].message.content == "hello"
    assert fake_client.last_call["model"] == "m"
    assert fake_client.last_call["temperature"] == 0
    assert fake_client.last_call["messages"][0]["content"] == "hi"
