"""us-111: save, list, rename, and delete searches."""


SAVED = "/api/v1/saved-searches/"


class TestSavedSearches:
    async def test_requires_auth(self, client):
        assert (await client.get(SAVED)).status_code == 401

    async def test_save_rename_and_delete(self, client, auth_headers):
        created = await client.post(
            SAVED,
            headers=auth_headers,
            json={
                "name": "  Invoices  ",
                "query": "costco",
                "filters": {"file_type": "application/pdf", "sort": "date"},
            },
        )
        assert created.status_code == 201, created.text
        body = created.json()
        assert body["name"] == "Invoices"
        assert body["query"] == "costco"
        assert body["filters"]["file_type"] == "application/pdf"
        search_id = body["id"]

        listed = (await client.get(SAVED, headers=auth_headers)).json()
        assert [row["name"] for row in listed] == ["Invoices"]

        renamed = await client.patch(
            f"{SAVED}{search_id}",
            headers=auth_headers,
            json={"name": "Receipts"},
        )
        assert renamed.status_code == 200
        assert renamed.json()["name"] == "Receipts"
        assert renamed.json()["query"] == "costco"

        clash = await client.post(
            SAVED,
            headers=auth_headers,
            json={"name": "receipts", "query": "x", "filters": {}},
        )
        assert clash.status_code == 409

        deleted = await client.delete(f"{SAVED}{search_id}", headers=auth_headers)
        assert deleted.status_code == 204
        assert (await client.get(SAVED, headers=auth_headers)).json() == []

    async def test_someone_elses_saved_search_is_not_found(
        self, client, auth_headers, register, verify, login
    ):
        created = await client.post(
            SAVED,
            headers=auth_headers,
            json={"name": "Mine", "query": "a", "filters": {}},
        )
        search_id = created.json()["id"]
        payload, _ = await register()
        await verify(payload["email"])
        token = (await login(payload["email"], payload["password"])).json()
        other = {"Authorization": f"Bearer {token['access_token']}"}
        response = await client.delete(f"{SAVED}{search_id}", headers=other)
        assert response.status_code == 404
        assert (await client.get(SAVED, headers=other)).json() == []
