def test_preferences_page_shows_bilingual_coming_soon(client):
    for language, label in (("en", "Coming soon"), ("ka", "მალე დაემატება")):
        client.cookies.set("language", language)
        page = client.get("/settings/preferences")
        assert page.status_code == 200
        assert label in page.text
        assert "/static/img/preferences-cyberdeck.webp" in page.text
        assert 'class="preferences-features"' not in page.text
        assert 'href="/settings/preferences"' in page.text
        assert 'id="preferences-form"' not in page.text
        redirect = client.get("/settings/preferences-preview", follow_redirects=False)
        assert redirect.status_code == 307
        assert redirect.headers["location"] == "/settings/preferences"

    asset = client.get("/static/img/preferences-cyberdeck.webp")
    assert asset.status_code == 200
    assert asset.headers["content-type"] == "image/webp"
