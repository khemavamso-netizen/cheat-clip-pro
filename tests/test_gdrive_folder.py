import unittest

from backend.services.gdrive_folder import folder_id, parse_folder_page

PAGE = """
<div class="flip-entry" id="entry-1AbCdEfGhIjKlMnOp"><a href="https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view?usp=drive_web" target="_blank"><div class="flip-entry-thumb"></div><div class="flip-entry-info"><div class="flip-entry-title">Podcast &amp; Eps 1.mp4</div></div></a></div>
<div class="flip-entry" id="entry-1FolderIdXYZ123"><a href="https://drive.google.com/drive/folders/1FolderIdXYZ123" target="_blank"><div class="flip-entry-title">Season 2</div></a></div>
"""


class TestGdriveFolder(unittest.TestCase):
    def test_folder_id(self):
        self.assertEqual(folder_id("https://drive.google.com/drive/folders/1FolderIdXYZ123?usp=sharing"), "1FolderIdXYZ123")
        self.assertEqual(folder_id("https://drive.google.com/drive/u/0/folders/1FolderIdXYZ123"), "1FolderIdXYZ123")
        self.assertIsNone(folder_id("https://drive.google.com/file/d/1AbCdEfGhIjKlMnOp/view"))

    def test_parse(self):
        items = parse_folder_page(PAGE)
        self.assertEqual(items[0], {"id": "1AbCdEfGhIjKlMnOp", "name": "Podcast & Eps 1.mp4", "kind": "file"})
        self.assertEqual(items[1]["kind"], "folder")


if __name__ == "__main__":
    unittest.main()
