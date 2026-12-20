import unittest
from unittest.mock import AsyncMock, call

from spotifyify import (
    ApiMode,
    CursorPagingSimplifiedArtist,
    PublicUser,
    SpotifyAPIClient,
    SpotifyResponseError,
    User,
)
from spotifyify.namespaces import Users
from tests.conftest import cursor_paging


class TestUsers(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.http = AsyncMock(spec=SpotifyAPIClient)
        self.http.api_mode = ApiMode.EXTENDED
        self.http.concurrency = 8
        self.users = Users(self.http)

    async def test_me(self):
        self.http.get.return_value = {"id": "user1", "display_name": "Test User"}
        result = await self.users.me()
        self.assertIsInstance(result, User)
        self.assertEqual(self.http.get.await_args_list, [call("/me")])

    async def test_get(self):
        self.http.get.return_value = {"id": "user2", "display_name": "Other"}
        result = await self.users.get("user2")
        self.assertIsInstance(result, PublicUser)
        self.assertEqual(
            self.http.get.await_args_list, [call("/users/user2", require_user=False)]
        )

    async def test_following(self):
        self.http.get.return_value = {"artists": cursor_paging()}
        result = await self.users.following(limit=10)
        self.assertIsInstance(result, CursorPagingSimplifiedArtist)

    async def test_follow(self):
        self.http.put.return_value = None
        await self.users.follow("artist", ["id1", "id2"])
        self.assertEqual(
            self.http.put.await_args_list,
            [
                call(
                    "/me/following",
                    params={"type": "artist"},
                    payload={"ids": ["id1", "id2"]},
                )
            ],
        )

    async def test_unfollow(self):
        self.http.delete.return_value = None
        await self.users.unfollow("artist", ["id1"])
        self.assertEqual(
            self.http.delete.await_args_list,
            [
                call(
                    "/me/following", params={"type": "artist"}, payload={"ids": ["id1"]}
                )
            ],
        )

    async def test_check_following(self):
        self.http.get.return_value = [True, False]
        result = await self.users.check_following("artist", ["id1", "id2"])
        self.assertEqual(result, [True, False])
        self.assertEqual(
            self.http.get.await_args_list,
            [
                call(
                    "/me/following/contains",
                    params={"type": "artist", "ids": "id1,id2"},
                )
            ],
        )

    async def test_check_following_non_list(self):
        self.http.get.return_value = None
        with self.assertRaises(SpotifyResponseError):
            await self.users.check_following("artist", ["id1"])
