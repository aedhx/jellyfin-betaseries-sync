import importlib.util
import os
import sys
import tempfile
import unittest

os.environ["DATA_DIR"] = tempfile.mkdtemp()
spec = importlib.util.spec_from_file_location("app", os.path.join(os.path.dirname(__file__), "..", "app", "app.py"))
app = importlib.util.module_from_spec(spec)
sys.modules["app"] = app
spec.loader.exec_module(app)


class ShouldHandle(unittest.TestCase):
    def test_playback_completed(self):
        self.assertEqual(app.should_handle({"NotificationType": "PlaybackStop", "ItemType": "Episode", "PlayedToCompletion": True}), (True, True))

    def test_playback_not_completed(self):
        self.assertEqual(app.should_handle({"NotificationType": "PlaybackStop", "ItemType": "Episode", "PlayedToCompletion": False})[0], False)

    def test_toggle_played(self):
        self.assertEqual(app.should_handle({"NotificationType": "UserDataSaved", "ItemType": "Movie", "SaveReason": "TogglePlayed", "Played": True}), (True, True))

    def test_toggle_unplayed(self):
        self.assertEqual(app.should_handle({"NotificationType": "UserDataSaved", "ItemType": "Movie", "SaveReason": "TogglePlayed", "Played": False}), (True, False))

    def test_ignores_other_types(self):
        self.assertEqual(app.should_handle({"NotificationType": "ItemRemoved", "ItemType": "Episode"})[0], False)
        self.assertEqual(app.should_handle({"NotificationType": "PlaybackStop", "ItemType": "Audio", "PlayedToCompletion": True})[0], False)


class Tokens(unittest.TestCase):
    def test_token_fallback(self):
        os.makedirs(app.TOKENS_DIR, exist_ok=True)
        with open(app.token_path("default"), "w") as f:
            f.write('{"access_token": "abc", "login": "someone"}')
        self.assertEqual(app.load_token("unknown")["access_token"], "abc")
        self.assertIsNone(app.load_token("unknown") if not app.FALLBACK_DEFAULT else None)



class Downloaded(unittest.TestCase):
    def test_item_added_episode(self):
        self.assertEqual(app.should_handle({"NotificationType": "ItemAdded", "ItemType": "Episode"}), (True, "downloaded"))

    def test_item_added_movie_ignored(self):
        self.assertEqual(app.should_handle({"NotificationType": "ItemAdded", "ItemType": "Movie"})[0], False)



class Ratings(unittest.TestCase):
    def test_rating_event(self):
        self.assertEqual(app.should_handle({"NotificationType": "UserDataSaved", "ItemType": "Movie", "SaveReason": "UpdateUserRating"}), (True, "rating"))


if __name__ == "__main__":
    unittest.main()
